"""Exact native-head lifecycle preparation; no generated content or emulator claim."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
import tempfile
import unittest

from companion.archive_chain import project_archives
from companion.archive_operations import (RETIRE, SUSPEND, RESTORE, checkpoint_bytes,
    decode_checkpoint, operation_commitment, suspended_candidate)
from companion.dynamic_history import NativeHistoryStore, decode_ring
from companion.inactive_projects import prepare_control, request_crc, archived_active_payload
from companion.quest_program_service import SavedSlot, decode_storage, wrap_records
from test_archive_chain import seal, v3
from test_native_trainer_context import ring
from test_quest_program_service import BUILD, records, storage


def initial(*, serial=1, instance=b'i'*16):
    payload = wrap_records(records(), serial=serial, instance_id=instance)
    from companion.quest_program_service import validate_payload
    package = validate_payload(payload)['package_sha256']
    checkpoint = SavedSlot(1, instance.hex(), package, serial, 1, 1, 1, 3, 0)
    raw = bytearray(storage())
    struct.pack_into('<H', raw, 4, 4)
    struct.pack_into('<II', raw, 12, 3, serial+1)
    struct.pack_into('<I', raw, 40, 3)
    raw[64:160] = checkpoint_bytes(checkpoint)
    return seal(raw), payload


def saved(raw):
    value = decode_storage(raw)
    raw = bytearray(raw)
    struct.pack_into('<I', raw, 8, value.saved_generation+1)
    struct.pack_into('<I', raw, 40, value.mutation_revision)
    return seal(raw)


def applied(raw, checkpoint, operation, *, slot=0):
    """Fixture copy of published native endpoints; C verifies the real transition."""
    value = decode_storage(raw)
    raw = bytearray(raw)
    raw[44:60] = bytes.fromhex(operation_commitment(value, checkpoint, operation))
    struct.pack_into('<I', raw, 60, value.archive_count+1)
    struct.pack_into('<I', raw, 12, value.mutation_revision+1)
    raw[64+96*slot:160+96*slot] = checkpoint_bytes(checkpoint) if operation==RESTORE else bytes(96)
    return seal(raw)


def control(raw, *, sequence, command, slot=0, target=0, continuation=False, head=None, ordinal=None):
    value = decode_storage(raw)
    body = bytearray(256)
    selected = value.slots[slot]
    struct.pack_into('<12I', body, 0, 0x31524848, 2, 256, 3, sequence, command,
        value.mutation_revision, value.saved_generation, slot,
        selected.serial if command==SUSPEND else target,
        selected.receipt_revision if command==SUSPEND else 0, int(continuation))
    body[48:64] = bytes.fromhex(value.store_id)
    body[128:144] = bytes.fromhex(value.archive_head if head is None else head)
    struct.pack_into('<II', body, 240, command,
        value.archive_count+(command==SUSPEND) if ordinal is None else ordinal)
    struct.pack_into('<I', body, 116, 8)
    if command==SUSPEND:
        body[64:80] = bytes.fromhex(selected.instance_id)
        body[80:112] = bytes.fromhex(selected.package_sha256)
        body[144:240] = checkpoint_bytes(selected)
    return bytes(body)


class InactiveProjectsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.history = NativeHistoryStore(self.root/'history.sqlite', build_sha256=BUILD)
        self.raw, self.payload = initial()
        self.checkpoint = decode_storage(self.raw).slots[0]
        self.lookup = lambda *args: (self.payload,)

    def tearDown(self):
        self.history.close(); self.temp.cleanup()

    def call(self, request, raw=None, *, session='test', lookup=None, epoch=1):
        raw = self.raw if raw is None else raw
        value = decode_storage(raw)
        observed = decode_ring(ring(kinds=(5,), epoch=epoch, mutation=value.mutation_revision,
            generation=value.saved_generation))
        self.history.rings[('isolated', session, value.store_id)] = observed
        return prepare_control(self.history, request, raw, ring=observed, branch='isolated', session=session,
                               payload_lookup=self.lookup if lookup is None else lookup)

    def projection(self, raw):
        return project_archives(self.history.db, storage=decode_storage(raw), branch='isolated', build_sha256=BUILD)

    def park(self):
        request = control(self.raw, sequence=1, command=SUSPEND)
        response = self.call(request)
        self.assertEqual(response[144:240], checkpoint_bytes(self.checkpoint))
        self.assertEqual(struct.unpack_from('<I', response, 112)[0], request_crc(response))
        return applied(self.raw, self.checkpoint, SUSPEND)

    def test_prepared_suspend_never_changes_current_history_without_native_acceptance(self):
        before = self.raw
        parked = self.park()
        self.assertEqual(self.raw, before)
        self.assertEqual(self.projection(before).inactive_instances, ())
        self.assertEqual(self.projection(parked).inactive_instances, ('instance:'+(b'i'*16).hex()+':serial:1',))
        self.assertEqual(self.projection(parked).completed_instances, ())

    def test_restore_requires_save_and_keeps_identity_pin_receipts_and_serial(self):
        parked = self.park()
        with self.assertRaisesRegex(ValueError, 'inactive_control_binding'):
            self.call(control(parked, sequence=2, command=RESTORE), parked)
        parked = saved(parked)
        response = self.call(control(parked, sequence=2, command=RESTORE), parked)
        self.assertEqual(response[144:240], checkpoint_bytes(self.checkpoint))
        self.assertEqual(struct.unpack_from('<I', response, 240)[0], SUSPEND)
        # Proposal archived before the last proof, but current native head is still paused.
        self.assertEqual(len(self.projection(parked).inactive_instances), 1)
        restored = applied(parked, self.checkpoint, RESTORE)
        self.assertEqual(self.projection(restored).inactive_instances, ())
        self.assertEqual(decode_storage(restored).slots[0], self.checkpoint)
        self.assertEqual(decode_storage(restored).next_serial, decode_storage(parked).next_serial)
        self.assertIsNone(suspended_candidate(self.history.db, storage=decode_storage(restored), branch='isolated', build_sha256=BUILD))
        self.assertEqual(archived_active_payload(self.history, storage=decode_storage(restored), branch='isolated', slot=0, language='en'), self.payload)

    def test_cancelled_review_reentry_and_exact_retry_reuse_immutable_proposal(self):
        parked = saved(self.park())
        first = control(parked, sequence=2, command=RESTORE)
        response = self.call(first, parked)
        self.assertEqual(self.call(first, parked), response)
        count = self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0]
        again = self.call(control(parked, sequence=3, command=RESTORE), parked)
        self.assertEqual(again[128:], response[128:])
        self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0], count)
        self.assertEqual(len(self.projection(parked).inactive_instances), 1)

    def test_load_epoch_reuses_sequence_without_reusing_control_authority(self):
        parked = saved(self.park())
        # Native load restarts sequence 1, while the Lua session survives.
        request = control(parked, sequence=1, command=RESTORE)
        response = self.call(request, parked, epoch=2)
        self.assertEqual(response[144:240], checkpoint_bytes(self.checkpoint))
        self.assertEqual(self.call(request, parked, epoch=2), response)
        old_result = bytearray(self.history.db.execute(
            'SELECT response FROM native_inactive_steps ORDER BY rowid LIMIT 1').fetchone()[0])
        struct.pack_into('<I', old_result, 12, 2)
        struct.pack_into('<3I', old_result, 116, 0, 4, decode_storage(self.raw).saved_generation)
        with self.assertRaises(ValueError):
            self.history.record_response(bytes(old_result), branch='isolated', session='test')

    def test_cancel_save_and_retry_retains_exact_transition_package(self):
        self.call(control(self.raw, sequence=1, command=SUSPEND))
        resaved = saved(self.raw)
        self.call(control(resaved, sequence=2, command=SUSPEND), resaved)
        self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0], 1)
        parked = saved(applied(resaved, self.checkpoint, SUSPEND))
        self.call(control(parked, sequence=3, command=RESTORE), parked)
        resaved_park = saved(parked)
        response = self.call(control(resaved_park, sequence=4, command=RESTORE), resaved_park)
        self.assertEqual(response[144:240], checkpoint_bytes(self.checkpoint))
        self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0], 2)

    def test_new_suspension_above_unknown_legacy_prefix_remains_restorable(self):
        base = bytearray(self.raw)
        base[44:60] = b'\x77' * 16
        struct.pack_into('<I', base, 60, 1)
        self.raw = seal(base)
        parked = saved(self.park())
        projection = self.projection(parked)
        self.assertEqual(len(projection.inactive_instances), 1)
        self.assertIn('progress.older_archived_projects_omitted', projection.unavailable)
        response = self.call(control(parked, sequence=2, command=RESTORE), parked)
        self.assertEqual(response[144:240], checkpoint_bytes(self.checkpoint))
        # No older unknown history becomes an alternative candidate.
        self.assertIsNone(suspended_candidate(self.history.db, storage=decode_storage(parked),
            branch='isolated', build_sha256=BUILD, after_serial=1))

    def test_response_journal_is_exact_and_native_head_still_owns_visibility(self):
        request = control(self.raw, sequence=1, command=SUSPEND)
        response = self.call(request)
        result = bytearray(response)
        struct.pack_into('<I', result, 12, 2)
        struct.pack_into('<3I', result, 116, 0, 4, decode_storage(self.raw).saved_generation)
        self.assertEqual(self.history.record_response(bytes(result), branch='isolated', session='test')['result'], 0)
        self.assertEqual(self.projection(self.raw).inactive_instances, ())
        result[70] ^= 1
        with self.assertRaises(ValueError): self.history.record_response(bytes(result), branch='isolated', session='test')

    def test_changed_build_branch_missing_payload_or_pending_checkpoint_refuses(self):
        request = control(self.raw, sequence=1, command=SUSPEND)
        for bad in ((), (b'broken',)):
            with self.subTest(payloads=bad), self.assertRaises(ValueError):
                self.call(request, lookup=lambda *args: bad)
        bad = bytearray(request); bad[144+59] = 0
        with self.assertRaises(ValueError): self.call(bytes(bad))
        parked = self.park()
        for branch, build in (('copied', BUILD), ('isolated', 'f'*64)):
            with self.subTest(branch=branch, build=build), self.assertRaises(ValueError):
                project_archives(self.history.db, storage=decode_storage(parked), branch=branch, build_sha256=build)

    def test_partial_or_forged_control_never_receives_archive_ack(self):
        request = control(self.raw, sequence=1, command=SUSPEND)
        for offset in (0,4,8,12,24,28,32,36,40,48,64,80,112,116,128,144,240,244,248):
            bad = bytearray(request); bad[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError): self.call(bytes(bad))

    def test_v4_count_tracks_lifecycle_operations_beyond_allocated_serials(self):
        current = self.raw
        for number in range(1, 9):
            self.call(control(current, sequence=number*2, command=SUSPEND), current)
            current = saved(applied(current, self.checkpoint, SUSPEND))
            self.call(control(current, sequence=number*2+1, command=RESTORE), current)
            current = saved(applied(current, self.checkpoint, RESTORE))
        value = decode_storage(current)
        self.assertEqual(value.next_serial, 2)
        self.assertEqual(value.archive_count, 16)
        self.assertEqual(value.slots[0], self.checkpoint)
        self.assertFalse(self.projection(current).unavailable)

    def test_two_inactive_projects_require_all_links_and_descending_selection(self):
        second_raw, second_payload = initial(serial=2, instance=b'j'*16)
        second = decode_storage(second_raw).slots[0]
        both = bytearray(self.raw)
        struct.pack_into('<I', both, 16, 3)
        both[160:256] = checkpoint_bytes(second)
        both = seal(both)
        lookup = lambda branch, store, serial, package: (self.payload if serial==1 else second_payload,)
        self.call(control(both, sequence=1, command=SUSPEND), both, lookup=lookup)
        one = saved(applied(both, self.checkpoint, SUSPEND))
        self.call(control(one, sequence=2, command=SUSPEND, slot=1), one, lookup=lookup)
        empty = saved(applied(one, second, SUSPEND, slot=1))
        self.assertEqual(len(self.projection(empty).inactive_instances), 2)
        latest = self.call(control(empty, sequence=3, command=RESTORE), empty)
        self.assertEqual(struct.unpack_from('<I', latest, 36)[0], 2)
        first = self.call(control(empty, sequence=4, command=RESTORE, target=2), empty)
        self.assertEqual(struct.unpack_from('<I', first, 36)[0], 1)
        self.assertEqual(first[144:240], checkpoint_bytes(second))
        previous_head = first[128:144].hex()
        with self.assertRaises(ValueError):
            self.call(control(empty, sequence=4, command=RESTORE, target=1,
                continuation=True, head=previous_head, ordinal=2), empty)
        last = self.call(control(empty, sequence=4, command=RESTORE, target=1,
            continuation=True, head=previous_head, ordinal=1), empty)
        self.assertEqual(last[144:240], checkpoint_bytes(self.checkpoint))
        restored = applied(empty, self.checkpoint, RESTORE)
        self.assertEqual(len(self.projection(restored).inactive_instances), 1)
        # The latest RESTORE blocks selection of any older suspension of serial1.
        self.assertIsNone(suspended_candidate(self.history.db, storage=decode_storage(restored),
            branch='isolated', build_sha256=BUILD, after_serial=2))

    def test_link_and_payload_corruption_never_reconstitute_history_or_content(self):
        parked = saved(self.park())
        self.history.db.execute('UPDATE native_archive_operations SET operation=3')
        self.history.db.commit()
        with self.assertRaises(ValueError): self.call(control(parked, sequence=2, command=RESTORE), parked)
        self.assertEqual(self.raw[64:160], checkpoint_bytes(self.checkpoint))

    def test_cross_language_operation_vectors_and_canonical_checkpoint(self):
        value = decode_storage(self.raw)
        self.assertEqual(decode_checkpoint(checkpoint_bytes(self.checkpoint)), self.checkpoint)
        for operation in (SUSPEND, RESTORE):
            expected = sha256(b'HCO4'+bytes.fromhex(value.store_id)+bytes(16)+struct.pack('<II',1,operation)+checkpoint_bytes(self.checkpoint)).digest()[:16].hex()
            self.assertEqual(operation_commitment(value,self.checkpoint,operation),expected)
        self.assertNotEqual(operation_commitment(value,self.checkpoint,SUSPEND),operation_commitment(value,self.checkpoint,RESTORE))


if __name__ == '__main__': unittest.main()
