"""Audit bounds and independent HCO5 verification; no ordinary-ROM claim."""
from dataclasses import asdict,replace
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
import zlib

from companion.quest_segment_service import storage_bytes
from companion.quest_program_service import wrap_records
from game_agents.quest_program import canonical,digest
from game_agents.quest_segments import compile_segment
from tests.test_segmented_episode import episode,storage,BUILD

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('field_audit',ROOT/'scripts/audit-field-research-saves.py')
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)


class ResearchAuditTests(unittest.TestCase):
    def test_localized_retained_payloads_require_same_mechanics_and_distinct_languages(self):
        segment=episode().segments[-1]
        en=wrap_records(compile_segment(segment,'en'),serial=1,instance_id='11'*16,program_revision=3)
        pt=wrap_records(compile_segment(segment,'pt-BR'),serial=1,instance_id='11'*16,program_revision=3)
        audit.consistent_payloads([en,pt],capabilities=1022)
        with self.assertRaisesRegex(ValueError,'duplicate retained payload language'):
            audit.consistent_payloads([en,en],capabilities=1022)
        tampered=bytearray(pt)
        action=next(i for i in range(pt[8]) if pt[80+i*16]==3)
        tampered[81+action*16]=11
        tampered[72:76]=bytes(4);struct.pack_into('<I',tampered,72,zlib.crc32(tampered))
        with self.assertRaisesRegex(ValueError,'retained locale mechanics differ'):
            audit.consistent_payloads([en,bytes(tampered)],capabilities=7166)

    def test_only_explicit_legacy_baseline_accepts_exact_empty_tail_and_derives_native_identity(self):
        kwargs=dict(trainer=0x12345678,namespace='ab'*12)
        empty=audit.saved_storage(bytes(256),allow_legacy_empty=True,**kwargs)
        self.assertEqual(empty['store_id'],'ab'*12+'78563412')
        self.assertEqual((empty['version'],empty['archive_count']),(0,0))
        for raw,legacy in ((bytes(256),False),(bytes(255)+b'\x01',True)):
            with self.assertRaisesRegex(ValueError,'invalid_storage_snapshot'):
                audit.saved_storage(raw,allow_legacy_empty=legacy,**kwargs)

    def seed(self):
        raw=bytearray(64);struct.pack_into('<H',raw,0,0x4A45)
        raw[2:5]=bytes((1,7,1));struct.pack_into('<H',raw,6,3);raw[50]=1
        raw[8:44]=bytes(range(36));raw[44:46]=bytes((3,2))
        struct.pack_into('<I',raw,60,zlib.crc32(raw[:60]))
        return {'expedition':{'raw':raw.hex()}}

    def test_research_bytes_preserve_identity_original_sample_and_exact_revision(self):
        seed=self.seed()
        collected=audit.expected_expedition(seed,dict(lab_phase=3,method=2,collections=1,processings=0,uses=0))
        processed=audit.expected_expedition(seed,dict(lab_phase=3,method=2,collections=1,processings=1,uses=1))
        self.assertEqual(collected[8:46],bytes.fromhex(seed['expedition']['raw'])[8:46])
        self.assertEqual(collected[2:6],bytes((2,95,1,2)))
        self.assertEqual(struct.unpack_from('<H',collected,6)[0],7)
        self.assertEqual(struct.unpack_from('<BBHHH',collected,52),(1,2,1,0,0))
        self.assertEqual(struct.unpack_from('<BBHHH',processed,52),(0,0,1,1,0))
        self.assertEqual(struct.unpack_from('<H',processed,6)[0],8)
        self.assertEqual(processed[46:52],struct.pack('<HHBB',10,8,0,50))

    def test_declared_counts_cannot_create_uncollected_or_rewrite_prepared_result(self):
        for bad in (dict(lab_phase=3,method=1,collections=0,processings=1,uses=0),
                    dict(lab_phase=2,method=1,collections=1,processings=0,uses=0),
                    dict(lab_phase=3,method=1,collections=1,processings=0,uses=1)):
            with self.assertRaises(ValueError):audit.expected_expedition(self.seed(),bad)
        ready=audit.expected_expedition(self.seed(),dict(lab_phase=2,method=1,collections=0,processings=0,uses=0))
        with self.assertRaisesRegex(ValueError,'rewrites completed preparation'):
            audit.expected_expedition({'expedition':{'raw':ready.hex()}},dict(lab_phase=3,method=2,collections=0,processings=0,uses=0))

    def test_independent_retirement_hash_binds_original_checkpoint_and_retained_program(self):
        segment=episode().segments[-1]
        payload=wrap_records(compile_segment(segment,'en'),serial=1,instance_id='11'*16,program_revision=3)
        original=storage(digest(segment),ordinal=2)
        selected=replace(original.slots[0],status=2,outcome=2)
        original=replace(original,slots=(selected,original.slots[1]))
        wire=storage_bytes(original);cp=wire[64:160]
        head=sha256(b'HCO5'+bytes.fromhex(original.store_id)+bytes(16)+struct.pack('<II',1,0x501)+cp).digest()[:16].hex()
        before=replace(original,slots=(original.slots[1],original.slots[1]))
        after=replace(before,archive_count=1,archive_head=head)
        body={'build_sha256':BUILD,'branch':'test','slot':0,'storage_wire_hex':wire.hex(),'payloads_hex':[payload.hex()]}
        row=('test',original.store_id,head,1,'00'*16,0x501,'identity',cp.hex())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'history.sqlite'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE native_archive_operations(branch,store_id,head,ordinal,parent,operation,identity,checkpoint,body_sha)')
                db.execute('CREATE TABLE native_archives(identity,body,sha)')
                db.execute('INSERT INTO native_archive_operations VALUES(?,?,?,?,?,?,?,?,?)',(*row,sha256(canonical(row).encode()).hexdigest()))
                raw=canonical(body);db.execute('INSERT INTO native_archives VALUES(?,?,?)',('identity',raw,sha256(raw.encode()).hexdigest()))
            checker=audit.Auditor.__new__(audit.Auditor)
            checker.history=path;checker.programs=None;checker.build={'rom_sha256':BUILD,'helix_dynamic_capabilities':1022}
            result=checker.receipts({'native_storage':asdict(before)},{'native_storage':asdict(after)})
            self.assertEqual(result['links'][0]['head'],head)
            self.assertEqual(result['committed_research_effects'],{11:0,12:0})
            # A renewed instance can use the same immutable program content;
            # its effect namespace and wire serial remain distinct.
            renewed=replace(selected,serial=2,instance_id='33'*16)
            after=replace(after,next_serial=3,slots=(renewed,after.slots[1]))
            next_payload=wrap_records(compile_segment(segment,'en'),serial=2,instance_id='33'*16,program_revision=3)
            checker.programs=Path(tmp)/'programs.sqlite'
            with sqlite3.connect(checker.programs) as db:
                for table in ('qualification_payloads','qualification_versions'):
                    db.execute('CREATE TABLE '+table+'(store_id,serial,package,payload,checksum)')
                db.execute('INSERT INTO qualification_payloads VALUES(?,?,?,?,?)',
                    (after.store_id,2,renewed.package_sha256,next_payload,sha256(next_payload).hexdigest()))
            result=checker.receipts({'native_storage':asdict(before)},{'native_storage':asdict(after)})
            self.assertEqual({p['checkpoint']['serial'] for p in result['packages'].values()},{1,2})
            changed=list(row);changed[7]=('aa'+cp.hex()[2:])
            with sqlite3.connect(path) as db:
                db.execute('UPDATE native_archive_operations SET checkpoint=?,body_sha=?',
                    (changed[7],sha256(canonical(changed).encode()).hexdigest()))
            with self.assertRaisesRegex(ValueError,'independent archive commitment mismatch'):
                checker.receipts({'native_storage':asdict(before)},{'native_storage':asdict(after)})


if __name__=='__main__':unittest.main()
