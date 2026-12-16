"""Finite QPG2 episodes; proposals remain data and native C owns every effect."""
from dataclasses import dataclass
from typing import Literal
from pydantic import Field, model_validator
from game_agents.quest_program import (Strict, Digest, Identifier, Byte, Word, Consequence,
    LocalizedText, CapabilityRegistry, AdmissionContext, CompiledRecords, EXIT, MAX_TEXT,
    QuestProgram, parse, canonical, digest, require, _encode, _unique)
import json
import struct

MAX_SEGMENTS = 64
MAX_EPISODE_BYTES = 1048576

class SegmentChoice(Strict):
    id: int = Field(ge=0, le=31)
    label: LocalizedText
    next: Byte
    @model_validator(mode='after')
    def label_size(self):
        from game_agents.quest_program import validate_text
        validate_text(self.label.en,label=True);validate_text(self.label.pt,label=True)
        return self

class SegmentNode(Strict):
    id: int = Field(ge=0,le=31)
    op: Literal['choice','observe','action','checkpoint','end','next_segment']
    text: LocalizedText
    capability: int = Field(default=0,ge=0,le=12)
    arguments: tuple[Word,...] = Field(default=(),max_length=1)
    condition: Word = 0
    next: Byte = EXIT
    alternate: Byte = EXIT
    choices: tuple[SegmentChoice,...] = Field(default=(),max_length=32)
    outcome: Consequence = 'none'
    cancel: Literal['pause'] = 'pause'
    @model_validator(mode='after')
    def shape(self):
        if self.op in {'action','observe'}:
            require(self.capability>0 and not self.choices and self.outcome=='none','segment_capability_shape')
        else:
            require(self.capability==self.condition==0 and not self.arguments,'segment_unexpected_capability')
        if self.op=='choice':
            require(self.next==self.alternate==EXIT and self.outcome=='none'
                and 1<=len(self.choices)<=32 and [c.id for c in self.choices]==list(range(len(self.choices))),
                'segment_choice_shape')
        else:require(not self.choices,'segment_unexpected_choices')
        if self.op in {'end','next_segment'}:
            require(self.next==self.alternate==EXIT,'segment_terminal_edges')
            require(self.op!='next_segment' or self.outcome=='none','intermediate_cannot_complete')
        elif self.op!='choice':require(self.next!=EXIT and self.outcome=='none','segment_missing_edge')
        if self.op=='checkpoint':require(self.alternate==EXIT,'segment_checkpoint_shape')
        return self
    def targets(self):
        return tuple(x for x in ([c.next for c in self.choices] if self.op=='choice' else [self.next,self.alternate]) if x!=EXIT)

class QuestSegment(Strict):
    schema_version: Literal[2] = 2
    episode_id: Identifier
    program_id: Identifier
    revision: int = Field(ge=1,le=0xffffffff)
    segment_ordinal: int = Field(ge=0,le=0xffffffff)
    final: bool
    origin: Literal['synthetic_fixture','fixture','generated']
    build_sha256: Digest
    capability_pack_sha256: Digest
    entry: Literal[0] = 0
    nodes: tuple[SegmentNode,...] = Field(min_length=2,max_length=32)
    @model_validator(mode='after')
    def graph(self):
        require(self.segment_ordinal<self.revision,'segment_revision_order')
        require([n.id for n in self.nodes]==list(range(len(self.nodes))),'segment_node_order')
        reached={0};choices=0;terminals=0
        for node in self.nodes:
            require(node.id in reached,'segment_unreachable_node')
            for target in node.targets():
                require(node.id<target<len(self.nodes),'segment_forward_required');reached.add(target)
            if node.op=='choice':require(all(c.next!=EXIT for c in node.choices),'segment_choice_target')
            if node.op in {'end','next_segment'}:
                require((node.op=='end')==self.final,'mixed_episode_terminal')
                terminals+=1
            choices+=len(node.choices)
        require(terminals>0 and choices<=32,'segment_geometry')
        require(len(canonical(self).encode())<=32768,'segment_byte_budget')
        return self

