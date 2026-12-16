"""Independent evidence decoding and safe mechanical route selection."""
import importlib.util
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), ROOT / 'scripts' / (name + '.py'))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


controller = module('run-field-research-e2e')
observer = module('personalized_e2e_observer')


def record(version=1, cargo=0, collected=0, processed=0):
    raw = bytearray(64)
    raw[:6] = bytes((0x45, 0x4a, version, 95, 1, 1))
    struct.pack_into('<H', raw, 6, 6)
    struct.pack_into('<HH', raw, 46, 10, 3)
    raw[51] = 50
    struct.pack_into('<BBHHH', raw, 52, cargo, int(bool(cargo)), collected, processed, 0)
    return seal(raw)


def seal(raw):
    struct.pack_into('<I', raw, 60, zlib.crc32(raw[:60]))
    return raw


class ResearchEvidenceTests(unittest.TestCase):
    def test_legacy_and_exact_cargo_lifecycle_remain_distinct(self):
        old = controller.expedition(record().hex())
        cargo = controller.expedition(record(2, 1, 1, 0).hex())
        output = controller.expedition(record(2, 0, 1, 1).hex())
        renewed = controller.expedition(record(2, 1, 2, 1).hex())
        self.assertEqual((old['version'], old['collected']), (1, 0))
        self.assertEqual((cargo['cargo'], output['cargo'], renewed['collected']), (1, 0, 2))
        self.assertEqual(controller.expedition(bytes(64).hex())['version'], 0)

    def test_valid_crc_does_not_hide_bad_history_or_legacy_reserved_data(self):
        for version, cargo, collected, processed in ((1, 1, 1, 0), (2, 0, 2, 0), (2, 1, 0, 0), (2, 0, 1, 2)):
            with self.subTest(state=(version, cargo, collected, processed)), self.assertRaises(ValueError):
                controller.expedition(record(version, cargo, collected, processed).hex())
        for offset, value in ((53, 2), (58, 1), (3, 31), (50, 1)):
            bad = record(2, 1, 1, 0)
            bad[offset] = value
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                controller.expedition(seal(bad).hex())

    def test_snapshot_requires_versioned_extension_and_consistent_cargo(self):
        raw = bytearray(2912)
        struct.pack_into('<3I', raw, 0, 0x31584754, 2, 2912)
        struct.pack_into('<I', raw, 23 * 4, 0x31524648)
        struct.pack_into('<6I', raw, 26 * 4, 1, 4, 3, 127, 33, 21)
        self.assertEqual(controller.research_snapshot(raw.hex())['pp'], 21)
        for word, value in ((1, 1), (23, 0), (28, 2), (29, 256), (31, 256)):
            bad = bytearray(raw)
            struct.pack_into('<I', bad, word * 4, value)
            with self.subTest(word=word), self.assertRaises(ValueError):
                controller.research_snapshot(bad.hex())

    def test_berry_quantities_follow_native_xor_and_keep_actual_slot(self):
        key = 0xABCDEF98
        raw = struct.pack('<6H', 0, key & 65535, 520, 1 ^ (key & 65535), 521, 8 ^ (key & 65535))
        rows = controller.berries({'berry_inventory': raw.hex(), 'bag_key': key})
        self.assertEqual(rows, [{'index': 1, 'item': 520, 'count': 1}, {'index': 2, 'item': 521, 'count': 8}])

    def test_route_selects_native_capability_instead_of_generated_text(self):
        raw = bytearray(2384)
        raw[8] = 3
        struct.pack_into('<BBBBHHHHHBB', raw, 80, 1, 0, 255, 255, 0, 0, 0, 0, 0, 2, 0)
        for index, capability in ((1, 11), (2, 12)):
            struct.pack_into('<BBBBHHHHHBB', raw, 80 + 16 * index, 3, capability, 255, 255, 0, 0, 0, 0, 0, 0, 0)
        raw[592], raw[600] = 1, 2
        self.assertEqual(controller.actions(raw, 0), {11, 12})
        self.assertEqual(controller.actions(raw, raw[600]), {12})
        raw[80 + 16 + 2] = 1
        with self.assertRaises(ValueError):
            controller.actions(raw, 1)

    def test_finish_refuses_to_execute_an_additional_native_effect(self):
        run = controller.FieldResearchRun.__new__(controller.FieldResearchRun)
        run.emu = SimpleNamespace(state=lambda: {'companion': {'party': [], 'boxed': []}})
        run.free = lambda _: False
        run.research = lambda: {'cargo': 1}
        run.berry_count = lambda: 0
        run.storage = lambda: SimpleNamespace(slots=[SimpleNamespace(status=1, checkpoint=3)])
        raw = bytearray(2384)
        raw[80 + 16 * 3] = 3
        run.program = lambda _: raw
        run.step, run.continue_navigation = Mock(), Mock()
        with self.assertRaisesRegex(AssertionError, 'additional effect'):
            run.finish()
        run.step.assert_not_called()
        run.continue_navigation.assert_not_called()

    def test_exact_elf_inventory_layout_is_checked(self):
        result = 'berries=2124\nbytes=184\nitem_size=4\nkey=172\npocket=5\ncursor=8\nscroll=18\n'
        manifest = {'artifacts': {'pokeemerald.elf': {'path': '/isolated/candidate.elf'}}}
        with patch('e2e_build_inputs.observer_gdb', return_value=Path('/toolchain/gdb')), patch.object(
                observer.subprocess, 'check_output', return_value=result) as call:
            self.assertEqual(observer.research_inventory_layout(manifest)['bytes'], 184)
            self.assertIn('file /isolated/candidate.elf', call.call_args.args[0])
        with patch('e2e_build_inputs.observer_gdb', return_value=Path('/toolchain/gdb')), patch.object(
                observer.subprocess, 'check_output', return_value=result.replace('item_size=4', 'item_size=8')):
            with self.assertRaises(ValueError):
                observer.research_inventory_layout(manifest)

    def test_generated_lua_only_reads_and_writes_valid_extended_json(self):
        from lupa import LuaRuntime
        layout = dict(berries=2124, bytes=8, item_size=4, key=172, pocket=5, cursor=8, scroll=18)
        names = ('gSaveBlock1Ptr', 'gSaveBlock3Ptr', 'gSaveCounter', 'gHelixDynamicMailbox',
                 'gHelixTrainerSnapshot', 'gSaveBlock2Ptr', 'gBagPosition', 'gSpecialVar_ItemId')
        symbols = {name: 0x02000000 + index * 4096 for index, name in enumerate(names)}
        sb1, sb2, sb3 = 0x02020000, 0x02028000, 0x02030000
        memory = {}

        def put(address, value, size):
            for offset in range(size):
                memory[address + offset] = (value >> (8 * offset)) & 255

        for name, value in (('gSaveBlock1Ptr', sb1), ('gSaveBlock2Ptr', sb2), ('gSaveBlock3Ptr', sb3)):
            put(symbols[name], value, 4)
        put(sb1 + layout['berries'], 520, 2)
        put(sb1 + layout['berries'] + 2, 1 ^ 1234, 2)
        put(sb1 + layout['berries'] + 6, 1234, 2)
        put(sb2 + layout['key'], 1234, 4)
        put(symbols['gBagPosition'] + layout['pocket'], 3, 1)
        put(symbols['gSpecialVar_ItemId'], 520, 2)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            rom = directory / 'candidate.gba'
            rom.write_bytes(b'fixture-exact-rom')
            manifest = dict(symbols=symbols, helix_dynamic_capabilities=(1 << 11),
                            rom_sha256=sha256(rom.read_bytes()).hexdigest(),
                            artifacts={'pokeemerald.gba': {'path': str(rom)}})
            (directory / 'build.json').write_text(json.dumps(manifest))
            (directory / 'bridge-bootstrap.lua').write_text('')
            with patch.object(observer, 'research_inventory_layout', return_value=layout):
                lua_path = observer.prepare(directory)
            lua = LuaRuntime(unpack_returned_tuples=True)
            lua.globals().read_memory = lambda address, size: sum(memory.get(address+i, 0) << (8*i) for i in range(size))
            lua.execute('''
                emu={read8=function(_,a)return read_memory(a,1)end,
                     read16=function(_,a)return read_memory(a,2)end,
                     read32=function(_,a)return read_memory(a,4)end,
                     currentFrame=function()return 6 end}
                callbacks={handlers={},add=function(self,name,fn)self.handlers[name]=fn;return name end,
                           remove=function()end}
            ''')
            before = dict(memory)
            lua.execute(lua_path.read_text())
            for _ in range(6):
                lua.execute('callbacks.handlers.frame()')
            result = json.loads((directory / 'personalized-state.json').read_text())
            self.assertEqual(controller.berries(result), [{'index': 0, 'item': 520, 'count': 1}])
            self.assertEqual((result['bag_index'], result['selected_item']), (0, 520))
            self.assertEqual(memory, before)


if __name__ == '__main__':
    unittest.main()
