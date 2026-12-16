"""Segmented authoring over the real SDK and observed native capabilities.

The offline lab route is a paging/receipt stress fixture, not a quality evaluation.
External authors receive all currently supported domains, without a lab recipe.
"""
from dataclasses import dataclass,replace
from pathlib import Path
import threading

from companion.quest_program_service import QualificationCandidate,Eligibility
from companion.native_trainer_context import trainer_context_from_snapshot
from game_agents.npc_personality import PersonalityCatalog
from game_agents.quest_program import (CAPABILITIES,CapabilityDefinition,CapabilityRegistry,CapabilityVariant,
    LocalizedText,_compile,digest,parse,require)
from game_agents.quest_program_producer import PlannerIntent,ProjectionRules,trainer_admission_context
from game_agents.quest_segments import (QuestSegment,SegmentNode,SegmentChoice,EpisodeProgram,compile_segment,
    admit_episode,admit_episode_successor,parse_episode)
from game_agents.trainer_context import TrainerGameContext

RULES=ProjectionRules(sample_resources={'prepared_sample':'expedition.prepared_sample'},map_facts={'at_lab':(2,5)})

def lab_registry(build):
    def capability(code,op,kind,requires,*,provides=(),costs=None,outcome='none',argument=0):
        return CapabilityDefinition(id=code,name=CAPABILITIES[code],op=op,kind=kind,proof='synthetic_fixture',variants=(
            CapabilityVariant(arguments=(argument,),requires=requires,provides=provides,costs=costs or {},outcome=outcome),))
    ready=('at_lab','companion_ready')
    return CapabilityRegistry(build_sha256=build,release_id='segmented-lab-qualification-v1',capabilities=(
        capability(1,'observe','field',('field_observations',)),
        capability(2,'observe','field',('field_observations',)),
        capability(3,'action','comparison',ready+('field_observations',),provides=('inconclusive',)),
        CapabilityDefinition(id=4,name=CAPABILITIES[4],op='action',kind='preparation',proof='synthetic_fixture',variants=tuple(
            CapabilityVariant(arguments=(method,),requires=ready+('inconclusive',),
                provides=(fact,),costs={'prepared_sample':1})
            for method,fact in ((1,'controlled_stable'),(2,'controlled_sensitive')))),
        capability(5,'action','installation',ready+('controlled_stable',),outcome='installation'),
        capability(6,'action','installation',ready+('controlled_sensitive',),outcome='installation')))

def bind_context(context,registry):
    value=TrainerGameContext.model_validate(context)
    # Preserve excluded verified wire evidence while changing only trusted provenance.
    # Serialization is a public projection, not a lossless internal copy.
    fields={name:getattr(value,name) for name in type(value).model_fields}
    fields['provenance']=value.provenance.model_copy(update={'capability_manifest_sha256':registry.sha256})
    return TrainerGameContext.model_validate(fields)

def native_admission(snapshot,ring,*,registry):
    context=trainer_context_from_snapshot(snapshot)
    return trainer_admission_context(bind_context(context,registry),registry,RULES)