class EpisodeProgram(Strict):
    schema_version: Literal[2] = 2
    episode_id: Identifier
    promised_outcomes: tuple[Consequence,...] = Field(min_length=1,max_length=3)
    segments: tuple[QuestSegment,...] = Field(min_length=1,max_length=MAX_SEGMENTS)
    @model_validator(mode='after')
    def linkage(self):
        require('none' not in self.promised_outcomes and len(set(self.promised_outcomes))==len(self.promised_outcomes),
            'episode_useful_commitment')
        first=self.segments[0]
        require([s.segment_ordinal for s in self.segments]==list(range(len(self.segments))),'episode_segment_order')
        require(all(s.episode_id==self.episode_id and s.build_sha256==first.build_sha256
            and s.capability_pack_sha256==first.capability_pack_sha256
            and s.final==(i==len(self.segments)-1) for i,s in enumerate(self.segments)),'episode_segment_binding')
        require(len(canonical(self).encode())<=MAX_EPISODE_BYTES,'episode_byte_budget')
        return self

def parse_episode(value):
    if isinstance(value,EpisodeProgram):value=value.model_dump(mode='json')
    raw=value if isinstance(value,(str,bytes)) else canonical(value)
    require(len(raw.encode() if isinstance(raw,str) else raw)<=MAX_EPISODE_BYTES,'episode_byte_budget')
    return EpisodeProgram.model_validate_json(canonical(json.loads(raw,object_pairs_hook=_unique)))

@dataclass(frozen=True)
class SegmentRecords(CompiledRecords):
    format_version: int = 2
    segment_ordinal: int = 0

def compile_segment(segment,language):
    segment=parse(QuestSegment,segment)
    require(language in {'en','pt-BR'},'unsupported_program_locale')
    locale='en' if language=='en' else 'pt'
    text=bytearray();nodes=bytearray();choices=bytearray();interned={}
    def put(copy):
        value=getattr(copy,locale)
        require(len(value.split('\n'))<=2,'native_v2_line_budget')
        encoded=_encode(value)+b'\xff'
        if encoded not in interned:interned[encoded]=(len(text),len(encoded));text.extend(encoded)
        return interned[encoded]
    for node in segment.nodes:
        offset,length=put(node.text);start=len(choices)//8 if node.choices else 0
        for choice in node.choices:
            off,size=put(choice.label);choices.extend(struct.pack('<BBHHH',choice.next,0,off,size,0))
        nodes.extend(struct.pack('<BBBBHHHHHBB',
            {'choice':1,'observe':2,'action':3,'checkpoint':4,'end':5,'next_segment':6}[node.op],
            node.capability,node.next,node.alternate,offset,length,node.arguments[0] if node.arguments else 0,
            node.condition,start,len(node.choices),0))
    require(len(text)<=MAX_TEXT,'resident_text_budget')
    return SegmentRecords(bytes(nodes),bytes(choices),bytes(text),digest(segment),language,2,segment.segment_ordinal)

def legacy_segment_reference(program):
    """Explicit QPG1 adapter: retain original model/hash; never rewrite an old pin."""
    program=parse(QuestProgram,program)
    return {'format_version':1,'segment_ordinal':0,'final':True,'program_sha256':digest(program),'program':program}

def segment_content_digest(segment):
    """Revisions may increase through in-segment HNS; content commitments cannot."""
    raw=parse(QuestSegment,segment).model_dump(mode='json');raw.pop('revision')
    return digest(raw)

@dataclass(frozen=True)
class SegmentAdmission:
    program_sha256: str
    context_sha256: str
    paths_checked: int
    terminal_states: tuple
    outcomes: tuple[str,...]

