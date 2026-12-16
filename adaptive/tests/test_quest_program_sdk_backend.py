"""Decoded native state through actual offline SDK and paired native records."""
import asyncio
from dataclasses import replace
from pathlib import Path
import socket
import struct
import tempfile
import unittest
from unittest.mock import patch

from companion.native_trainer_context import NativeContextAdapter, NativeContextScope, trainer_context_from_snapshot
from companion.quest_program_sdk_backend import sdk_fixture_qualification_backend
from companion.quest_program_service import QualificationService, decode_snapshot, validate_payload, wrap_records
from tests.test_quest_program_service import BUILD, snapshot


def captured(*, station=0xB3, seq=1, lab=False, condition=0):
    raw = bytearray(snapshot(seq=seq))
    struct.pack_into("<II", raw, 7*4, 2 if lab else 75, 5 if lab else 2)
    struct.pack_into("<5I", raw, 15*4, (7|64|(8 if condition else 0)) if lab else 0,
                     condition, (0 if condition else 1) if lab else 0, 0, station)
    return decode_snapshot(bytes(raw), BUILD, "isolated")


class SDKBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.scope = NativeContextScope(world_id="fixture", session_id="sdk-session")

    def backend(self):
        return sdk_fixture_qualification_backend(build_sha256=BUILD, state_dir=self.root, world_id="fixture")

    def context(self, value):
        return trainer_context_from_snapshot(value, scope=self.scope, observed_at=1790000000)

    def test_actual_native_context_sdk_records_and_exact_replay_without_network(self):
        value = captured()
        ctx = self.context(value)
        with patch.object(socket.socket, "connect", side_effect=AssertionError("network forbidden")):
            backend = self.backend()
            result = backend(value, slot=0, language="en", trainer_context=ctx)
        self.assertEqual(backend.offline_model._calls, 2)
        self.assertTrue(backend.requires_worker_thread)
        localized = backend.localizations(value, result)
        self.assertEqual({p.records.language for p in localized}, {"en", "pt-BR"})
        self.assertEqual(len({p.records.program_sha256 for p in localized}), 1)
        meta = validate_payload(wrap_records(result.records, serial=1, instance_id=b"i"*16))
        self.assertEqual(meta["node_count"], 4)
        restored = self.backend()
        again = restored(value, slot=0, language="en", trainer_context=ctx)
        self.assertEqual(result, again)
        self.assertEqual(restored.offline_model._calls, 0)

    def test_hp_pp_and_native_lab_contexts_change_actual_graphs_and_costs(self):
        backend = self.backend()
        values = [captured(), captured(station=0xB4, seq=2), captured(lab=True, seq=3),
                  captured(lab=True, seq=4, condition=1), captured(lab=True, seq=5, condition=2)]
        packages = []
        node_counts = []
        for value in values:
            result = backend(value, slot=0, language="en", trainer_context=self.context(value))
            packages.append(result.records.program_sha256)
            node_counts.append(len(result.records.node_bytes)//16)
        self.assertEqual(len(set(packages)), 5)
        self.assertEqual(node_counts, [4, 4, 10, 5, 5])
        no_need = replace(values[0], party=(replace(values[0].party[0], hp=values[0].party[0].max_hp),))
        with self.assertRaisesRegex(ValueError, "no_feasible_candidate"):
            backend(no_need, slot=0, language="en", trainer_context=self.context(no_need))

    def test_backend_runs_off_event_loop_and_torn_context_fails_before_sdk(self):
        backend = self.backend()
        value = captured()
        async def run():
            return await asyncio.to_thread(backend, value, slot=0, language="en", trainer_context=self.context(value))
        self.assertEqual(asyncio.run(run()).records.language, "en")
        with self.assertRaisesRegex(ValueError, "sdk_snapshot_context_mismatch"):
            backend(captured(seq=2), slot=0, language="en", trainer_context=self.context(value))
        self.assertEqual(backend.offline_model._calls, 2)

    def test_actual_tcp_sdk_service_roundtrip_and_pinned_resume(self):
        backend = self.backend()
        adapter = NativeContextAdapter(self.root / "context.sqlite3", scope=self.scope, clock=lambda: 1790000000)
        self.addCleanup(adapter.close)
        service = QualificationService(self.root / "wire.sqlite3", build_sha256=BUILD,
                                       backend=backend, context_adapter=adapter)
        self.addCleanup(service.close)
        # Preserve actual binary snapshot input through the network decoder.
        raw = bytearray(snapshot())
        struct.pack_into("<II", raw, 7*4, 75, 2)
        struct.pack_into("<I", raw, 19*4, 0xB3)
        async def run():
            server = await asyncio.start_server(service.handle, "127.0.0.1", 0)
            try:
                replies = []
                for _ in range(2):
                    reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
                    writer.write(("HDY1|REQ|1|en|isolated|0|" + raw.hex() + "\n").encode())
                    await writer.drain()
                    replies.append((await asyncio.wait_for(reader.readline(), 10)).decode().strip())
                    writer.close()
                    await writer.wait_closed()
                return replies
            finally:
                server.close()
                await server.wait_closed()
        first, replay = asyncio.run(run())
        self.assertTrue(first.startswith("HDY1|PROGRAM|1|"), first)
        self.assertEqual(first, replay)
        self.assertEqual(backend.offline_model._calls, 2)
        self.assertEqual(validate_payload(bytes.fromhex(first.split("|")[4]))["node_count"], 4)

    def test_legacy_active_resume_after_sequence_reset_never_reenters_context_or_model(self):
        backend = self.backend()
        adapter = NativeContextAdapter(self.root / "contexts.sqlite3", scope=self.scope, clock=lambda: 1790000000)
        self.addCleanup(adapter.close)
        service = QualificationService(self.root / "resume.sqlite3", build_sha256=BUILD, backend=backend, context_adapter=adapter)
        self.addCleanup(service.close)
        first = captured(seq=100)
        payload = asyncio.run(service.resolve_for_transport(first, slot=0, language="en"))
        resumed = bytearray(snapshot(seq=1, active=payload))
        struct.pack_into("<II", resumed, 7*4, 75, 2)
        struct.pack_into("<I", resumed, 19*4, 0xB3)
        decoded = decode_snapshot(bytes(resumed), BUILD, "isolated")
        self.assertEqual(service.resolve(decoded, slot=0, language="en"), payload)
        self.assertEqual(backend.offline_model._calls, 2)


if __name__ == "__main__":
    unittest.main()
