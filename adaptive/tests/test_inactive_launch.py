"""History ABI selection follows exact ROM bytes, preserving candidate08 support."""
from pathlib import Path
from hashlib import sha256
import struct,tempfile,unittest
from tests.test_project_launch import build
from companion.project_launch import project_config,HISTORY_V2
class InactiveLaunchTests(unittest.TestCase):
    def test_old_and_new_descriptors_are_selected_exactly(self):
        with tempfile.TemporaryDirectory() as directory:
            _,manifest=build(Path(directory))
            self.assertEqual(project_config(manifest,port=8896,branch='test',session='local')[1]['version'],1)
            path=Path(manifest['artifacts']['pokeemerald.gba']['path']);rom=bytearray(path.read_bytes())
            struct.pack_into('<16I',rom,128,*HISTORY_V2);path.write_bytes(rom);manifest['rom_sha256']=sha256(rom).hexdigest()
            self.assertEqual(project_config(manifest,port=8896,branch='test',session='local')[1]['version'],2)
            struct.pack_into('<I',rom,128+28,116);path.write_bytes(rom);manifest['rom_sha256']=sha256(rom).hexdigest()
            with self.assertRaisesRegex(ValueError,'descriptor differs'):
                project_config(manifest,port=8896,branch='test',session='local')