def admit_segment(segment,registry,context,*,mode='synthetic_fixture',prior_outcomes=(),_episode_budget=None):
    segment=parse(QuestSegment,segment);registry=parse(CapabilityRegistry,registry);context=parse(AdmissionContext,context)
    require(mode in {'synthetic_fixture','native'},'admission_mode_required')
    require(segment.build_sha256==registry.build_sha256==context.build_sha256
        and segment.capability_pack_sha256==registry.sha256,'segment_build_binding')
    require(mode!='native' or segment.origin!='synthetic_fixture','synthetic_cannot_enter_native')
    definitions={c.id:c for c in registry.capabilities};variants={}
    for node in segment.nodes:
        if not node.capability:continue
        cap=definitions.get(node.capability)
        require(cap is not None and cap.op==node.op and cap.proof==('native_verified' if mode=='native' else 'synthetic_fixture'),
            'segment_unproved_capability')
        matched=[v for v in cap.variants if v.arguments==node.arguments and v.condition==node.condition]
        require(len(matched)==1,'segment_unsupported_arguments');variants[node.id]=matched[0]
    todo=[(0,frozenset(context.facts),tuple(sorted(context.resources.items())),frozenset(prior_outcomes))]
    seen=set();terminals=[];consequences=set()
    while todo:
        state=todo.pop()
        if state in seen:continue
        seen.add(state);require(len(seen)<=4096,'admission_state_budget')
        if _episode_budget is not None:
            _episode_budget[0]-=1
            require(_episode_budget[0]>=0,'episode_exploration_budget')
        index,facts,resources,outcomes=state;node=segment.nodes[index]
        if node.op in {'end','next_segment'}:
            if node.op=='end':
                require(node.outcome!='none' and node.outcome in outcomes,'segment_unevidenced_final_outcome')
                consequences.add(node.outcome)
            terminals.append((facts,resources,outcomes));continue
        if node.op=='choice':todo.extend((c.next,facts,resources,outcomes) for c in node.choices);continue
        if node.op=='checkpoint':todo.append((node.next,facts,resources,outcomes));continue
        variant=variants[index];require(set(variant.requires)<=facts,'missing_capability_prerequisite')
        available=dict(resources)
        require(all(n in available and available[n]>=v for n,v in variant.costs.items()),'unavailable_resource_path')
        if node.alternate!=EXIT:todo.append((node.alternate,facts,resources,outcomes))
        for name,amount in variant.costs.items():available[name]-=amount
        after=outcomes|{variant.outcome} if variant.outcome!='none' else outcomes
        todo.append((node.next,facts|set(variant.provides),tuple(sorted(available.items())),after))
    for language in ('en','pt-BR'):compile_segment(segment,language)
    require(terminals,'segment_no_feasible_exit')
    return SegmentAdmission(digest(segment),context.context_sha256,len(terminals),tuple(terminals),tuple(sorted(consequences)))

def admit_episode(episode,registry,context,*,mode='synthetic_fixture'):
    episode=parse_episode(episode);context=parse(AdmissionContext,context)
    states={(frozenset(context.facts),tuple(sorted(context.resources.items())),frozenset())};checked=0;outcomes=set();budget=[4096]
    for segment in episode.segments:
        next_states=set()
        for facts,resources,prior in states:
            observed=context.model_copy(update={'facts':tuple(sorted(facts)),'resources':dict(resources)})
            admission=admit_segment(segment,registry,observed,mode=mode,prior_outcomes=prior,_episode_budget=budget)
            checked+=admission.paths_checked;next_states.update(admission.terminal_states);outcomes.update(admission.outcomes)
            require(len(next_states)<=4096,'episode_state_budget')
        states=next_states
    require(all(set(episode.promised_outcomes)<=state[2] for state in states),'episode_unfulfilled_commitment')
    return {'episode_sha256':digest(episode),'context_sha256':context.context_sha256,'paths_checked':checked,
            'segments':len(episode.segments),'outcomes':tuple(sorted(outcomes))}

def admit_segment_successor(parent,candidate,registry,context,*,checkpoint,committed_effect_mask,goal=0,
                            mode='synthetic_fixture',prior_outcomes=(),_defer_goal=False,_episode_budget=None):
    """Replan within one segment without changing its effect namespace or prefix."""
    parent=parse(QuestSegment,parent);candidate=parse(QuestSegment,candidate)
    require(0<=checkpoint<len(parent.nodes) and parent.nodes[checkpoint].op in {'choice','checkpoint'},
            'segment_successor_boundary')
    require(candidate.segment_ordinal==parent.segment_ordinal and candidate.revision==parent.revision+1
        and candidate.episode_id==parent.episode_id and candidate.program_id==parent.program_id
        and candidate.final==parent.final and candidate.build_sha256==parent.build_sha256
        and candidate.capability_pack_sha256==parent.capability_pack_sha256,'segment_successor_identity')
    require(candidate.nodes[:checkpoint]==parent.nodes[:checkpoint] and len(candidate.nodes)>checkpoint
        and candidate.nodes[checkpoint].op in {'choice','checkpoint'},'segment_successor_prefix_changed')
    action_mask=sum(1<<n.id for n in parent.nodes if n.op=='action')
    require(committed_effect_mask&~action_mask==0 and committed_effect_mask>>checkpoint==0,'segment_successor_mask')
    reachable=set();pending=[checkpoint]
    while pending:
        current=pending.pop()
        if current in reachable:continue
        require(checkpoint<=current<len(candidate.nodes),'segment_successor_backedge')
        reachable.add(current);pending.extend(candidate.nodes[current].targets())
    mapping={old:i for i,old in enumerate(sorted(reachable))};rows=[]
    for index in sorted(reachable):
        row=candidate.nodes[index].model_dump(mode='json');row['id']=mapping[index]
        for edge in ('next','alternate'):
            if row[edge]!=EXIT:row[edge]=mapping[row[edge]]
        for choice in row['choices']:choice['next']=mapping[choice['next']]
        rows.append(row)
    future=parse(QuestSegment,{**candidate.model_dump(mode='json'),'nodes':rows})
    mechanics=lambda nodes:[(n.op,n.capability,n.arguments,n.condition,n.next,n.alternate,tuple(c.next for c in n.choices),n.outcome) for n in nodes]
    require(mechanics(parent.nodes[checkpoint:])!=mechanics(candidate.nodes[checkpoint:]),'segment_successor_cosmetic')
    actions={(n.capability,n.arguments) for n in future.nodes if n.op=='action'}
    require(goal in (0,1,2,3) and (_defer_goal or (goal!=1 or (5,(0,)) in actions and (6,(0,)) not in actions)
        and (goal!=2 or (6,(0,)) in actions and (5,(0,)) not in actions)
        and (goal!=3 or not any(cap==4 for cap,_ in actions))),'segment_successor_goal')
    completed={(n.capability,n.arguments) for n in parent.nodes if committed_effect_mask&(1<<n.id) and n.capability in (5,6)}
    require(not completed&actions,'segment_successor_repeats_installation')
    return admit_segment(future,registry,context,mode=mode,prior_outcomes=prior_outcomes,_episode_budget=_episode_budget)


