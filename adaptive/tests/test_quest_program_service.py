"""HDY1/QPG1 structural qualification tests; no emulator or paid inference."""
import asyncio
import ctypes
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

from companion.quest_program_service import (
    Eligibility, QualificationCandidate, QualificationService, catalog_backend,
    decode_snapshot, decode_storage, fixture_qualification_backend, validate_payload, wrap_records,
)
from game_agents.quest_program import CompiledRecords


BUILD = "a" * 64
PACKAGE = "b" * 64


def records(language="en", capability=1):
    # Two-node synthetic instrumented action/end, with pre-encoded native text.
    text = b"\xbb\xff\xbc\xff"
    nodes = struct.pack("<BBBBHHHHHBB", 3, capability, 1, 255, 0, 2, 0, 0, 0, 0, 0)
    nodes += struct.pack("<BBBBHHHHHBB", 5, 0, 255, 255, 2, 2, 0, 0, 0, 0, 0)
    return CompiledRecords(nodes, b"", text, PACKAGE, language)


def storage(*, active=None):
    raw = bytearray(256)
    struct.pack_into("<IHHIII", raw, 0, 0x32534348, 2, 256, 10, 1, 1)
    raw[20:36] = b"s" * 16
    if active:
        meta = validate_payload(active)
        struct.pack_into("<II", raw, 12, 2, 2)
        struct.pack_into("<16s32sIIHBBIIIIII", raw, 64, bytes.fromhex(meta["instance_id"]),
            bytes.fromhex(meta["package_sha256"]), meta["serial"], meta["revision"], 0, 1, 255,
            0, 0, 0, 0, 2, 0)
    struct.pack_into("<I", raw, 36, zlib.crc32(raw))
    return bytes(raw)


def snapshot(*, seq=1, locale=0, active=None, founder=1, medium=1):
    raw = bytearray(2912)
    store = storage(active=active)
    header = [0] * 32
    header[:7] = [0x31584754, 1, 2912, seq, 10, 123, locale]
    header[7:15] = [2, 1, 4, 5, 200, 1, 5, founder]
    header[20], header[21] = struct.unpack_from("<II", store, 16)[0], struct.unpack_from("<I", store, 12)[0]
    header[22] = 1 if founder in {1, 3} else 0
    struct.pack_into("<32I", raw, 0, *header)
    party = [1234, 123, 1, 27, 3, 10, 12, 0, 0, 1, 1 | (12 << 16), 0, 0, 0, 0, 0, 0, 0, 0, 35]
    struct.pack_into("<20I", raw, 128, *party)
    for pocket in range(5):
        struct.pack_into("<4H", raw, 608 + pocket * 8, pocket, 0, 77 if pocket == 0 and medium else 0,
                         medium if pocket == 0 else 0)
    raw[-256:] = store
    return bytes(raw)