def qualification_episode(registry,*,episode_id):
    copy=lambda en,pt:LocalizedText(en=en,pt=pt)
    water=copy('Review the water evidence.','Confira a evidência da água.')
    signal=copy('Review the signal evidence.','Confira a evidência do sinal.')
    checkpoint=copy('Pause or continue the review.','Pause ou continue a revisão.')
    choose=copy('Choose what to inspect.','Escolha o que examinar.')
    labels=(copy('Water evidence','Evidência da água'),copy('Signal evidence','Evidência do sinal'))
    actions=(copy('Compare the observations.','Compare as observações.'),copy('Test the stable response.','Teste a resposta estável.'),copy('Install the stable guide.','Instale o guia estável.'))
    segments=[]
    for ordinal,cap in enumerate((3,4,5)):
        def observed(index,which,nxt):return SegmentNode(id=index,op='observe',capability=which,arguments=(0,),text=water if which==1 else signal,next=nxt)
        def choice(index,first,second):return SegmentNode(id=index,op='choice',text=choose,choices=(
            SegmentChoice(id=0,label=labels[0],next=first),SegmentChoice(id=1,label=labels[1],next=second)))
        nodes=(choice(0,1,2),observed(1,1,3),observed(2,2,3),SegmentNode(id=3,op='checkpoint',text=checkpoint,next=4),
            observed(4,1,5),observed(5,2,6),choice(6,7,8),observed(7,1,9),observed(8,2,9),
            SegmentNode(id=9,op='checkpoint',text=checkpoint,next=10),
            SegmentNode(id=10,op='action',capability=cap,arguments=(1 if cap==4 else 0,),text=actions[ordinal],next=11),
            observed(11,1,12),observed(12,2,13),SegmentNode(id=13,op='checkpoint',text=checkpoint,next=14),
            SegmentNode(id=14,op='end' if ordinal==2 else 'next_segment',text=copy('The application is complete.','A aplicação foi concluída.') if ordinal==2 else
                copy('Save before the next phase.','Salve antes da próxima fase.'),outcome='installation' if ordinal==2 else 'none'))
        segments.append(QuestSegment(episode_id=episode_id,program_id=episode_id+':'+str(ordinal),revision=ordinal+1,segment_ordinal=ordinal,
            final=ordinal==2,origin='synthetic_fixture',build_sha256=registry.build_sha256,capability_pack_sha256=registry.sha256,nodes=nodes))
    return EpisodeProgram(episode_id=episode_id,promised_outcomes=('installation',),segments=tuple(segments))

@dataclass(frozen=True,kw_only=True)
class EpisodeCandidate(QualificationCandidate):
    episode: object
    registry: object
    admission_context: object


def negotiated_episode(episode,parent,context,*,checkpoint,goal):
    """Executable fixture proposals using existing two-protocol lab handlers."""
    episode=parse_episode(episode)
    facts=set(context.facts);ordinal=parent.segment_ordinal
    controlled=1 if 'controlled_stable' in facts else 2 if 'controlled_sensitive' in facts else 0
    old_method=next((n.arguments[0] for s in episode.segments[ordinal:] for n in s.nodes
        if n.capability==4 and n.op=='action'),1)
    method=goal if goal in (1,2) else controlled or (3-old_method)
    require(not controlled or controlled==method,'goal_conflicts_with_completed_test')
    require(goal!=3 or controlled,'sample_constraint_unavailable')
    copy=lambda en,pt:LocalizedText(en=en,pt=pt)
    segments=list(episode.segments)
    # Native review can attest a method in this segment. Bring a still-pending
    # preparation forward for an explicit method request, then remove its later
    # duplicate; the installation remains its independently consented phase.
    bring_preparation=(goal in (1,2) and not controlled and not any(n.capability==4 and n.op=='action'
        for n in parent.nodes[checkpoint:]))
    require(not bring_preparation or any(n.capability==4 and n.op=='action'
        for s in episode.segments[ordinal+1:] for n in s.nodes),'segment_method_unavailable_here')
    for index in range(ordinal,len(segments)):
        old=parent if index==ordinal else segments[index]
        start=checkpoint if index==ordinal else 0
        nodes=list(old.nodes[:start])
        rows=[dict(op='checkpoint',text=copy('Review the revised approach.','Confira o novo método.')),
              dict(op='observe',capability=method,arguments=(0,),text=copy('Review the water evidence.','Confira a evidência da água.')
                   if method==1 else copy('Review the signal evidence.','Confira a evidência do sinal.'))]
        for n in old.nodes[start:]:
            if n.op!='action':continue
            if n.capability==4 and (controlled or bring_preparation and index>ordinal):continue
            cap=method+4 if n.capability in (5,6) else n.capability
            text=(copy('Install the stable guide.','Instale o guia estável.') if method==1 else
                  copy('Install the change sensor.','Instale o sensor de mudança.')) if cap in (5,6) else (
                  copy('Test the stable response.','Teste a resposta estável.') if method==1 else
                  copy('Test the sensitive response.','Teste a resposta sensível.')) if cap==4 else n.text
            rows.append(dict(op='action',capability=cap,arguments=(method,) if cap==4 else n.arguments,text=text))
        if index==ordinal and bring_preparation:
            rows.append(dict(op='action',capability=4,arguments=(method,),text=copy('Test the stable response.','Teste a resposta estável.')
                if method==1 else copy('Test the sensitive response.','Teste a resposta sensível.')))
        for row in rows:
            nodes.append(SegmentNode(id=len(nodes),next=len(nodes)+1,**row))
        terminal=old.nodes[-1].model_copy(update={'id':len(nodes)})
        nodes.append(terminal)
        segments[index]=parse(QuestSegment,old.model_copy(update={'revision':parent.revision+1 if index==ordinal else old.revision,
            'nodes':tuple(nodes)}))
    return parse_episode(episode.model_copy(update={'segments':tuple(segments)}))


