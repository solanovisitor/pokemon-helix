"""Native-head ancestry, rollback and bounded public completed-project history."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
import zlib

from companion.archive_chain import (EMPTY_HEAD, archive_commitment, completed_checkpoint,
    project_archives, project_instance_id)
from companion.dynamic_history import NativeHistoryStore, decode_ring
from companion.native_trainer_context import NativeContextAdapter, trainer_context_from_snapshot
from companion.npc_game_context import NativeDialogueCapture, RecentNativeContextReader, parse_native_request
from companion.quest_program_service import SavedSlot, StorageSnapshot, decode_snapshot, decode_storage, wrap_records
from game_agents.trainer_context import canonical
from test_native_trainer_context import completed_storage, ring
from test_npc_game_context import LAUNCH, fresh_wire
from test_quest_program_service import BUILD, records, snapshot, storage


def seal(raw):
    raw = bytearray(raw)
    struct.pack_into('<I',raw,36,0)
    struct.pack_into('<I',raw,36,zlib.crc32(raw))
    return bytes(raw)


def v3(raw, *, head=EMPTY_HEAD, count=0):
    raw=bytearray(raw)
    struct.pack_into('<H',raw,4,3)
    raw[44:60]=bytes.fromhex(head)
    struct.pack_into('<I',raw,60,count)
    return seal(raw)


def native_retired(raw, slot=0):
    """Host fixture transition; native C hash/retirement has a separate harness."""
    value=decode_storage(raw)
    head=archive_commitment(value,value.slots[slot])
    changed=bytearray(raw)
    changed[64+slot*96:160+slot*96]=bytes(96)
    struct.pack_into('<I',changed,12,value.mutation_revision+1)
    return v3(changed,head=head,count=value.archive_count+1)


def with_storage(raw):
    wire=bytearray(snapshot())
    wire[-256:]=raw
    decoded=decode_storage(raw)
    struct.pack_into('<II',wire,80,decoded.next_serial,decoded.mutation_revision)
    return decode_snapshot(bytes(wire),BUILD,'isolated')


class ArchiveChainTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.history=NativeHistoryStore(self.root/'history.sqlite',build_sha256=BUILD)
        self.payload=wrap_records(records(),serial=1,instance_id=b'i'*16)
        self.completed=v3(completed_storage(self.payload))

    def tearDown(self):
        self.history.close();self.temp.cleanup()

    def archive(self,raw,payload=None):
        observed=decode_storage(raw)
        command=self.history.archive_completed(raw,ring=decode_ring(ring(kinds=(5,),
            mutation=observed.saved_mutation_revision,generation=observed.saved_generation)),
            branch='isolated',session='session-'+str(observed.next_serial),
            payload_lookup=lambda *args:(payload or self.payload,))
        self.assertIsNotNone(command)
        return native_retired(raw)

    def test_fixed_cross_language_commitment_vector(self):
        slot=SavedSlot(2,(b'i'*16).hex(),(b'p'*32).hex(),1,2,6,28,11,1)
        value=StorageSnapshot((b's'*16).hex(),10,11,11,2,(slot,),3,EMPTY_HEAD,0)
        self.assertEqual(len(completed_checkpoint(slot)),96)
        self.assertEqual(archive_commitment(value,slot),'d5775bd0e9da29faf2a0c1e19ad9462c')
        for field,new in (('serial',2),('revision',3),('checkpoint',5),('committed_effects',12),
                          ('receipt_revision',12),('outcome',2)):
            self.assertNotEqual(archive_commitment(value,replace(slot,**{field:new})),
                                archive_commitment(value,slot))

    def test_queued_archive_never_becomes_retired_history_without_native_head(self):
        retired=self.archive(self.completed)
        before=project_archives(self.history.db,storage=decode_storage(self.completed),branch='isolated',build_sha256=BUILD)
        self.assertEqual(before.completed_instances,())
        projected=project_archives(self.history.db,storage=decode_storage(retired),branch='isolated',build_sha256=BUILD)
        self.assertEqual(projected.completed_instances,('instance:'+(b'i'*16).hex()+':serial:1',))
        self.assertEqual(projected.unavailable,())
        # No ACK response is required for recovery: observed head is authority.
        self.assertIsNone(self.history.db.execute('SELECT response FROM native_retirements').fetchone()[0])

    def test_old_save_and_alternate_future_select_only_their_actual_head(self):
        first=self.archive(self.completed)
        alternative_payload=wrap_records(records(),serial=1,instance_id=b'a'*16)
        alternative=self.archive(v3(completed_storage(alternative_payload)),alternative_payload)
        self.assertNotEqual(decode_storage(first).archive_head,decode_storage(alternative).archive_head)
        for raw,identity in ((first,b'i'*16),(alternative,b'a'*16)):
            values=project_archives(self.history.db,storage=decode_storage(raw),branch='isolated',build_sha256=BUILD)
            self.assertEqual(values.completed_instances,('instance:'+identity.hex()+':serial:1',))
        old=project_archives(self.history.db,storage=decode_storage(v3(storage())),branch='isolated',build_sha256=BUILD)
        self.assertEqual(old.completed_instances,())
        self.assertEqual(old.unavailable,())

    def test_missing_other_branch_and_counter_only_claims_are_unknown(self):
        retired=self.archive(self.completed)
        for branch in ('isolated','copied-branch'):
            current=decode_storage(retired)
            if branch=='isolated':current=replace(current,archive_head='ff'*16,saved_generation=99999)
            result=project_archives(self.history.db,storage=current,branch=branch,build_sha256=BUILD)
            self.assertEqual(result.completed_instances,())
            self.assertIn('progress.archived_projects',result.unavailable)

    def test_another_build_cannot_supply_current_npc_history(self):
        retired=self.archive(self.completed)
        with self.assertRaisesRegex(ValueError,'native_archive_ancestry_mismatch'):
            project_archives(self.history.db,storage=decode_storage(retired),branch='isolated',build_sha256='f'*64)
        observed=replace(with_storage(retired),build_sha256='f'*64)
        self.assertEqual(self.history.project(observed).completed_instances,())
        self.assertIn('progress.archived_projects',self.history.project(observed).unavailable)

    def test_corrupt_link_and_rewritten_archive_cannot_match_native_commitment(self):
        retired=self.archive(self.completed)
        self.history.db.execute("UPDATE native_archive_links SET ordinal=2")
        self.assertIn('progress.archived_projects',self.history.project(with_storage(retired)).unavailable)
        self.history.db.execute("UPDATE native_archive_links SET ordinal=1")
        identity,body=self.history.db.execute('SELECT identity,body FROM native_archives').fetchone()
        value=json.loads(body);raw=bytearray.fromhex(value['storage_wire_hex'])
        struct.pack_into('<I',raw,64+80,2)
        value['storage_wire_hex']=seal(raw).hex();body=canonical(value)
        self.history.db.execute('UPDATE native_archives SET body=?,sha=? WHERE identity=?',
            (body,sha256(body.encode()).hexdigest(),identity))
        self.assertIn('progress.archived_projects',self.history.project(with_storage(retired)).unavailable)

    def test_v2_history_and_migrated_missing_prefix_stay_explicitly_unknown(self):
        self.assertIn('progress.archived_projects',
            project_archives(self.history.db,storage=decode_storage(storage()),branch='isolated',build_sha256=BUILD).unavailable)
        raw=bytearray(v3(storage()));struct.pack_into('<I',raw,16,4)
        result=project_archives(self.history.db,storage=decode_storage(seal(raw)),branch='isolated',build_sha256=BUILD)
        self.assertEqual(result.completed_instances,())
        self.assertEqual(result.unavailable,('progress.archived_projects_before_migration',))

    def test_invalid_version_head_count_crc_and_capacity_refuse(self):
        initial=v3(storage())
        for offset,fmt,value in ((4,'H',6),(44,'I',1),(60,'I',1)):
            raw=bytearray(initial);struct.pack_into('<'+fmt,raw,offset,value)
            with self.assertRaises(ValueError):decode_storage(seal(raw))
        raw=bytearray(initial);raw[100]=1
        with self.assertRaises(ValueError):decode_storage(bytes(raw))

    def test_bounded_suffix_keeps_all_archive_links_and_serial_identity(self):
        prior=v3(storage())
        for serial in range(1,41):
            # The native contract permits one descriptive ID at different serials.
            payload=wrap_records(records(),serial=serial,instance_id=b'i'*16)
            raw=bytearray(completed_storage(self.payload))
            previous=decode_storage(prior)
            struct.pack_into('<II',raw,12,serial*3,serial+1)
            struct.pack_into('<I',raw,40,serial*3)
            struct.pack_into('<I',raw,64+48,serial)
            struct.pack_into('<I',raw,64+76,serial*3)
            raw=v3(raw,head=previous.archive_head,count=previous.archive_count)
            prior=self.archive(raw,payload)
        result=project_archives(self.history.db,storage=decode_storage(prior),branch='isolated',build_sha256=BUILD)
        self.assertEqual(len(result.completed_instances),32)
        self.assertTrue(result.completed_instances[0].endswith(':serial:9'))
        self.assertTrue(result.completed_instances[-1].endswith(':serial:40'))
        self.assertEqual(result.unavailable,('progress.older_archived_projects_omitted',))
        self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archive_links').fetchone()[0],40)
        complete=project_archives(self.history.db,storage=decode_storage(prior),branch='isolated',build_sha256=BUILD,limit=64)
        self.assertEqual(len(complete.completed_instances),40)
        self.assertFalse(complete.unavailable)

    def test_context_adapter_and_fresh_npc_share_proven_history_but_not_flash_claim(self):
        retired=self.archive(self.completed);self.history.db.commit()
        decoded=with_storage(retired)
        adapter=NativeContextAdapter(self.root/'context.sqlite',archive_reader=self.history.project)
        try:context=adapter.observe(decoded)
        finally:adapter.close()
        self.assertEqual(context.progress.completed_quests,self.history.project(decoded).completed_instances)
        self.assertNotIn('progress.archived_projects',context.unavailable_fields)
        self.assertEqual(context.provenance.persistence,'unsaved')
        self.assertIn('ordinary_save_head',context.unavailable_fields)
        request,capture=parse_native_request(fresh_wire())
        raw=bytearray(capture.capture);snap=bytearray(raw[64:2976]);snap[-256:]=retired
        struct.pack_into('<II',snap,80,decoded.storage.next_serial,decoded.storage.mutation_revision)
        raw[64:2976]=snap
        reader=RecentNativeContextReader(self.root/'context.sqlite',self.root/'history.sqlite',
            build_sha256=BUILD,branch='isolated',launcher_session=LAUNCH,clock=lambda:100)
        observation=reader.fresh(request,NativeDialogueCapture(bytes(raw),None,None))
        self.assertEqual(observation.context.progress.completed_quests,context.progress.completed_quests)
        self.assertEqual(observation.context.provenance.persistence,'unsaved')


if __name__=='__main__':unittest.main()
