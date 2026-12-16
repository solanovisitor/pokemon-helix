"""Actual successor/storage/program C under UBSan; no ROM acceptance claim."""
from pathlib import Path
import shutil, subprocess, tempfile, unittest
ROOT=Path(__file__).resolve().parents[1]
class NativeSuccessorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc=shutil.which('cc')
        if not cc:raise unittest.SkipTest('No C compiler')
        cls.directory=tempfile.TemporaryDirectory(dir=ROOT,prefix='helix-successor-');cls.binary=Path(cls.directory.name)/'test'
        cmd=[cc,'-std=c99','-Wall','-Wextra','-Werror','-fsanitize=undefined','-fno-sanitize-recover=all','-DHELIX_CONTENT_STORAGE_HOST','-I',str(ROOT/'gameplay/native')]
        cmd += [str(ROOT/'gameplay/native'/name) for name in ('helix_content_storage.c','helix_quest_program.c','helix_quest_successor.c','helix_dynamic_history.c')]
        cmd += [str(ROOT/'tests/quest_successor_harness.c'),'-o',str(cls.binary)]
        result=subprocess.run(cmd,capture_output=True,text=True)
        if result.returncode:raise AssertionError(result.stderr)
    @classmethod
    def tearDownClass(cls):cls.directory.cleanup()
    def case(self,n):
        result=subprocess.run([str(self.binary),str(n)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
    def test_actual_consent_atomic_pin_change_mask_retention_and_replay(self):self.case(0)
    def test_dishonest_past_action_argument_or_text_refused(self):self.case(1)
    def test_pending_stale_identity_generation_and_revision_refuse(self):self.case(2)
    def test_every_program_single_bit_corruption_and_unsafe_point(self):self.case(3)
    def test_continue_new_pin_and_rollback_old_pin(self):self.case(4)
    def test_choice_boundary_past_choice_and_future_cost(self):self.case(5)