def segmented_qualification_backend(*,build_sha256,state_dir,world_id,capability_mask=1022,chat_model=None,
        model_id=None,external_gate=None,max_external_attempts=0):
    from game_agents.quest_episode_producer import SharedEpisodeProducer,OfflineEpisodeModel
    require(capability_mask in (510,1022,7166),'segmented_capability_mask')
    path=Path(state_dir);path.mkdir(parents=True,exist_ok=True)
    catalog=PersonalityCatalog.create(path/'personalities.json',world_id=world_id,seed=20260922)
    registry=lab_registry(build_sha256);external=chat_model is not None
    shared=None
    if external:
        from companion.planner_composition import SharedPlannerRuntime
        shared=SharedPlannerRuntime(path/'shared-attempts.sqlite3',build=build_sha256,model=model_id,
            max_attempts=max_external_attempts,gate=external_gate,
            prior_producers=(path/'episodes.sqlite3',path/'episodes-v2.sqlite3',path/'ordinary-director'/'planner.sqlite3'))
        external_gate=shared
    model=chat_model if external else OfflineEpisodeModel()
    producer=SharedEpisodeProducer(path/'episodes-v2.sqlite3',chat_model=model,model_id=model_id if external else 'fixture/segmented-lab-sdk-v2',
        personality_catalog=catalog,mode='external' if external else 'fixture',external_gate=external_gate,max_external_attempts=max_external_attempts)
    # A finite lab episode is one opportunity in the fixture world. Existing
    # native care, practice and field research remain available after its result.
    # Real authoring and fixture scenarios each keep their own generation path;
    # both schemas share one provider owner and global attempt envelope live.
    from companion.quest_program_director_backend import director_qualification_backend
    try:
        fallback=director_qualification_backend(build_sha256=build_sha256,state_dir=path/'ordinary-director',
            world_id=world_id,capability_mask=capability_mask,chat_model=chat_model if external else None,
            model_id=model_id if external else None,external_gate=external_gate if external else None,
            max_external_attempts=max_external_attempts if external else 0)
    except BaseException:
        producer.close()
        raise
    if shared is not None:shared.own(producer,fallback.producer)
    lock=threading.Lock();paired={}
    rule=Eligibility(map_id=(2,5),flags_all=7,flags_none=16|8|64,sample_available=1)
    def select(snapshot,*,slot,language,trainer_context,project_request=None):
        require(snapshot.language==language and snapshot.sequence==trainer_context.provenance.revision
            and snapshot.storage.version==5,'segmented_initial_eligibility')
        selected_registry,selected_rules,selected_eligibility=registry,RULES,rule
        if external:
            from companion.native_capability_catalog import available_capabilities
            selected_registry,selected_rules,selected_eligibility=available_capabilities(snapshot,trainer_context,
                build_sha256=build_sha256,capability_mask=capability_mask)
            # Schema selection is about the supported size of the work. The
            # model receives every available domain and chooses the adventure.
            episode_possible=len({c.id for c in selected_registry.capabilities if c.op=='action'})>1
        else:episode_possible=rule.available(snapshot,trainer_context)
        if not episode_possible:
            require(fallback is not None,'segmented_initial_eligibility')
            return fallback(snapshot,slot=slot,language=language,trainer_context=trainer_context,project_request=project_request)
        context=bind_context(trainer_context,selected_registry)
        request='episode:'+digest([snapshot.branch_id,snapshot.storage.store_id,snapshot.storage.next_serial,slot])
        intent=PlannerIntent(goal=('Author a useful adventure from the player intent and observed evidence; '
            'choose feasible methods and preserve useful consequences.') if external else
            'Review field evidence, compare, prepare one stable application, then install it.')
        declared=None
        if external:
            _,recent,methods=fallback.runtime.planning_inputs(trainer_context,request=request)
            declared=fallback.runtime.planning_preferences(trainer_context,request=request)['explicit']
            intent=intent.model_copy(update={
                'resource_limits':{} if declared['sample_limit'] is None else {'prepared_sample':declared['sample_limit']},
                'preferred_styles':tuple(k for k,v in sorted(declared['style_weights'].items(),key=lambda row:(-row[1],row[0])) if v>0),
                'forbidden_actions':((9,(0,)),) if declared['avoid_combat'] else (),
                'avoid_structure_sha256s':recent,'recent_methods':methods})
        npc_id='geneticist'
        if project_request is not None:intent=project_request.planner_intent(intent);npc_id=project_request.npc_id
        if declared is not None and declared['method']:
            preferred=('',' Player prefers a stable guide when feasible.',
                ' Player prefers a change sensor when feasible.',' Player prefers preserving the prepared sample.')[declared['method']]
            intent=intent.model_copy(update={'goal':intent.goal+preferred})
        admitted=trainer_admission_context(context,selected_registry,selected_rules,intent=intent,npc_id=npc_id)
        candidate=None
        if not external:
            candidate=qualification_episode(selected_registry,episode_id='episode:'+digest([request,build_sha256])[:24])
            # Check explicit sample ceilings before calling even the offline model.
            admit_episode(candidate,selected_registry,admitted)
        with lock:
            if not external:model._candidate=candidate
            try:produced=producer.produce(request,context,selected_registry,selected_rules,npc_id=npc_id,intent=intent)
            finally:
                if not external:model._candidate=None
            episode=produced.episode
            require(episode.segments[0].revision==1 and episode.segments[0].segment_ordinal==0,'segmented_initial_revision')
            admit_episode(episode,selected_registry,admitted)
            if external:
                from companion.native_capability_catalog import eligibility_for_episode
                selected_eligibility=eligibility_for_episode(snapshot,episode,trainer_context,capability_mask=capability_mask)
            variants=tuple(EpisodeCandidate(compile_segment(episode.segments[0],locale),build_sha256,1,selected_eligibility,
                episode=episode,registry=selected_registry,admission_context=admitted)
                for locale in ('en','pt-BR'))
            paired.clear();paired[digest(episode.segments[0])]=variants
            return next(c for c in variants if c.records.language==language)
    def localizations(snapshot,candidate):
        if not isinstance(candidate,EpisodeCandidate):
            require(fallback is not None,'segmented_initial_eligibility')
            # Two background offers may finish before the first is published.
            # Bind both locales to this immutable candidate, not a latest pair.
            program,_=fallback.archive.lookup(candidate.records.program_sha256)
            return tuple(QualificationCandidate(_compile(program,locale),candidate.build_sha256,
                candidate.revision,candidate.eligibility) for locale in ('en','pt-BR'))
        # Candidate itself contains its immutable episode, so no second request
        # can replace the locale pair between worker completion and publication.
        return tuple(EpisodeCandidate(compile_segment(candidate.episode.segments[0],locale),build_sha256,1,candidate.eligibility,
            episode=candidate.episode,registry=candidate.registry,admission_context=candidate.admission_context) for locale in ('en','pt-BR'))
    def successor(*,parent,episode,context,registry,checkpoint,committed_effect_mask,goal,prior_outcomes,
                  trainer_context,request_id,**_):
        intent=PlannerIntent(task='negotiate',goal=('Find another useful approach.','Build a stable guide.',
            'Build a change sensor.','Keep the prepared sample.')[goal],
            resource_limits={'prepared_sample':0} if goal==3 else {},
            retained_program_sha256=digest(parent),retained_node_hashes=tuple(digest(n) for n in parent.nodes[:checkpoint]))
        trainer=bind_context(trainer_context,registry)
        planning_rules=RULES
        if external:
            from companion.native_capability_catalog import RULES as planning_rules
        admitted=trainer_admission_context(trainer,registry,planning_rules,intent=intent,npc_id='geneticist')
        fixture=None
        if not external:fixture=negotiated_episode(episode,parent,admitted,checkpoint=checkpoint,goal=goal)
        accepted={"episode":episode.model_dump(mode='json'),"segment_ordinal":parent.segment_ordinal,
            "checkpoint":checkpoint,"committed_effect_mask":committed_effect_mask,"goal":goal,
            "prior_outcomes":prior_outcomes}
        if fixture is not None:
            admit_episode_successor(episode,fixture,registry,admitted,segment_ordinal=parent.segment_ordinal,
                checkpoint=checkpoint,committed_effect_mask=committed_effect_mask,goal=goal,prior_outcomes=prior_outcomes)
        with lock:
            if not external:model._candidate=fixture
            try:return producer.produce('replan:'+request_id,trainer,registry,planning_rules,npc_id='geneticist',intent=intent,
                accepted_continuation=accepted).episode
            finally:
                if not external:model._candidate=None
    successor.produces_episode=True
    select.accepts_trainer_context=select.requires_worker_thread=select.accepts_project_requests=True
    select.segmented=True;select.registry=registry;select.localizations=localizations
    select.segment_successor=successor
    select.producer=producer;select.offline_model=None if external else model;select.close=producer.close
    if fallback is not None:
        select.ordinary_director=fallback
        select.successor=fallback.successor
        select.published=fallback.published
        select.record_history=fallback.record_history
        select.bind_preference_journal=fallback.bind_preference_journal
        select.archive=fallback.archive
        select.runtime=fallback.runtime
        def close():
            try:producer.close()
            finally:fallback.close()
        select.close=close
    if shared is not None:
        def composed(snapshot,**arguments):return shared.call(select,snapshot,**arguments)
        composed.__dict__.update(select.__dict__)
        composed.segment_successor=lambda **arguments:shared.call(successor,**arguments)
        composed.segment_successor.produces_episode=True
        composed.successor=lambda *args,**arguments:shared.call(fallback.successor,*args,**arguments)
        composed.close=shared.close
        composed.shared_runtime=shared
        def admission_context(snapshot,ring,*,trainer_context=None):
            from companion.native_capability_catalog import RULES as planning_rules
            context=trainer_context if trainer_context is not None else trainer_context_from_snapshot(snapshot)
            require(context.provenance.revision==snapshot.sequence
                and context.provenance.branch_id==snapshot.branch_id
                and context.provenance.save_history_id=='native-'+snapshot.storage.store_id,
                'sdk_snapshot_context_mismatch')
            return trainer_admission_context(bind_context(context,registry),registry,planning_rules)
        composed.admission_context=admission_context
        return composed
    return select
