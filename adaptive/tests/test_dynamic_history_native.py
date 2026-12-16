"""Production native retirement/history protocol under UBSan; no emulator claim."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]

class NativeHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler=shutil.which('cc')
        if not compiler: raise unittest.SkipTest('C compiler unavailable')
        cls.directory=tempfile.TemporaryDirectory(dir=ROOT,prefix='helix-history-')
        cls.binary=Path(cls.directory.name)/'history'
        result=subprocess.run([compiler,'-std=c99','-Wall','-Wextra','-Werror','-fsanitize=undefined',
            '-fno-sanitize-recover=all','-DHELIX_CONTENT_STORAGE_HOST','-I',str(ROOT/'gameplay/native'),
            str(ROOT/'gameplay/native/helix_content_storage.c'),str(ROOT/'gameplay/native/helix_dynamic_history.c'),
            str(ROOT/'tests/dynamic_history_harness.c'),'-o',str(cls.binary)],capture_output=True,text=True)
        if result.returncode: raise AssertionError(result.stderr)
    @classmethod
    def tearDownClass(cls): cls.directory.cleanup()
    def run_case(self,case):
        result=subprocess.run([str(self.binary),str(case)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
    def test_completed_saved_pin_retirement_and_third_instance(self): self.run_case(0)
    def test_lost_ack_old_save_and_missing_after_reload(self): self.run_case(1)
    def test_all_single_bit_damage_wrong_pin_and_namespace(self): self.run_case(2)
    def test_stamped_header_without_successful_flash_cannot_retire(self): self.run_case(3)
    def test_bounded_ring_sequence_gap_and_load_epoch(self): self.run_case(4)
    def test_safe_poll_stale_generation_and_exhaustion(self): self.run_case(5)
    def test_migration_binding_clears_old_save_authority_without_inventing_events(self): self.run_case(6)
    def test_v2_upgrade_requires_actual_ordinary_save_before_retirement(self): self.run_case(7)
