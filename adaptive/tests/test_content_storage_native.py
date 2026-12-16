"""Pure production storage C under UBSan; not emulator/save-sector acceptance."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class NativeContentStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("cc")
        if not compiler:
            raise unittest.SkipTest("C compiler unavailable")
        cls.directory = tempfile.TemporaryDirectory(dir=ROOT,prefix="helix-content-storage-")
        cls.binary = Path(cls.directory.name) / "storage"
        subprocess.run(
            [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
             "-fno-sanitize-recover=all", "-DHELIX_CONTENT_STORAGE_HOST",
             "-I", str(ROOT / "gameplay/native"),
             str(ROOT / "gameplay/native/helix_content_storage.c"),
             str(ROOT / "tests/content_storage_harness.c"), "-o", str(cls.binary)],
            check=True, capture_output=True, text=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_case(self, number):
        subprocess.run([str(self.binary), str(number)], check=True, capture_output=True, text=True)

    def test_exact_geometry_and_zero_only_migration(self): self.run_case(0)
    def test_every_single_bit_and_unknown_schema_refuse(self): self.run_case(1)
    def test_duplicate_admission_pin_binding_and_full_slots(self): self.run_case(2)
    def test_effect_requires_current_consent_and_runs_once(self): self.run_case(3)
    def test_resource_depletion_and_cancel_preserve_state(self): self.run_case(4)
    def test_crash_and_lost_ack_do_not_reexecute(self): self.run_case(5)
    def test_archive_ack_requires_exact_saved_completed_receipt(self): self.run_case(6)
    def test_serial_and_revision_exhaustion_refuse(self): self.run_case(7)
    def test_64_instances_with_another_active_slot_and_512_operations(self): self.run_case(8)
    def test_exact_slot_admission_resume_capacity_and_retired_gap(self): self.run_case(9)
    def test_sha256_known_vectors_padding_and_multiple_blocks(self):
        result = subprocess.run([str(self.binary), "10"], check=True, capture_output=True, text=True)
        values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        for size in (0, 3, 55, 56, 63, 64, 65, 136, 447, 448, 511, 512):
            self.assertEqual(values[f"sha{size}"], hashlib.sha256(bytes(i % 256 for i in range(size))).hexdigest())
        self.assertEqual(values["abc"], "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        self.assertEqual(values["million"], "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0")
    def test_archive_chain_known_vector_replay_rollback_and_count_sanity(self): self.run_case(11)
    def test_explicit_v2_upgrade_preserves_pins_and_refuses_damage_or_exhaustion(self): self.run_case(12)



if __name__ == "__main__":
    unittest.main()
