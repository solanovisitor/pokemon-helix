"""Retained native ancestry recovers bytes, never planning or acceptance."""
from dataclasses import replace
import json
from pathlib import Path
import struct
import tempfile
import unittest

from companion.archive_operations import SUSPEND, RESTORE, checkpoint_bytes
from companion.dynamic_history import NativeHistoryStore, decode_ring
from companion.inactive_projects import prepare_control
from companion.quest_program_service import (QualificationService, decode_snapshot,
    decode_storage, wrap_records)
from test_archive_chain import seal
from test_inactive_projects import initial, saved, applied, control
from test_native_trainer_context import ring
from test_quest_program_service import BUILD, records, snapshot


class InactiveArchiveRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.history_path = self.root / 'history.sqlite'
        history = NativeHistoryStore(self.history_path, build_sha256=BUILD)
        original, english = initial()
        self.payloads = (english, wrap_records(records('pt-BR'), serial=1, instance_id=b'i'*16))
        checkpoint = decode_storage(original).slots[0]
        for sequence, command in ((1, SUSPEND), (2, RESTORE)):
            state = decode_storage(original)
            prepare_control(history, control(original, sequence=sequence, command=command), original,
                ring=decode_ring(ring(kinds=(5,), mutation=state.mutation_revision,
                    generation=state.saved_generation)), branch='isolated', session='original',
                payload_lookup=lambda *args: self.payloads)
            original = saved(applied(original, checkpoint, command))
        self.restored = original
        history.close()
        # Restart with only the archive retained and an empty qualification DB.
        self.history = NativeHistoryStore(self.history_path, build_sha256=BUILD)
        self.service = QualificationService(self.root/'empty-programs.sqlite', build_sha256=BUILD,
            history_store=self.history, backend=lambda *args, **kwargs: self.fail('restored content regenerated'))
        self.observations = 0

    def tearDown(self):
        self.service.close()
        self.history.close()
        self.temp.cleanup()

    def observed(self, raw, language):
        state = decode_storage(raw)
        wire = bytearray(snapshot(locale=int(language == 'pt-BR')))
        struct.pack_into('<I', wire, 16, state.saved_generation)
        struct.pack_into('<II', wire, 80, state.next_serial, state.mutation_revision)
        wire[-256:] = raw
        return decode_snapshot(bytes(wire), BUILD, 'isolated')

    def request(self, raw, command=None):
        state = decode_storage(raw)
        self.observations += 1
        events = ring(epoch=2, last=self.observations, kinds=(5,)*self.observations, mutation=state.mutation_revision,
            generation=state.saved_generation)
        fields = ['HHR2', 'OBS' if command is None else 'CONTROL', 'restarted', 'isolated',
                  events.hex(), raw.hex()]
        if command is not None:
            fields.append(control(raw, sequence=self.observations, command=command).hex())
        return self.service.handle_history(fields)

    def assert_cache_empty(self):
        for table in ('qualification_payloads', 'qualification_versions'):
            self.assertEqual(self.service.db.execute('SELECT count(*) FROM '+table).fetchone()[0], 0)

    def last_archive_payloads(self):
        body, = self.history.db.execute('SELECT body FROM native_archives ORDER BY rowid DESC LIMIT 1').fetchone()
        return tuple(bytes.fromhex(value) for value in json.loads(body)['payloads_hex'])

    def test_restart_opens_both_exact_locales_then_parks_without_cache_writes(self):
        for language, payload in zip(('en', 'pt-BR'), self.payloads):
            self.assertEqual(self.service.resolve(self.observed(self.restored, language), slot=0,
                language=language), payload)
        before = self.restored
        response = self.request(self.restored, SUSPEND)
        self.assertTrue(response.startswith('HHR2|CONTROL|'))
        candidate = bytes.fromhex(response.strip().split('|')[2])
        self.assertEqual(candidate[144:240], checkpoint_bytes(decode_storage(before).slots[0]))
        self.assertEqual(self.last_archive_payloads(), self.payloads)
        self.assertEqual(self.restored, before)
        self.assert_cache_empty()

    def test_completed_restored_pin_can_retire_with_original_locales(self):
        state = decode_storage(self.restored)
        checkpoint = replace(state.slots[0], status=2, outcome=1,
                             receipt_revision=state.mutation_revision+1)
        completed = bytearray(self.restored)
        struct.pack_into('<I', completed, 12, checkpoint.receipt_revision)
        completed[64:160] = checkpoint_bytes(checkpoint)
        completed = saved(seal(completed))
        response = self.request(completed)
        self.assertTrue(response.startswith('HHR2|RETIRE|'), response)
        candidate = bytes.fromhex(response.strip().split('|')[2])
        self.assertEqual(candidate[144:240], checkpoint_bytes(checkpoint))
        self.assertEqual(self.last_archive_payloads(), self.payloads)
        self.assert_cache_empty()

    def test_successor_or_different_instance_cannot_reuse_restored_payload(self):
        for change in ({'package_sha256': 'c'*64, 'revision': 2}, {'instance_id': 'd'*32}):
            with self.subTest(change=change):
                altered = bytearray(self.restored)
                altered[64:160] = checkpoint_bytes(replace(decode_storage(self.restored).slots[0], **change))
                altered = seal(altered)
                with self.assertRaisesRegex(ValueError, 'inactive_payload_current_binding'):
                    self.request(altered, SUSPEND)
        self.assert_cache_empty()

    def test_missing_restore_link_does_not_use_an_unaccepted_archive_proposal(self):
        original, _ = initial()
        with self.assertRaisesRegex(ValueError, 'inactive_package_missing'):
            self.request(original, SUSPEND)
        self.assert_cache_empty()

    def test_corrupt_archive_fails_without_generation_or_cache_overwrite(self):
        self.history.db.execute("UPDATE native_archives SET sha=? WHERE rowid=(SELECT max(rowid) FROM native_archives)",
                                ('0'*64,))
        self.history.db.commit()
        with self.assertRaisesRegex(ValueError, 'native_archive_corrupt'):
            self.request(self.restored, SUSPEND)
        self.assert_cache_empty()


if __name__ == '__main__':
    unittest.main()
