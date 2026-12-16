"""Actual native lifecycle/proof code under UBSan; no emulator acceptance claim."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
class InactiveNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler=shutil.which('cc')
        if not compiler:raise unittest.SkipTest('C compiler unavailable')
        cls.directory=tempfile.TemporaryDirectory(dir=ROOT,prefix='helix-inactive-')
        cls.binary=Path(cls.directory.name)/'inactive'
        command=[compiler,'-std=c99','-Wall','-Wextra','-Werror','-fsanitize=undefined','-fno-sanitize-recover=all',
            '-DHELIX_CONTENT_STORAGE_HOST','-I',str(ROOT/'gameplay/native'),
            str(ROOT/'gameplay/native/helix_content_storage.c'),str(ROOT/'gameplay/native/helix_dynamic_history.c'),
            str(ROOT/'tests/dynamic_inactive_harness.c'),'-o',str(cls.binary)]
        result=subprocess.run(command,capture_output=True,text=True)
        if result.returncode:raise AssertionError(result.stderr)
    @classmethod
    def tearDownClass(cls):cls.directory.cleanup()
    def case(self,n):
        r=subprocess.run([str(self.binary),str(n)],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
    def test_exact_checkpoint_effect_receipts_restore_once(self):self.case(0)
    def test_latest_restore_or_retire_blocks_older_suspend(self):self.case(1)
    def test_each_link_byte_damage_cancel_load_timeout_reconnect_refuses(self):self.case(2)
    def test_only_verified_full_save_no_pending_consent(self):self.case(3)
    def test_162_operations_three_serials_stream_without_total_timeout(self):self.case(4)
    def test_v3_upgrade_and_old_save_rollback_preserve_native_head(self):self.case(5)
    def test_next_selection_requires_lower_serial_and_full_ancestry(self):self.case(6)

    def test_nonempty_legacy_HCA3_prefix_is_preserved_and_provable(self):self.case(7)
    def test_operation_domains_match_independent_little_endian_hash(self):
        import hashlib,struct
        r=subprocess.run([str(self.binary),'8'],capture_output=True,text=True,check=True)
        values=dict(line.split('=',1) for line in r.stdout.splitlines() if '=' in line)
        for op in range(4):
            checkpoint=struct.pack('<16s32sIIHBBIIIIII12x',b'i'*16,b'p'*32,1,2,6,
                2 if op<2 else 1,255,28,0,0,0,11,1 if op<2 else 0)
            wire=(b'HCA3' if op==0 else b'HCO4')+b's'*16+bytes(16)+struct.pack('<I',1)
            if op:wire+=struct.pack('<I',op)
            self.assertEqual(values[f'head{op}'],hashlib.sha256(wire+checkpoint).digest()[:16].hex())
