"""One fixture SDK service keeps ordinary opportunities after its finite episode.

Native observations here are captured-wire fixtures, not emulator execution.
Existing archive/native suites own retirement and Save guards independently.
"""
import asyncio
from dataclasses import replace
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from companion.archive_operations import operation_commitment, V5_SEGMENT_SEAL
from companion.dynamic_history import NativeHistoryStore, decode_ring
from companion.field_research import CAPABILITY_MASK
from companion.native_trainer_context import NativeContextAdapter, NativeContextScope, trainer_context_from_snapshot
from companion.quest_program_service import QualificationService, decode_snapshot, decode_storage, validate_payload
from companion.quest_segment_backend import segmented_qualification_backend
from companion.quest_segment_service import storage_bytes
from game_agents.quest_episode_producer import OfflineEpisodeModel
from game_agents.quest_program import structure_signature
from tests.test_field_research import research_wire
from tests.test_quest_program_service import BUILD
from tests.test_segment_backend import captured, control, events


class SegmentedWorldContinuationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.backend = segmented_qualification_backend(build_sha256=BUILD, state_dir=self.path/'backend',
            world_id='fixture', capability_mask=CAPABILITY_MASK)
        self.addCleanup(self.backend.close)
        self.adapter = NativeContextAdapter(self.path/'contexts.sqlite3', scope=NativeContextScope(
            world_id='fixture', session_id='world'), clock=lambda: 1790000000)
        self.addCleanup(self.adapter.close)
        self.history = NativeHistoryStore(self.path/'history.sqlite3', build_sha256=BUILD, capability_mask=CAPABILITY_MASK)
        self.addCleanup(self.history.close)
        self.service = QualificationService(self.path/'wire.sqlite3', build_sha256=BUILD, backend=self.backend,
            context_adapter=self.adapter, history_store=self.history, capability_mask=CAPABILITY_MASK)
        self.addCleanup(self.service.close)

    def decode(self, raw):
        return decode_snapshot(raw, BUILD, 'isolated')

    async def resolve(self, snapshot, slot=0):
        return await self.service.resolve_for_transport(snapshot, slot=slot, language=snapshot.language,
            session_id='world', ring=decode_ring(events(snapshot)))

    def research(self, seq, *, serial, final_slot, active=None, **kwargs):
        raw = bytearray(research_wire(seq=seq, active=active, **kwargs))
        if active is not None:
            encoded = bytearray(raw[-256:])
            struct.pack_into('<I', encoded, 16, serial+1)
            struct.pack_into('<I', encoded, 36, 0)
            struct.pack_into('<I', encoded, 36, zlib.crc32(encoded))
            raw[-256:] = encoded
        storage = decode_storage(bytes(raw[-256:]))
        selected = storage.slots[0]
        storage = replace(storage, version=5, slots=(final_slot, selected),
            next_serial=serial + int(active is not None), mutation_revision=seq+10, saved_mutation_revision=seq+10)
        raw[-256:] = storage_bytes(storage)
        struct.pack_into('<II', raw, 80, storage.next_serial, storage.mutation_revision)
        return self.decode(bytes(raw))

    def test_complete_episode_then_field_cargo_and_lab_food_share_one_sdk_service(self):
        async def exercise():
            initial = await self.resolve(self.decode(captured()))
            self.assertEqual(validate_payload(initial)['format_version'], 2)
            payload, head = initial, '00'*16
            for ordinal, flags in ((0,71),(1,79)):
                snapshot = self.decode(captured(payload=payload, ordinal=ordinal, revision=ordinal+1,
                    seq=ordinal+2, flags=flags, condition=int(ordinal==1), checkpoint=14, effects=1<<10,
                    head=head, count=ordinal, mutation=ordinal+3))
                old = payload
                payload = await self.service.successor_for_transport(snapshot, control(snapshot), old,
                    language='en', session_id='world', ring=decode_ring(events(snapshot)))
                self.assertEqual(await self.resolve(snapshot), old)
                head = operation_commitment(snapshot.storage, snapshot.storage.slots[0], V5_SEGMENT_SEAL)
            final = self.decode(captured(payload=payload, ordinal=2, revision=3, seq=4, flags=95,
                condition=1, checkpoint=14, effects=1<<10, head=head, count=2, mutation=7, status=2))
            self.assertTrue(self.service.segment_service.observe(final)[0]['episode_completed'])
            self.assertEqual(self.backend.offline_model._calls, 2)
            self.assertEqual(self.backend.ordinary_director.offline_model._calls, 0)

            # The completed QPG2 remains slot0. Fresh work uses an ordinary free
            # slot; it must not be fed to the episode-only retention service.
            field = self.research(5, serial=2, final_slot=final.storage.slots[0])
            collection = await self.resolve(field, slot=1)
            meta = validate_payload(collection, capabilities=CAPABILITY_MASK)
            self.assertEqual((meta['format_version'],meta['serial']), (1,2))
            program, _ = self.backend.archive.lookup(meta['package_sha256'])
            action = next(n.id for n in program.nodes if n.op=='action')
            self.assertEqual(program.nodes[action].capability, 11)
            retained_segments = self.history.db.execute('SELECT count(*) FROM segment_programs').fetchone()[0]
            self.assertEqual(retained_segments, 6)
            calls = self.backend.ordinary_director.offline_model._calls
            active = self.research(6, serial=2, final_slot=final.storage.slots[0], active=collection,
                cargo=1, pp=10, checkpoint=action+1, effects=1<<action)
            self.assertEqual(await self.resolve(active, slot=1), collection)
            self.assertEqual(self.backend.ordinary_director.offline_model._calls, calls)

            # A later native capture has the culture, free project slot and next
            # serial after ordinary completion/retirement (owned by its suite).
            lab = self.research(7, serial=3, final_slot=final.storage.slots[0], cargo=1, pp=10, field=False)
            processing = await self.resolve(lab, slot=1)
            meta = validate_payload(processing, capabilities=CAPABILITY_MASK)
            product, _ = self.backend.archive.lookup(meta['package_sha256'])
            self.assertEqual((meta['format_version'],meta['serial']), (1,3))
            self.assertEqual({n.capability for n in product.nodes if n.op=='action'}, {12})
            process_action = next(n.id for n in product.nodes if n.op=='action')
            made = self.research(8, serial=3, final_slot=final.storage.slots[0], active=processing,
                processed=1, pp=10, field=False, bag_ready=False, checkpoint=process_action+1,
                effects=1<<process_action)
            calls = self.backend.ordinary_director.offline_model._calls
            self.assertEqual(await self.resolve(made, slot=1), processing)
            self.assertEqual(self.backend.ordinary_director.offline_model._calls, calls)
            renewed = self.research(9, serial=4, final_slot=final.storage.slots[0], processed=1, pp=10)
            repeated = await self.resolve(renewed, slot=1)
            repetition, _ = self.backend.archive.lookup(validate_payload(repeated)['package_sha256'])
            self.assertEqual(structure_signature(program), structure_signature(repetition))
            self.assertEqual(self.backend.offline_model._calls, 2)
            self.assertEqual(self.history.db.execute('SELECT count(*) FROM segment_programs').fetchone()[0], retained_segments)
            # Accepted older QPG2 bytes still rehydrate after the ordinary work.
            earlier = self.decode(captured(payload=initial, seq=10, mutation=2))
            calls = self.backend.ordinary_director.offline_model._calls
            self.assertEqual(await self.resolve(earlier), initial)
            self.assertEqual(self.backend.ordinary_director.offline_model._calls, calls)
        asyncio.run(exercise())

    def test_ordinary_successor_uses_director_while_segment_pin_is_unchanged(self):
        async def exercise():
            old = await self.resolve(self.decode(captured(flags=71)))
            self.assertEqual(validate_payload(old)['format_version'], 1)
            snapshot = self.decode(captured(payload=old, seq=2, flags=71, mutation=2))
            new = await self.service.successor_for_transport(snapshot, control(snapshot, 2), old,
                language='en', session_id='world', ring=decode_ring(events(snapshot)))
            meta = validate_payload(new)
            self.assertEqual((meta['format_version'],meta['revision']), (1,2))
            program, _ = self.backend.archive.lookup(meta['package_sha256'])
            self.assertIn(6, {n.capability for n in program.nodes if n.op=='action'})
            self.assertEqual(await self.resolve(snapshot), old)
            self.assertEqual(self.backend.offline_model._calls, 0)
        asyncio.run(exercise())

    def test_external_segmented_mode_shares_owner_and_does_not_call_provider_without_capability(self):
        model = OfflineEpisodeModel()
        gate_calls = []
        external = segmented_qualification_backend(build_sha256=BUILD, state_dir=self.path/'external',
            world_id='fixture', capability_mask=CAPABILITY_MASK, chat_model=model, model_id='test/external',
            external_gate=lambda *args: gate_calls.append(args), max_external_attempts=1)
        self.addCleanup(external.close)
        snapshot = self.decode(captured(flags=95, condition=1))
        with self.assertRaisesRegex(ValueError, 'no_feasible_candidate'):
            external(snapshot, slot=0, language='en', trainer_context=trainer_context_from_snapshot(
                snapshot, scope=self.adapter.scope, observed_at=1790000000))
        self.assertIs(external.producer.chat_model, external.ordinary_director.producer.chat_model)
        self.assertIs(external.producer.external_gate, external.ordinary_director.producer.external_gate)
        self.assertEqual(gate_calls, [])
        self.assertEqual(model._calls, 0)

    def test_overlapping_fixture_offers_keep_each_candidates_exact_locales(self):
        empty = self.decode(captured()).storage.slots[0]
        first = self.research(1, serial=1, final_slot=empty)
        second = self.research(2, serial=2, final_slot=empty, cargo=1, field=False)
        candidates = [self.backend(snapshot, slot=1, language='en', trainer_context=trainer_context_from_snapshot(
            snapshot, scope=self.adapter.scope, observed_at=1790000000)) for snapshot in (first,second)]
        for snapshot,candidate in zip((first,second),candidates):
            variants = self.backend.localizations(snapshot,candidate)
            self.assertEqual({c.records.language for c in variants}, {'en','pt-BR'})
            self.assertEqual({c.records.program_sha256 for c in variants}, {candidate.records.program_sha256})
            self.assertEqual(next(c.records for c in variants if c.records.language=='en'), candidate.records)