class SnapshotAndWireTests(unittest.TestCase):
    def test_full_inventory_party_and_storage_are_typed_without_invented_fields(self):
        value = decode_snapshot(snapshot(), BUILD, "isolated")
        self.assertEqual(value.quantity(77), 1)
        self.assertEqual(value.quantity(88), 0)
        self.assertEqual(value.party[0].moves[0], (1, 12, 35))
        self.assertIsNone(value.party[0].individual_id)
        self.assertEqual(value.founder_slot, 0)
        self.assertEqual(len(value.inventory), 5)
        self.assertEqual(value.storage.next_serial, 1)
        self.assertEqual(value.language, "en")

    def test_torn_capture_unknown_geometry_and_bad_party_are_rejected(self):
        original = snapshot()
        for offset, value in [(8, 1), (48, 7), (80, 22), (128 + 5 * 4, 500), (608, 6)]:
            bad = bytearray(original)
            struct.pack_into("<I", bad, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                decode_snapshot(bytes(bad), BUILD, "isolated")
        with self.assertRaises(ValueError):
            decode_snapshot(original[:-1], BUILD, "isolated")

    def test_storage_crc_nonzero_padding_and_snapshot_empty_slots_fail_closed(self):
        for offset in (36, 44, 64):
            bad = bytearray(storage())
            bad[offset] ^= 1
            with self.assertRaises(ValueError):
                decode_storage(bytes(bad))
        bad = bytearray(snapshot())
        bad[608 + 5 * 8] = 1
        with self.assertRaises(ValueError):
            decode_snapshot(bytes(bad), BUILD, "isolated")

    def test_qpg1_size_crc_padding_and_structural_fields(self):
        raw = wrap_records(records(), serial=1, instance_id=b"i" * 16)
        self.assertEqual(len(raw), 2384)
        self.assertEqual(validate_payload(raw)["package_sha256"], PACKAGE)
        for offset in (72, 79, 80 + 2 * 16, 2383):
            bad = bytearray(raw)
            bad[offset] ^= 1
            with self.assertRaises(ValueError):
                validate_payload(bytes(bad))
        with self.assertRaises(ValueError):
            validate_payload(wrap_records(records(capability=10), serial=1, instance_id=b"i" * 16), capabilities=0x01FE)

    def test_header_and_records_pass_actual_native_c_validator(self):
        cc = shutil.which("cc")
        if not cc:
            self.skipTest("host C compiler unavailable")
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary:
            library = Path(temporary) / "quest.dylib"
            subprocess.run([cc, "-shared", "-fPIC", "-std=c11", str(root / "gameplay/native/helix_quest_program.c"),
                            "-o", str(library)], check=True, capture_output=True)
            native = ctypes.CDLL(str(library))
            native.HqpValidate.argtypes = [ctypes.c_void_p, ctypes.c_uint16]
            native.HqpValidate.restype = ctypes.c_int
            raw = wrap_records(records(), serial=1, instance_id=b"i" * 16)
            self.assertEqual(native.HqpValidate(ctypes.create_string_buffer(raw), 0x01FE), 1)

    def test_invalid_rules_cannot_hide_negative_cost_or_unknown_inventory(self):
        for kwargs in ({"items": ((77, -1),)}, {"flags_all": True}, {"condition": 3}, {"items": ((77, 1), (77, 2))}):
            with self.assertRaises(ValueError):
                Eligibility(**kwargs)
        self.assertFalse(Eligibility(items=((77, 2),)).available(decode_snapshot(snapshot(), BUILD, "isolated")))

    def test_native_semantic_factory_changes_hp_pp_and_experiment_graphs(self):
        backend = fixture_qualification_backend(build_sha256=BUILD)
        observed = decode_snapshot(snapshot(), BUILD, "isolated")
        hp = replace(observed, map_group=75, map_number=2, station_state=0xB3)
        pp = replace(hp, station_state=0xB4)
        lab = replace(observed, map_group=2, map_number=5, expedition_flags=7 | 64,
                      sample_available=1, condition=0)
        candidates = [backend(s, slot=0, language="en") for s in (hp, pp, lab)]
        self.assertEqual(len({c.records.program_sha256 for c in candidates}), 3)
        self.assertTrue(candidates[0].eligibility.needs_hp)
        self.assertTrue(candidates[1].eligibility.needs_pp)
        self.assertEqual(candidates[2].eligibility.sample_available, 1)
        for candidate in candidates:
            self.assertEqual(validate_payload(wrap_records(candidate.records, serial=1, instance_id=b"i" * 16),
                                             capabilities=0x01FE)["package_sha256"], candidate.records.program_sha256)

    def test_native_semantic_factory_keeps_controlled_result_and_consumed_sample(self):
        backend = fixture_qualification_backend(build_sha256=BUILD)
        observed = replace(decode_snapshot(snapshot(), BUILD, "isolated"), map_group=2, map_number=5,
                           expedition_flags=7 | 64 | 8, condition=1, sample_available=0)
        stable = backend(observed, slot=0, language="en")
        sensor = backend(replace(observed, condition=2), slot=0, language="en")
        for candidate in (stable, sensor):
            caps = [struct.unpack_from("<BBBBHHHHHBB", candidate.records.node_bytes, offset)[1]
                    for offset in range(0, len(candidate.records.node_bytes), 16)]
            self.assertNotIn(4, caps)
        self.assertNotEqual(stable.records.program_sha256, sensor.records.program_sha256)
        with self.assertRaises(ValueError):
            backend(replace(observed, expedition_flags=7 | 64, sample_available=0), slot=0, language="en")

    def test_native_semantic_factory_uses_exact_founder_not_first_party_member(self):
        backend = fixture_qualification_backend(build_sha256=BUILD)
        observed = replace(decode_snapshot(snapshot(), BUILD, "isolated"), map_group=75, map_number=2, station_state=0xB3)
        healthy = replace(observed.party[0], slot=1, hp=12)
        observed = replace(observed, party=(*observed.party, healthy), founder_slot=1)
        with self.assertRaises(ValueError):
            backend(observed, slot=0, language="en")
        self.assertTrue(backend(replace(observed, founder_slot=0), slot=0, language="en").eligibility.needs_hp)

    def test_native_semantic_fixture_is_bilingual_same_canonical_package(self):
        backend = fixture_qualification_backend(build_sha256=BUILD)
        observed = replace(decode_snapshot(snapshot(), BUILD, "isolated"), map_group=2, map_number=5,
                           expedition_flags=7 | 64, condition=0, sample_available=1)
        en = backend(observed, slot=0, language="en")
        pt = backend(replace(observed, language="pt-BR"), slot=0, language="pt-BR")
        self.assertEqual(en.records.program_sha256, pt.records.program_sha256)
        self.assertNotEqual(en.records.text_bytes, pt.records.text_bytes)


class QualificationServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "programs.sqlite3"
        self.calls = []
        def backend(observed, *, slot, language):
            self.calls.append(observed.snapshot_sha256)
            return QualificationCandidate(records(language), BUILD, 1, Eligibility(items=((77, 1),)))
        self.backend = backend
        self.service = QualificationService(self.path, build_sha256=BUILD, backend=backend)

    def tearDown(self):
        self.service.close()
        self.temp.cleanup()

    def test_retry_and_restart_reuse_same_payload_without_backend_call(self):
        observed = decode_snapshot(snapshot(), BUILD, "isolated")
        first = self.service.resolve(observed, slot=0, language="en")
        self.service.close()
        self.service = QualificationService(self.path, build_sha256=BUILD, backend=self.backend)
        self.assertEqual(self.service.resolve(observed, slot=0, language="en"), first)
        self.assertEqual(len(self.calls), 1)

    def test_active_program_is_restored_exactly_and_never_regenerated_after_missing_store(self):
        first = self.service.resolve(decode_snapshot(snapshot(), BUILD, "isolated"), slot=0, language="en")
        active = decode_snapshot(snapshot(active=first, medium=0), BUILD, "isolated")
        self.assertEqual(self.service.resolve(active, slot=0, language="en"), first)
        self.assertEqual(len(self.calls), 1)
        with self.assertRaisesRegex(ValueError, "active_package_missing"):
            self.service.resolve(replace(active, branch_id="copied"), slot=0, language="en")
        self.assertEqual(len(self.calls), 1)

    def test_changed_inventory_and_corrupt_cache_never_replan_same_offer(self):
        self.service.resolve(decode_snapshot(snapshot(), BUILD, "isolated"), slot=0, language="en")
        with self.assertRaisesRegex(ValueError, "offer_no_longer_feasible"):
            self.service.resolve(decode_snapshot(snapshot(medium=0), BUILD, "isolated"), slot=0, language="en")
        self.service.db.execute("UPDATE qualification_payloads SET checksum=?", ("0" * 64,))
        with self.assertRaisesRegex(ValueError, "retained_payload_corrupt"):
            self.service.resolve(decode_snapshot(snapshot(), BUILD, "isolated"), slot=0, language="en")
        self.assertEqual(len(self.calls), 1)

    def test_unknown_native_build_or_wrong_requested_locale_is_refused(self):
        observed = decode_snapshot(snapshot(), BUILD, "isolated")
        for bad in (replace(observed, build_sha256="f" * 64), replace(observed, language="pt-BR")):
            with self.assertRaisesRegex(ValueError, "request_binding_mismatch"):
                self.service.resolve(bad, slot=0, language="en")

    def test_bilingual_fixture_packages_publish_together_and_rehydrate_same_instance(self):
        self.service.backend = fixture_qualification_backend(build_sha256=BUILD)
        observed = replace(decode_snapshot(snapshot(), BUILD, "isolated"), map_group=2, map_number=5,
                           expedition_flags=7 | 64, condition=0, sample_available=1)
        first = self.service.resolve(observed, slot=0, language="en")
        active = decode_snapshot(snapshot(active=first, locale=1), BUILD, "isolated")
        # No backend access is permitted after the accepted package is cached.
        self.service.backend = lambda *args, **kwargs: self.fail("accepted package regenerated")
        translated = self.service.resolve(active, slot=0, language="pt-BR")
        self.assertEqual(validate_payload(first)["package_sha256"], validate_payload(translated)["package_sha256"])
        self.assertEqual(validate_payload(first)["instance_id"], validate_payload(translated)["instance_id"])
        self.assertEqual(validate_payload(translated)["language"], "pt-BR")

    def test_wire_roundtrip_is_separate_protocol_and_sequence_bound(self):
        async def run():
            server = await asyncio.start_server(self.service.handle, "127.0.0.1", 0)
            try:
                for seq, expected in ((1, b"HDY1|PROGRAM|1|"), (2, b"HDY1|UNAVAILABLE|")):
                    reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
                    writer.write(f"HDY1|REQ|{seq}|en|isolated|0|{snapshot().hex()}\n".encode())
                    await writer.drain()
                    response = await reader.readline()
                    self.assertTrue(response.startswith(expected), response[:100])
                    writer.close()
                    await writer.wait_closed()
            finally:
                server.close()
                await server.wait_closed()
        asyncio.run(run())

    def test_catalog_requires_explicit_qualification_and_exact_build(self):
        item = records()
        value = {"schema_version": 1, "mode": "instrumented_qualification", "build_sha256": BUILD,
            "candidates": [{"language": "en", "program_sha256": PACKAGE, "revision": 1,
                "nodes_hex": item.node_bytes.hex(), "choices_hex": item.choice_bytes.hex(),
                "text_hex": item.text_bytes.hex(), "eligibility": {"items": [[77, 1]]}}]}
        path = Path(self.temp.name) / "catalog.json"
        path.write_text(json.dumps(value))
        backend = catalog_backend(path, build_sha256=BUILD)
        self.assertEqual(backend(decode_snapshot(snapshot(), BUILD, "isolated"), slot=0, language="en").records, item)
        value["mode"] = "native_verified"
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "qualification_catalog_required"):
            catalog_backend(path, build_sha256=BUILD)

    def test_idle_connection_survives_menus_and_serves_multiple_requests(self):
        async def run():
            server=await asyncio.start_server(self.service.handle,"127.0.0.1",0,limit=12288)
            port=server.sockets[0].getsockname()[1]
            try:
                reader,writer=await asyncio.open_connection("127.0.0.1",port)
                await asyncio.sleep(3.15)
                for sequence in (1,2):
                    writer.write(f"HDY1|REQ|{sequence}|en|isolated|0|{snapshot(seq=sequence).hex()}\n".encode())
                    await writer.drain()
                    response=await asyncio.wait_for(reader.readline(),2)
                    self.assertTrue(response.startswith(f"HDY1|PROGRAM|{sequence}|".encode()),response[:100])
                writer.close();await writer.wait_closed()
            finally:
                server.close();await server.wait_closed()
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