def admit_episode_successor(parent,candidate,registry,context,*,segment_ordinal,checkpoint,
                            committed_effect_mask,goal=0,mode='synthetic_fixture',prior_outcomes=()):
    """Validate only unexecuted work while preserving an episode's accepted history.

    A method negotiation can affect later segments. Their new commitments travel
    with the proposed current package; old packages keep their original manifests.
    """
    parent=parse_episode(parent);candidate=parse_episode(candidate);context=parse(AdmissionContext,context)
    require(candidate.episode_id==parent.episode_id and candidate.promised_outcomes==parent.promised_outcomes
        and len(candidate.segments)==len(parent.segments)
        and candidate.segments[:segment_ordinal]==parent.segments[:segment_ordinal],
        'episode_successor_commitment_changed')
    require(type(segment_ordinal) is int and 0<=segment_ordinal<len(parent.segments),'episode_successor_segment')
    current=candidate.segments[segment_ordinal];budget=[4096]
    first=admit_segment_successor(parent.segments[segment_ordinal],current,registry,context,
        checkpoint=checkpoint,committed_effect_mask=committed_effect_mask,goal=goal,mode=mode,
        prior_outcomes=prior_outcomes,_defer_goal=True,_episode_budget=budget)
    actions={(n.capability,n.arguments) for s in candidate.segments[segment_ordinal:]
        for n in s.nodes if n.op=='action' and (s.segment_ordinal!=segment_ordinal or n.id>=checkpoint)}
    require(goal in (0,1,2,3) and (goal!=1 or (5,(0,)) in actions and (6,(0,)) not in actions)
        and (goal!=2 or (6,(0,)) in actions and (5,(0,)) not in actions)
        and (goal!=3 or not any(cap==4 for cap,_ in actions)),'segment_successor_goal')
    states=set(first.terminal_states);checked=first.paths_checked;outcomes=set(first.outcomes)
    for original,segment in zip(parent.segments[segment_ordinal+1:],candidate.segments[segment_ordinal+1:]):
        require(segment.program_id==original.program_id and segment.revision>=original.revision,
            'episode_successor_future_identity')
        next_states=set()
        for facts,resources,prior in states:
            observed=context.model_copy(update={'facts':tuple(sorted(facts)),'resources':dict(resources)})
            result=admit_segment(segment,registry,observed,mode=mode,prior_outcomes=prior,_episode_budget=budget)
            next_states.update(result.terminal_states);checked+=result.paths_checked;outcomes.update(result.outcomes)
            require(len(next_states)<=4096,'episode_state_budget')
        states=next_states
    require(all(set(parent.promised_outcomes)<=state[2] for state in states),'episode_unfulfilled_commitment')
    return {'episode_sha256':digest(candidate),'context_sha256':context.context_sha256,'paths_checked':checked,
        'segments':len(candidate.segments),'outcomes':tuple(sorted(outcomes))}
