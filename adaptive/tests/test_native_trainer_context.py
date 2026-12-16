"""Real TGX1 decoder -> context and native HER1/HHR1 integration tests."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import json
import struct
import tempfile
import unittest
import zlib

from companion.dynamic_history import (NativeHistoryStore,decode_ring,observed_events,
    retire_request,decode_retirement_response,UNKNOWN)
from companion.native_trainer_context import (NativeContextAdapter,NativeContextScope,
    SavedStorageBinding,trainer_context_from_snapshot)
from companion.quest_program_service import (QualificationService,QualificationCandidate,
    decode_snapshot,decode_storage,wrap_records)
from test_quest_program_service import BUILD,records,snapshot,storage


def ring(*,epoch=1,last=1,kinds=(6,),mutation=1,generation=10,serial=0,instance=b'\0'*16):
    raw=bytearray(1088)
    count=len(kinds)
    struct.pack_into('<9I',raw,0,0x31524548,1,1088,2*last+2,count,last,epoch,max(0,last-16),generation)
    raw[36:52]=b's'*16;struct.pack_into('<I',raw,52,2*last+2)
    for sequence,kind in zip(range(last-count+1,last+1),kinds):
        index=(sequence-1)%16;at=64+index*64
        struct.pack_into('<9I',raw,at,sequence,sequence*3,mutation,generation,serial,
                         0 if serial else UNKNOWN,kind,0,1 if kind==1 else UNKNOWN)
        raw[at+36:at+52]=instance
        struct.pack_into('<3I',raw,at+52,0 if kind in (5,6) else 1,UNKNOWN,0)
    return bytes(raw)


def completed_storage(payload,*,saved=True):
    raw=bytearray(storage(active=payload))
    struct.pack_into('<I',raw,12,3)
    struct.pack_into('<I',raw,40,3 if saved else 2)
    raw[64+58]=2
    struct.pack_into('<I',raw,64+76,3)
    struct.pack_into('<I',raw,64+80,1)
    struct.pack_into('<I',raw,36,0);struct.pack_into('<I',raw,36,zlib.crc32(raw))
    return bytes(raw)


class NativeTrainerTests(unittest.TestCase):
    def test_real_decoder_preserves_inventory_party_identity_and_explicit_unknowns(self):
        observed=decode_snapshot(snapshot(),BUILD,'isolated')
        context=trainer_context_from_snapshot(observed,observed_at=1)
        self.assertEqual(context.party[0].moves[0].max_pp,35)
        self.assertEqual(context.inventory.quantity(77),1)
        self.assertEqual(context.inventory.quantity(99),0)
        self.assertEqual(context.party[0].individual_id,'native:0000007b:000004d2')
        self.assertEqual(context.selected_companion.individual_id,context.party[0].individual_id)
        self.assertIsNone(context.inventory.coins)
        self.assertIsNone(context.provenance.save_head_sha256)
        self.assertIn('ordinary_save_head',context.unavailable_fields)
        self.assertEqual(context.provenance.persistence,'unsaved')
        self.assertIn('events',context.unavailable_domains)
        self.assertIsNone(trainer_context_from_snapshot(replace(observed,founder_status=2,founder_slot=None)).selected_companion.individual_id)

    def test_adapter_never_calls_snapshot_differences_actions_and_refuses_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter=NativeContextAdapter(Path(tmp)/'ctx.sqlite',clock=lambda:1)
            observed=decode_snapshot(snapshot(seq=3),BUILD,'isolated')
            self.assertFalse(adapter.observe(observed).recent_events)
            self.assertFalse(adapter.observe(replace(observed,money=1,sequence=4)).recent_events)
            with self.assertRaisesRegex(ValueError,'stale_native_context'):adapter.observe(observed)
            adapter.close()
            adapter=NativeContextAdapter(Path(tmp)/'ctx.sqlite',clock=lambda:1)
            with self.assertRaisesRegex(ValueError,'stale_native_context'):adapter.observe(observed)
            adapter.close()

    def test_ring_choice_attempt_cancel_and_commit_keep_actual_meaning(self):
        decoded=decode_ring(ring(last=5,kinds=(6,9,1,2,4)))
        observed=decode_snapshot(snapshot(),BUILD,'isolated')
        with tempfile.TemporaryDirectory() as tmp:
            adapter=NativeContextAdapter(Path(tmp)/'ctx.sqlite',clock=lambda:1)
            ctx=adapter.observe(observed,session_id='process1',ring=decoded)
            self.assertEqual([(e.kind,e.phase) for e in ctx.recent_events],
                [('load','observed'),('presentation','observed'),('choice','completed'),('action','attempted'),('cancellation','cancelled')])
            self.assertEqual(ctx.recent_events[2].choice_index,1)
            self.assertIsNone(ctx.recent_events[2].before_state_sha256)
            self.assertIsNone(ctx.recent_events[2].after_state_sha256)
            self.assertTrue(ctx.recent_events[2].observation_sha256)
            self.assertIn('saved_event_ancestry',ctx.unavailable_fields)
            adapter.close()

    def test_ring_wrap_retains_sixteen_in_order_and_projection_is_bounded(self):
        decoded=decode_ring(ring(last=40,kinds=(2,)*16))
        self.assertEqual([e.sequence for e in decoded.events],list(range(25,41)))
        observed=decode_snapshot(snapshot(),BUILD,'isolated')
        with tempfile.TemporaryDirectory() as tmp:
            adapter=NativeContextAdapter(Path(tmp)/'ctx.sqlite',clock=lambda:1)
            ctx=adapter.observe(observed,session_id='process1',ring=decoded)
            self.assertLessEqual(len(json.dumps(ctx.project()).encode()),16384)
            self.assertEqual(len(ctx.project()['recent_events']),16)
            adapter.close()

    def test_torn_changed_and_wrong_epoch_events_fail_closed(self):
        raw=bytearray(ring());struct.pack_into('<I',raw,12,3)
        with self.assertRaisesRegex(ValueError,'invalid_native_ring'):decode_ring(bytes(raw))
        with tempfile.TemporaryDirectory() as tmp:
            journal=NativeHistoryStore(Path(tmp)/'history.sqlite',build_sha256=BUILD)
            journal.observe(ring(),branch='isolated',session='process')
            with self.assertRaisesRegex(ValueError,'native_event_changed'):
                journal.observe(ring(kinds=(2,)),branch='isolated',session='process')
            newer=journal.observe(ring(epoch=2),branch='isolated',session='process')
            self.assertEqual(newer.epoch,2)
            with self.assertRaisesRegex(ValueError,'stale_native_ring'):
                journal.observe(ring(),branch='isolated',session='process')
            journal.close()

    def test_context_uses_only_current_epoch_after_load_and_session_after_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter=NativeContextAdapter(Path(tmp)/'ctx.sqlite',clock=lambda:1)
            original=decode_snapshot(snapshot(seq=8),BUILD,'isolated')
            old=adapter.observe(original,session_id='process',ring=decode_ring(ring(last=2,kinds=(2,3))))
            current=adapter.observe(replace(original,sequence=1),session_id='process',ring=decode_ring(ring(epoch=2)))
            self.assertEqual([e.kind for e in current.recent_events],['load'])
            self.assertEqual([e.kind for e in old.recent_events],['action','action'])
            adapter.observe(replace(original,sequence=1),session_id='new-process',ring=decode_ring(ring()))
            adapter.close()

    def test_native_successful_save_ack_is_distinct_from_independent_flash_proof(self):
        observed=decode_snapshot(snapshot(),BUILD,'isolated')
        base=trainer_context_from_snapshot(observed,scope=NativeContextScope(native_epoch=1),observed_at=1)
        events=observed_events(decode_ring(ring(last=3,kinds=(2,3,5))),base.provenance)
        self.assertTrue(events[1].native_save_acknowledged)
        self.assertEqual(events[1].native_save_generation,10)
        self.assertEqual(events[1].provenance.persistence,'unsaved')
        self.assertIsNone(events[1].provenance.save_head_sha256)

    def test_completed_archive_is_committed_before_ack_and_never_auto_retried(self):
        payload=wrap_records(records(),serial=1,instance_id=b'i'*16)
        completed=completed_storage(payload)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'history.sqlite'
            journal=NativeHistoryStore(path,build_sha256=BUILD)
            observed=journal.observe(ring(last=2,kinds=(3,5),mutation=3),branch='isolated',session='process')
            lookup=lambda *args:(payload,)
            command=journal.archive_completed(completed,ring=observed,branch='isolated',session='process',payload_lookup=lookup)
            self.assertEqual(len(command),256)
            self.assertEqual(journal.db.execute('SELECT COUNT(*) FROM native_archives').fetchone()[0],1)
            self.assertEqual(struct.unpack_from('<I',command,112)[0],zlib.crc32(command[:112]+b'\0'*4))
            self.assertIsNone(journal.archive_completed(completed,ring=observed,branch='isolated',session='process',payload_lookup=lookup))
            journal.close()
            journal=NativeHistoryStore(path,build_sha256=BUILD)
            self.assertIsNone(journal.archive_completed(completed,ring=observed,branch='isolated',session='process',payload_lookup=lookup))
            response=bytearray(command);struct.pack_into('<I',response,12,2);struct.pack_into('<3I',response,116,0,4,10)
            result=journal.record_response(bytes(response),branch='isolated',session='process')
            self.assertTrue(result['ordinary_save_required'])
            with self.assertRaisesRegex(ValueError,'retirement_response_scope'):
                journal.record_response(bytes(response),branch='other',session='process')
            restored=journal.observe(ring(epoch=2,kinds=(6,),mutation=3),branch='isolated',session='process')
            after_load=journal.archive_completed(completed,ring=restored,branch='isolated',session='process',payload_lookup=lookup)
            self.assertEqual(struct.unpack_from('<I',after_load,16)[0],2)
            journal.close()

    def test_unsaved_completion_or_missing_native_save_cannot_get_retirement(self):
        payload=wrap_records(records(),serial=1,instance_id=b'i'*16)
        with tempfile.TemporaryDirectory() as tmp:
            journal=NativeHistoryStore(Path(tmp)/'history.sqlite',build_sha256=BUILD)
            args=dict(branch='isolated',session='process',payload_lookup=lambda *args:(payload,))
            self.assertIsNone(journal.archive_completed(completed_storage(payload,saved=False),ring=decode_ring(ring(kinds=(5,),mutation=3)),**args))
            self.assertIsNone(journal.archive_completed(completed_storage(payload),ring=decode_ring(ring(kinds=(3,),mutation=3)),**args))
            with self.assertRaisesRegex(ValueError,'retirement_payload_mismatch'):
                journal.archive_completed(completed_storage(payload),ring=decode_ring(ring(kinds=(5,),mutation=3)),
                    **(args|{'payload_lookup':lambda *args:(wrap_records(records(),serial=2,instance_id=b'i'*16),)}))
            journal.close()

    def test_service_passes_real_context_only_to_declared_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            captured=[]
            def backend(native,*,slot,language,trainer_context):
                captured.append(trainer_context)
                return QualificationCandidate(records(language),BUILD,1)
            backend.accepts_trainer_context=True
            adapter=NativeContextAdapter(Path(tmp)/'ctx.sqlite',clock=lambda:1)
            service=QualificationService(Path(tmp)/'programs.sqlite',build_sha256=BUILD,backend=backend,context_adapter=adapter)
            service.resolve(decode_snapshot(snapshot(),BUILD,'isolated'),slot=0,language='en',session_id='process',ring=decode_ring(ring()))
            self.assertEqual(captured[0].inventory.quantity(77),1)
            self.assertEqual(captured[0].recent_events[0].kind,'load')
            service.close();adapter.close()


if __name__=='__main__':unittest.main()
