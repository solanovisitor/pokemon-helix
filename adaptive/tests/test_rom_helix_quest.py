"""Independent native quest checks. C and script execution are not mGBA proof."""

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import test_rom_helix_signal as signal_tests
from tests import test_rom_helix_region as region_tests


ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "game"


def native_source():
    source = signal_tests.HelixSignalNativeTests().native_source()
    source = source.replace("int main(void)", "int existing_signal_main(void)")
    source = source.replace("#define HELIX_CROSS_TEST_ENABLE_UNRELEASED\n", "")
    source = source.replace("typedef int32_t s32;", "typedef int32_t s32;\ntypedef int16_t s16;")
    source = source.replace(
        "struct SaveBlock1 { u8 before[104];",
        "struct SaveBlock1 { struct { u8 mapGroup, mapNum; } location; "
        "struct { s16 x, y; } pos; u8 flags[512]; u8 before[104];")
    source = source.replace(
        "static void FlagSet(u16 id) { flags[id]=true; }",
        "static void FlagSet(u16 id) { assert(id < 256); flags[id]=true; "
        "save1.flags[id / 8] |= 1u << (id % 8); }")
    source = source.replace(
        "static void FlagClear(u16 id) { flags[id]=false; }",
        "static void FlagClear(u16 id) { assert(id < 256); flags[id]=false; "
        "save1.flags[id / 8] &= ~(1u << (id % 8)); }")
    source += r'''
#define MAP_HELIX_FIELD_VILLAGE (75 << 8)
#define MAP_SHELTER_TRAIL (1 | (75 << 8))
#define MAP_FIELD_RESEARCH_POST (2 | (75 << 8))
#define MAP_HELIX_FIELD_POST MAP_FIELD_RESEARCH_POST
#define MAP_GROUP(map) ((map) >> 8)
#define MAP_NUM(map) ((map) & 255)
#define MAP_OFFSET 7
#define MULTI_B_PRESSED 127
#define MULTI_BRINEY_ON_DEWFORD 11
static u16 gSpecialVar_0x800A;
static s16 targetX, targetY;
static void GetXYCoordsOneStepInFrontOfPlayer(s16 *x, s16 *y) { *x = targetX; *y = targetY; }
static bool8 FlagGet(u16 flag) { return (save1.flags[flag / 8] & (1u << (flag % 8))) != 0; }
static void StringAppend(u8 *out, const u8 *text)
{
    size_t offset = strcspn((const char *)out, "$"), length = strlen((const char *)text);
    assert(offset + length < 1000);
    memcpy(out + offset, text, length + 1);
}
struct MenuAction { const u8 *text; union { void (*void_u8)(u8); u8 (*u8_void)(void); } func; };
static u16 testMenuId, testMenuSize, testMenuDefault, testMenuDraws;
static const struct MenuAction *testMenuActions;
static void DrawMultichoiceMenuInternal(u8 left, u8 top, u8 id, bool8 ignoreB,
    u8 cursor, const struct MenuAction *actions, int count)
{
    assert(left < 30 && top < 20 && !ignoreB && cursor < count && count >= 1 && count <= 8);
    testMenuId = id; testMenuSize = count; testMenuDefault = cursor;
    testMenuActions = actions; testMenuDraws++;
}
'''
    header = "\n".join(line for line in (GAME / "include/helix_quest.h").read_text().splitlines()
                       if not line.startswith("#include"))
    quest = "\n".join(line for line in (GAME / "src/helix_quest.c").read_text().splitlines()
                      if not line.startswith("#include"))
    region_header = "\n".join(line for line in (GAME / "include/helix_region.h").read_text().splitlines()
                              if not line.startswith("#include"))
    region_source = "\n".join(line for line in (GAME / "src/helix_region.c").read_text().splitlines()
                              if not line.startswith("#include"))
    return (source + header + "\n" + quest.replace(r"\p", r"\f")
            + "\n#define VAR_HELIX_FIELD_RESEARCH 0x40FF\n" + region_header
            + "\n" + region_source.replace(r"\p", r"\f"))


class HelixQuestNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("clang")
        if compiler is None:
            raise AssertionError("clang required for independent native quest validation")
        cls.temporary = tempfile.TemporaryDirectory(prefix="helix-quest-native-")
        cls.addClassCleanup(cls.temporary.cleanup)
        directory = Path(cls.temporary.name)
        cls.binary = directory / "quest"
        script = (GAME / "data/scripts/helix_region.inc").read_text()
        code = (native_source() + region_tests.script_driver(script, quest=True)
                + (ROOT / "tests/rom_helix_quest_cases.c").read_text())
        (directory / "quest.c").write_text(code)
        result = subprocess.run([
            compiler, "-std=gnu17", "-Wall", "-Wextra", "-Werror",
            "-Wno-unused-variable", "-Wno-unused-parameter", "-Wno-unused-function",
            "-fsanitize=undefined", "-fno-sanitize-recover=all", "-O1",
            str(directory / "quest.c"), "-o", str(cls.binary),
        ], text=True, capture_output=True, timeout=20)
        if result.returncode:
            raise AssertionError(result.stderr)

    def run_native(self, case):
        result = subprocess.run([str(self.binary), case], text=True, capture_output=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_all_65536_words_per_founder_match_independent_allowed_meanings(self):
        self.run_native("words")

    def test_both_founders_orders_hypotheses_and_endings_preserve_old_history(self):
        self.run_native("routes")

    def test_physical_location_companion_and_transient_guards_fail_closed(self):
        self.run_native("guards")

    def test_all_pages_and_native_menus_are_read_only_and_bounded(self):
        self.run_native("display")

    def test_real_scripts_cancel_every_boundary_and_commit_each_final_choice_once(self):
        self.run_native("events")

    def test_script_check_detects_observation_committed_after_cancel(self):
        region = (GAME / "data/scripts/helix_region.inc").read_text()
        quest = (GAME / "data/scripts/helix_quest.inc").read_text()
        gate = "\tgoto_if_ne VAR_RESULT, 0, HelixQuest_Cancelled\n\tsetvar VAR_0x8006, 8"
        self.assertEqual(quest.count(gate), 1)
        mutant = quest.replace(gate, "\tsetvar VAR_0x8006, 8")
        cases = (ROOT / "tests/rom_helix_quest_cases.c").read_text().replace(
            "int main(int argc, char **argv)", "int unused_cases_main(int argc, char **argv)")
        code = (native_source() + region_tests.script_driver(region + "\n" + mutant, quest=True)
                + cases + "\nint main(void) { TestEvents(); return 0; }\n")
        with self.assertRaisesRegex(AssertionError, "Assertion|assert"):
            signal_tests.HelixSignalNativeTests().compile_run(code)

    def test_native_text_preprocessor_accepts_actual_quest_and_menu_tables(self):
        source = (GAME / "src/helix_quest.c").read_text()
        tables = source[source.index("#define QUEST_PAIR"):source.index("static u16 QuestRaw")]
        tables += source[source.index("#define QUEST_OPTION"):source.index("void ShowHelixQuestMenu")]
        declarations = ("typedef unsigned char u8;\n#define NULL ((void *)0)\n"
                        "struct MenuAction { const u8 *text; union { void (*void_u8)(u8); "
                        "u8 (*u8_void)(void); } func; };\n")
        cpp = subprocess.run([shutil.which("clang"), "-E", "-P", "-x", "c", "-"],
                             input=declarations + tables, text=True, capture_output=True, timeout=5)
        self.assertEqual(cpp.returncode, 0, cpp.stderr)
        preproc = GAME / "tools/preproc/preproc"
        self.assertTrue(preproc.is_file(), "Retained native text preprocessor is required")
        encoded = subprocess.run([str(preproc), "-i", "helix_quest.c", str(GAME / "charmap.txt")],
                                 input=cpp.stdout, text=True, capture_output=True, timeout=5)
        self.assertEqual(encoded.returncode, 0, encoded.stderr)
        converted = re.sub(r'__attribute__\(\(section\("(?:\\.|[^"\\])*"\)\)\)', "", encoded.stdout)
        signal_tests.HelixSignalNativeTests().compile_run(converted + "\nint main(void){return 0;}\n")

    def test_actual_native_text_and_menu_labels_fit_stock_normal_font(self):
        font = (GAME / "src/fonts.c").read_text()
        widths = [int(number) for number in re.findall(r"\d+", re.search(
            r"gFontNormalLatinGlyphWidths\[\] = \{(.*?)\};", font, re.S)[1])]
        charmap = {}
        for line in (GAME / "charmap.txt").read_text().splitlines():
            match = re.match(r"'(.+)'\s*=\s*([0-9A-F]{2})\b", line)
            if match:
                charmap[match[1].replace(r"\'", "'")] = int(match[2], 16)
        source = (GAME / "src/helix_quest.c").read_text()
        source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
        source = "\n".join(line for line in source.splitlines() if not line.startswith("#include"))
        texts = re.findall(r'"((?:[^"\\]|\\.)*)"', source)
        self.assertGreaterEqual(len(texts), 46)
        widest = max((c for c in charmap if len(c) == 1), key=lambda c: widths[charmap[c]])
        for text in texts:
            text = text.replace("{STR_VAR_1}", widest * 10)
            for line in re.split(r"\\[npl]|\$", text):
                if not line:
                    continue
                self.assertFalse(set(line) - charmap.keys(), line)
                # The native menu adds eight pixels of framing. Applying that
                # budget to every packet is conservative for dialogue.
                self.assertLessEqual(8 + sum(widths[charmap[c]] for c in line), 208, line)

    def test_reserved_flags_are_permanent_and_outside_old_receipts(self):
        header = (GAME / "include/helix_quest.h").read_text()
        self.assertRegex(header, r"#define HELIX_QUEST_FIRST_FLAG\s+0x20\b")
        source = (GAME / "src/helix_quest.c").read_text()
        self.assertNotRegex(source, r"\b(?:VarSet|SetMonData|CreateMon\w*|RecordMonBirthDate)\s*\(")
        self.assertNotRegex(source, r"\b(?:time|rand|Random|GetLocalTime|GiveMonToPlayer|AddBagItem)\s*\(")
        self.assertNotRegex((GAME / "include/global.h").read_text(), r"helixQuest|questProgress")
        flags = (GAME / "include/constants/flags.h").read_text()
        # Native reset clears only flags below0x20. The next range is persisted.
        self.assertRegex(flags, r"#define TEMP_FLAGS_END\s+FLAG_TEMP_1F\b")
        self.assertTrue(re.search(r"#define FLAG_TEMP_1F\s+\(TEMP_FLAGS_START \+ 0x1F\)", flags))
        self.assertTrue(re.search(r"#define TEMP_FLAGS_START\s+0x0\b", flags))


if __name__ == "__main__":
    unittest.main()
