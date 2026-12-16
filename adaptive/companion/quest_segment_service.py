"""Durable HNS2 segment proposals; native review and observed slots own acceptance.

This staged service has no provider selection, credentials, gameplay writes or
save API. A bounded injected producer supplies a finite episode as typed data.
"""
import asyncio
from dataclasses import asdict
from hashlib import sha256
import json
import re
import struct

from companion.quest_program_service import decode_storage, validate_payload, wrap_records
from companion.quest_successor_service import decode_control
from companion.archive_operations import (SEGMENT_SEAL, V5_SEGMENT_SEAL, archive_commitment,
    checkpoint_bytes, operation_commitment, read_link, links)
from companion.inactive_projects import archive_operation
from game_agents.quest_program import (AdmissionContext, CapabilityRegistry, canonical, digest, parse, require)
from game_agents.quest_segments import (EpisodeProgram, QuestSegment, SegmentNode, admit_episode,
    admit_segment, admit_segment_successor, admit_episode_successor, compile_segment, parse_episode, segment_content_digest)


class SegmentService:
    def __init__(self, history, *, context_factory, max_model_attempts=1, successor_producer=None,max_successor_attempts=None):
        require(callable(context_factory) and type(max_model_attempts) is int and 1<=max_model_attempts<=1024,
                'segment_service_configuration')
        self.history=history;self.db=history.db;self.context_factory=context_factory
        self.successor_producer=successor_producer;self.max_model_attempts=max_model_attempts
        self.max_successor_attempts=max_model_attempts if max_successor_attempts is None else max_successor_attempts
        require(type(self.max_successor_attempts) is int and 1<=self.max_successor_attempts<=1024,'segment_successor_budget')
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS segment_config(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT);
          CREATE TABLE IF NOT EXISTS segment_capability_config(id INTEGER PRIMARY KEY CHECK(id=1),mask INTEGER);
          CREATE TABLE IF NOT EXISTS segment_successor_config(id INTEGER PRIMARY KEY CHECK(id=1),attempts INTEGER);
          CREATE TABLE IF NOT EXISTS segment_episodes(package TEXT PRIMARY KEY,body TEXT,registry TEXT,mode TEXT,checksum TEXT);
          CREATE TABLE IF NOT EXISTS segment_programs(scope TEXT,package TEXT,locale TEXT,episode TEXT,
            body TEXT,payload BLOB,checksum TEXT,PRIMARY KEY(scope,package,locale));
          CREATE TABLE IF NOT EXISTS segment_jobs(scope TEXT,request TEXT,binding TEXT,state TEXT,episode TEXT,
            PRIMARY KEY(scope,request));
          CREATE TABLE IF NOT EXISTS segment_transitions(identity TEXT PRIMARY KEY,scope TEXT,binding TEXT,state TEXT,
            old_checkpoint BLOB,old_storage BLOB,new_package TEXT,new_head TEXT,response BLOB,episode TEXT);
          CREATE TABLE IF NOT EXISTS segment_observations(scope TEXT,session TEXT,epoch INTEGER,sequence INTEGER,
            PRIMARY KEY(scope,session,epoch));
          CREATE TABLE IF NOT EXISTS segment_replan_attempts(scope TEXT,package TEXT,request TEXT,
            PRIMARY KEY(scope,request));
        ''')
        configuration=canonical({'build':history.build_sha256,'max_model_attempts':max_model_attempts})
        with self.db:
            old=self.db.execute('SELECT body FROM segment_config WHERE id=1').fetchone()
            require(old is None or old[0]==configuration,'segment_configuration_changed')
            self.db.execute('INSERT OR IGNORE INTO segment_config VALUES(1,?)',(configuration,))
            old=self.db.execute('SELECT mask FROM segment_capability_config WHERE id=1').fetchone()
            require(old is None or old[0]==history.capability_mask,'segment_capabilities_changed')
            self.db.execute('INSERT OR IGNORE INTO segment_capability_config VALUES(1,?)',(history.capability_mask,))
            old=self.db.execute('SELECT attempts FROM segment_successor_config WHERE id=1').fetchone()
            require(old is None or old[0]==self.max_successor_attempts,'segment_successor_configuration_changed')
            self.db.execute('INSERT OR IGNORE INTO segment_successor_config VALUES(1,?)',(self.max_successor_attempts,))

    def scope(self,branch,store,serial,instance):
        require(all(type(v) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}',v) for v in (branch,store,instance))
                and type(serial) is int and 0<serial<0xffffffff,'segment_scope')
        return digest([self.history.build_sha256,branch,store,serial,instance])

    def _context(self,snapshot,ring):
        context=parse(AdmissionContext,self.context_factory(snapshot,ring))
        require(context.build_sha256==snapshot.build_sha256==self.history.build_sha256,'segment_context_build')
        return context

    def _episode(self,identity):
        row=self.db.execute('SELECT body,registry,mode,checksum FROM segment_episodes WHERE package=?',(identity,)).fetchone()
        require(row is not None and sha256((row[0]+row[1]+row[2]).encode()).hexdigest()==row[3], 'segment_episode_missing_or_corrupt')
        episode=parse_episode(row[0]);require(digest(episode)==identity,'segment_episode_pin')
        return episode,parse(CapabilityRegistry,row[1]),row[2]

    def _retain(self,scope,episode,segment,*,serial,instance):
        for locale in ('en','pt-BR'):
            raw=wrap_records(compile_segment(segment,locale),serial=serial,instance_id=instance,program_revision=segment.revision)
            validate_payload(raw,capabilities=self.history.capability_mask)
            row=(scope,digest(segment),locale,episode,canonical(segment),raw,sha256(raw).hexdigest())
            self.db.execute('INSERT OR IGNORE INTO segment_programs VALUES(?,?,?,?,?,?,?)',row)
            actual=self.db.execute('SELECT scope,package,locale,episode,body,payload,checksum FROM segment_programs '
                'WHERE scope=? AND package=? AND locale=?',row[:3]).fetchone()
            require(actual==row,'immutable_segment_package_changed')

    def payload(self,scope,package,language):
        row=self.db.execute('SELECT body,payload,checksum,episode FROM segment_programs WHERE scope=? AND package=? AND locale=?',
                           (scope,package,language)).fetchone()
        require(row is not None and sha256(row[1]).hexdigest()==row[2],'segment_payload_missing_or_corrupt')
        segment=parse(QuestSegment,row[0]);meta=validate_payload(row[1],capabilities=self.history.capability_mask)
        require(digest(segment)==package==meta['package_sha256'] and segment.segment_ordinal==meta['segment_ordinal']
                and segment.revision==meta['revision'],'segment_payload_binding')
        return row[1],segment,row[3]

    def create_episode(self,*,branch,store_id,serial,instance_id,request_id,context,registry,producer,mode='synthetic_fixture'):
        """One durable attempt, no automatic retry even if producer raises/times out."""
        require(callable(producer) and type(request_id) is str and 0<len(request_id)<=96,'segment_producer_request')
        context=parse(AdmissionContext,context);registry=parse(CapabilityRegistry,registry)
        require(context.build_sha256==registry.build_sha256==self.history.build_sha256,'segment_initial_build')
        scope=self.scope(branch,store_id,serial,instance_id)
        binding=digest([digest(context),digest(registry),mode,serial,instance_id]);prior=self.db.execute(
            'SELECT binding,state,episode FROM segment_jobs WHERE scope=? AND request=?',(scope,request_id)).fetchone()
        if prior:
            require(prior[0]==binding,'segment_request_rebound')
            require(prior[1]=='ready','segment_model_outcome_unknown')
            episode,_,_=self._episode(prior[2]);return self.payload(scope,digest(episode.segments[0]),'en')[0]
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            require(self.db.execute('SELECT count(*) FROM segment_jobs').fetchone()[0]<self.max_model_attempts,
                    'segment_attempt_budget_exhausted')
            self.db.execute('INSERT INTO segment_jobs VALUES(?,?,?,?,NULL)',(scope,request_id,binding,'unknown'))
        # All failed/uncertain outcomes retain their attempt. No provider work is
        # performed by a transport read or inferred from a model's own claims.
        candidate=producer(context=context,registry=registry,schema=EpisodeProgram)
        episode=parse_episode(candidate);admit_episode(episode,registry,context,mode=mode)
        require(episode.segments[0].segment_ordinal==0 and episode.segments[0].revision==1,'segment_initial_revision')
        body,pack=canonical(episode),canonical(registry);identity=digest(episode)
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO segment_episodes VALUES(?,?,?,?,?)',
                (identity,body,pack,mode,sha256((body+pack+mode).encode()).hexdigest()))
            self._episode(identity)
            self._retain(scope,identity,episode.segments[0],serial=serial,instance=instance_id)
            self.db.execute('UPDATE segment_jobs SET state=?,episode=? WHERE scope=? AND request=?',('ready',identity,scope,request_id))
        return self.payload(scope,digest(episode.segments[0]),'en')[0]

    def retain_admitted_episode(self,snapshot,*,serial,instance,candidate):
        """Main-thread publication step after the bounded SDK worker returns."""
        episode=parse_episode(candidate.episode)
        registry=parse(CapabilityRegistry,candidate.registry)
        context=parse(AdmissionContext,candidate.admission_context)
        require(snapshot.build_sha256==registry.build_sha256==self.history.build_sha256
                and episode.segments[0].segment_ordinal==0 and episode.segments[0].revision==1
                and candidate.records.program_sha256==digest(episode.segments[0]),'segment_admitted_candidate_binding')
        admit_episode(episode,registry,context)
        scope=self.scope(snapshot.branch_id,snapshot.storage.store_id,serial,instance.hex())
        body,pack=canonical(episode),canonical(registry);identity=digest(episode);mode='synthetic_fixture'
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO segment_episodes VALUES(?,?,?,?,?)',
                (identity,body,pack,mode,sha256((body+pack+mode).encode()).hexdigest()))
            self._episode(identity)
            self._retain(scope,identity,episode.segments[0],serial=serial,instance=instance)
        return identity

    def _boundary(self,snapshot,control_raw,old_payload,language,session_id,ring):
        require(snapshot.build_sha256==self.history.build_sha256 and language==snapshot.language
                and type(session_id) is str and 0<len(session_id)<=96 and ring is not None,'segment_request_binding')
        control=decode_control(control_raw,snapshot);storage=snapshot.storage;selected=storage.slots[control['slot']]
        require(control['format_version']==2 and storage.version==5 and ring.version==2
                and ring.epoch>0 and ring.store_id==storage.store_id,'segment_protocol_required')
        require(storage.saved_generation==snapshot.save_counter==ring.saved_generation,'segment_save_watermark')
        if control['goal']==4:
            require(storage.saved_generation>0 and storage.mutation_revision==storage.saved_mutation_revision,
                    'segment_boundary_not_saved')
            require(storage.archive_count<0xffffffff and selected.segment_ordinal<0xffffffff,'segment_counter_exhausted')
        require(storage.mutation_revision<0xffffffff and selected.revision<0xffffffff,'segment_counter_exhausted')
        require(all(e.mutation_revision<=storage.mutation_revision for e in ring.events),'segment_future_event')
        scope=self.scope(snapshot.branch_id,storage.store_id,selected.serial,selected.instance_id)
        retained,parent,episode=self.payload(scope,selected.package_sha256,language)
        require(retained==old_payload and parent.segment_ordinal==selected.segment_ordinal
                and parent.revision==selected.revision,'segment_old_pin_mismatch')
        require(selected.checkpoint<len(parent.nodes),'segment_checkpoint_bounds')
        action_mask=sum(1<<n.id for n in parent.nodes if n.op=='action')
        require(selected.committed_effects & ~action_mask==0
                and selected.committed_effects>>selected.checkpoint==0,'segment_effect_mask_invalid')
        checkpoint=checkpoint_bytes(selected)
        # Raw storage is reconstructed only for new v5 live snapshots. Legacy
        # ancestry below is always read from retained original bytes.
        raw=storage_bytes(storage)
        require(raw[64+96*control['slot']:160+96*control['slot']]==checkpoint,'segment_pending_effect')
        key=(scope,session_id,ring.epoch)
        prior=self.db.execute('SELECT sequence FROM segment_observations WHERE scope=? AND session=? AND epoch=?',key).fetchone()
        require(prior is None or snapshot.sequence>=prior[0],'segment_stale_request')
        with self.db:self.db.execute('INSERT INTO segment_observations VALUES(?,?,?,?) ON CONFLICT(scope,session,epoch) '
            'DO UPDATE SET sequence=max(sequence,excluded.sequence)',(*key,snapshot.sequence))
        return control,scope,parent,episode,raw

    def prepare(self,snapshot,control_raw,old_payload,*,language,session_id,ring):
        control,scope,parent,episode_id,raw=self._boundary(snapshot,control_raw,old_payload,language,session_id,ring)
        if control['goal']!=4:
            return self.replan(snapshot,control,scope,parent,episode_id,language,ring)
        require(not parent.final and parent.nodes[control['checkpoint']].op=='next_segment','segment_terminal_boundary_required')
        episode,registry,mode=self._episode(episode_id)
        selected=snapshot.storage.slots[control['slot']]
        require(selected.segment_ordinal+1<len(episode.segments),'segment_episode_exhausted')
        next_segment=episode.segments[selected.segment_ordinal+1].model_copy(update={'revision':selected.revision+1})
        next_segment=parse(QuestSegment,next_segment)
        context=self._context(snapshot,ring)
        outcomes=self._observed_outcomes(scope,parent,selected,registry,snapshot)
        admit_segment(next_segment,registry,context,mode=mode,prior_outcomes=outcomes)
        identity=digest([scope,raw.hex(),selected.package_sha256,4])
        binding=digest([identity,episode_id,segment_content_digest(next_segment)])
        old=self.db.execute('SELECT binding,state,new_package FROM segment_transitions WHERE identity=?',(identity,)).fetchone()
        if old:
            require(old[0]==binding,'segment_transition_rebound')
            require(old[1]=='proposed','segment_transition_not_proposal')
            return self.payload(scope,old[2],language)[0]
        old_payloads=tuple(self.payload(scope,selected.package_sha256,l)[0] for l in ('en','pt-BR'))
        head=operation_commitment(snapshot.storage,selected,V5_SEGMENT_SEAL)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            self._retain(scope,episode_id,next_segment,serial=selected.serial,instance=selected.instance_id)
            response=self.payload(scope,digest(next_segment),language)[0]
            archive_operation(self.history,raw_storage=raw,storage=snapshot.storage,slot=control['slot'],checkpoint=selected,
                operation=SEGMENT_SEAL,branch=snapshot.branch_id,session=session_id,ring=ring,payloads=old_payloads)
            self.db.execute('INSERT INTO segment_transitions VALUES(?,?,?,?,?,?,?,?,?,?)',
                (identity,scope,binding,'proposed',checkpoint_bytes(selected),raw,digest(next_segment),head,response,episode_id))
        return response

    async def prepare_async(self,snapshot,control_raw,old_payload,*,language,session_id,ring,trainer_context):
        """Only the model runs off-thread; all archive/history DB work stays owned."""
        control=decode_control(control_raw,snapshot)
        if control['goal']==4:
            return self.prepare(snapshot,control_raw,old_payload,language=language,session_id=session_id,ring=ring)
        control,scope,parent,episode_id,_=self._boundary(snapshot,control_raw,old_payload,language,session_id,ring)
        request=self._replan_start(snapshot,control,scope,parent,episode_id,language,ring)
        if isinstance(request,bytes):return request
        args=self._producer_arguments(request,trainer_context=trainer_context)
        candidate=await asyncio.to_thread(self.successor_producer,**args)
        return self._replan_finish(request,candidate)

    def replan(self,snapshot,control,scope,parent,episode_id,language,ring):
        request=self._replan_start(snapshot,control,scope,parent,episode_id,language,ring)
        if isinstance(request,bytes):return request
        candidate=self.successor_producer(**self._producer_arguments(request))
        return self._replan_finish(request,candidate)

    def _replan_start(self,snapshot,control,scope,parent,episode_id,language,ring):
        require(callable(self.successor_producer),'segment_insegment_producer_required')
        episode,registry,mode=self._episode(episode_id)
        # The active accepted version can have a revision advanced by earlier HNS.
        episode=parse_episode(episode.model_copy(update={'segments':tuple(
            parent if s.segment_ordinal==parent.segment_ordinal else s for s in episode.segments)}))
        selected=snapshot.storage.slots[control['slot']]
        context=self._context(snapshot,ring)
        outcomes=self._observed_outcomes(scope,parent,selected,registry,snapshot)
        observations=digest([context.facts,context.resources,outcomes])
        request=digest(['HNS2-insegment',selected.package_sha256,selected.checkpoint,selected.committed_effects,control['goal'],observations])
        binding=digest([episode_id,parent.segment_ordinal,selected.package_sha256,selected.checkpoint,selected.committed_effects,control['goal'],observations])
        old=self.db.execute('SELECT binding,state,episode FROM segment_jobs WHERE scope=? AND request=?',(scope,request)).fetchone()
        work=dict(snapshot=snapshot,control=control,scope=scope,parent=parent,episode_id=episode_id,episode=episode,
            registry=registry,mode=mode,selected=selected,context=context,outcomes=outcomes,request=request,language=language)
        if old:
            require(old[0]==binding and old[1]=='successor_ready','segment_model_outcome_unknown')
            raw,candidate,retained_id=self.payload(scope,old[2],language)
            retained,_,_=self._episode(retained_id)
            self._validate_replan(work,candidate,retained)
            return raw
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            require(self.db.execute('SELECT count(*) FROM segment_replan_attempts WHERE scope=? AND package=?',
                (scope,selected.package_sha256)).fetchone()[0]<self.max_successor_attempts,'segment_attempt_budget_exhausted')
            self.db.execute('INSERT INTO segment_jobs VALUES(?,?,?,?,NULL)',(scope,request,binding,'unknown'))
            self.db.execute('INSERT INTO segment_replan_attempts VALUES(?,?,?)',(scope,selected.package_sha256,request))
        return work

    def _producer_arguments(self,work,*,trainer_context=None):
        selected=work['selected']
        args=dict(parent=work['parent'],context=work['context'],registry=work['registry'],
            checkpoint=selected.checkpoint,goal=work['control']['goal'],schema=QuestSegment)
        if getattr(self.successor_producer,'produces_episode',False):
            args.update(episode=work['episode'],committed_effect_mask=selected.committed_effects,
                prior_outcomes=work['outcomes'],trainer_context=trainer_context,request_id=work['request'],schema=EpisodeProgram)
        return args

    def _validate_replan(self,work,candidate,episode):
        selected=work['selected']
        if getattr(self.successor_producer,'produces_episode',False):
            admit_episode_successor(work['episode'],episode,work['registry'],work['context'],
                segment_ordinal=selected.segment_ordinal,checkpoint=selected.checkpoint,
                committed_effect_mask=selected.committed_effects,goal=work['control']['goal'],
                mode=work['mode'],prior_outcomes=work['outcomes'])
        else:
            admit_segment_successor(work['parent'],candidate,work['registry'],work['context'],checkpoint=selected.checkpoint,
                committed_effect_mask=selected.committed_effects,goal=work['control']['goal'],mode=work['mode'],prior_outcomes=work['outcomes'])

    def _replan_finish(self,work,produced):
        selected=work['selected'];scope=work['scope'];episode_id=work['episode_id']
        episode=parse_episode(produced) if getattr(self.successor_producer,'produces_episode',False) else work['episode']
        candidate=episode.segments[selected.segment_ordinal] if getattr(self.successor_producer,'produces_episode',False) else parse(QuestSegment,produced)
        self._validate_replan(work,candidate,episode)
        with self.db:
            if getattr(self.successor_producer,'produces_episode',False):
                body,pack,mode=canonical(episode),canonical(work['registry']),work['mode'];episode_id=digest(episode)
                self.db.execute('INSERT OR IGNORE INTO segment_episodes VALUES(?,?,?,?,?)',
                    (episode_id,body,pack,mode,sha256((body+pack+mode).encode()).hexdigest()))
                self._episode(episode_id)
            self._retain(scope,episode_id,candidate,serial=selected.serial,instance=selected.instance_id)
            self.db.execute('UPDATE segment_jobs SET state=?,episode=? WHERE scope=? AND request=?',
                ('successor_ready',digest(candidate),scope,work['request']))
        return self.payload(scope,digest(candidate),work['language'])[0]

    def response_ack(self,snapshot,control_raw,payload):
        control=decode_control(control_raw,snapshot)
        if control['goal']!=4:
            require(validate_payload(payload)['segment_ordinal']==control['segment_ordinal'],'segment_insegment_ack')
            return 0
        selected=snapshot.storage.slots[control['slot']]
        scope=self.scope(snapshot.branch_id,snapshot.storage.store_id,selected.serial,selected.instance_id)
        identity=digest([scope,storage_bytes(snapshot.storage).hex(),selected.package_sha256,4])
        row=self.db.execute('SELECT old_storage,old_checkpoint,new_head FROM segment_transitions '
            'WHERE identity=? AND scope=? AND new_package=?',
            (identity,scope,validate_payload(payload)['package_sha256'])).fetchone()
        require(self.payload(scope,validate_payload(payload)['package_sha256'],snapshot.language)[0]==payload, 'segment_ack_payload')
        require(row is not None and decode_storage(row[0])==snapshot.storage
                and row[1]==checkpoint_bytes(selected),'segment_archive_ack_missing')
        link=read_link(self.db,storage=as_next_head(snapshot.storage,row[2]),branch=snapshot.branch_id,
            build_sha256=self.history.build_sha256,head=row[2],ordinal=snapshot.storage.archive_count+1)
        require(link.operation==V5_SEGMENT_SEAL and link.raw_checkpoint==row[1],'segment_archive_ack_corrupt')
        return 1

    def validate_successor_response(self,snapshot,control_raw,old_payload,payload,*,language,session_id,ring):
        """Recheck a finished background proposal against the current native facts."""
        control,scope,parent,episode_id,_=self._boundary(snapshot,control_raw,old_payload,language,session_id,ring)
        selected=snapshot.storage.slots[control['slot']]
        package=validate_payload(payload,capabilities=self.history.capability_mask)['package_sha256']
        retained,candidate,new_episode_id=self.payload(scope,package,language)
        require(payload==retained,'segment_successor_response_binding')
        episode,registry,mode=self._episode(episode_id)
        episode=parse_episode(episode.model_copy(update={'segments':tuple(parent if s.segment_ordinal==parent.segment_ordinal else s
            for s in episode.segments)}))
        proposed,_,_=self._episode(new_episode_id)
        self._validate_replan(dict(selected=selected,episode=episode,parent=parent,registry=registry,
            context=self._context(snapshot,ring),control=control,mode=mode,
            outcomes=self._observed_outcomes(scope,parent,selected,registry,snapshot)),candidate,proposed)
        return payload

    def _observed_outcomes(self,scope,parent,selected,registry,snapshot):
        outcomes=set()
        def apply(program,checkpoint):
            for node in program.nodes:
                if checkpoint.committed_effects & (1<<node.id):
                    require(node.op=='action','segment_historical_nonaction_receipt')
                    cap=next(c for c in registry.capabilities if c.id==node.capability)
                    variant=next(v for v in cap.variants if v.arguments==node.arguments and v.condition==node.condition)
                    if variant.outcome!='none':outcomes.add(variant.outcome)
        apply(parent,selected)
        for link in links(self.db,storage=snapshot.storage,branch=snapshot.branch_id,build_sha256=self.history.build_sha256):
            if link.operation!=V5_SEGMENT_SEAL or link.checkpoint.serial!=selected.serial:continue
            require(link.checkpoint.instance_id==selected.instance_id and link.checkpoint.segment_ordinal<selected.segment_ordinal,
                    'segment_historical_identity')
            _,program,_=self.payload(scope,link.checkpoint.package_sha256,snapshot.language);apply(program,link.checkpoint)
        return tuple(sorted(outcomes))

    def observe(self,snapshot):
        """Return accepted current segment only from its exact current native pin.

        Does not mutate an accepted package or make newer state survive rollback.
        The immutable proposal journal may contain future candidates indefinitely.
        """
        observed=[]
        for selected in snapshot.storage.slots:
            if not selected.status:continue
            scope=self.scope(snapshot.branch_id,snapshot.storage.store_id,selected.serial,selected.instance_id)
            rows=self.db.execute('SELECT old_storage,old_checkpoint,new_head,new_package FROM segment_transitions WHERE scope=? AND new_package=?',
                                (scope,selected.package_sha256)).fetchall()
            if not rows:continue
            ancestry={link.head:link for link in links(self.db,storage=snapshot.storage,branch=snapshot.branch_id,
                build_sha256=self.history.build_sha256)}
            # Identical next bytes may have been declined at several saved heads.
            # Only the seal in this current native ancestry can identify acceptance.
            matching=[row for row in rows if row[2] in ancestry and ancestry[row[2]].operation==V5_SEGMENT_SEAL
                      and ancestry[row[2]].raw_checkpoint==row[1]]
            require(matching,'segment_acceptance_ancestry')
            for row in matching:
                old=decode_storage(row[0]);old_slot=next(s for s in old.slots if s.serial==selected.serial)
                require(selected.segment_ordinal==old_slot.segment_ordinal+1 and selected.revision==old_slot.revision+1,
                        'segment_accepted_identity')
            observed.append({'serial':selected.serial,'instance_id':selected.instance_id,
                'segment_ordinal':selected.segment_ordinal,'package_sha256':selected.package_sha256,
                'episode_completed':selected.status==2,'source':'current_native_snapshot'})
        return tuple(observed)


def storage_bytes(storage):
    """Encode a decoded nonpending v5 snapshot, validating roundtrip coherence."""
    require(storage.version==5,'segment_storage_version')
    import zlib
    raw=bytearray(256)
    struct.pack_into('<IHHIII',raw,0,0x32534348,5,256,storage.saved_generation,storage.mutation_revision,storage.next_serial)
    raw[20:36]=bytes.fromhex(storage.store_id)
    struct.pack_into('<I',raw,40,storage.saved_mutation_revision)
    raw[44:60]=bytes.fromhex(storage.archive_head);struct.pack_into('<I',raw,60,storage.archive_count)
    for i,slot in enumerate(storage.slots):
        if slot.status:raw[64+96*i:160+96*i]=checkpoint_bytes(slot)
    struct.pack_into('<I',raw,36,zlib.crc32(raw))
    require(decode_storage(bytes(raw))==storage,'segment_storage_roundtrip')
    return bytes(raw)


def as_next_head(storage,head):
    from dataclasses import replace
    return replace(storage,archive_count=storage.archive_count+1,archive_head=head,
                   mutation_revision=storage.mutation_revision+1)
