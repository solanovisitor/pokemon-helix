"""Production companion field readiness, immutable inspection and puzzle routing."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.test_helix_font import apply_native_latin_width_remap

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "game"


class HelixSignalNativeTests(unittest.TestCase):
    def compile_run(self, source):
        compiler = shutil.which("clang")
        self.assertIsNotNone(compiler)
        with tempfile.TemporaryDirectory(prefix="helix-signal-") as directory:
            path = Path(directory)
            (path / "signal.c").write_text(source)
            command = [compiler, "-std=gnu17", "-Wall", "-Wextra", "-Werror",
                       "-Wno-unused-variable", "-Wno-unused-parameter", "-Wno-unused-function",
                       "-fsanitize=undefined", "-fno-sanitize-recover=all",
                       str(path / "signal.c"), "-o", str(path / "signal")]
            result = subprocess.run(command, text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([str(path / "signal")], text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)

    def native_source(self, enabled=True):
        genesis = (GAME / "src/helix_genesis.c").read_text()
        genesis = genesis[genesis.index("#define HELIX_MAGIC"):]
        signal = (GAME / "src/helix_signal.c").read_text()
        signal = "\n".join(line for line in signal.splitlines() if not line.startswith("#include"))
        signal = signal.replace(r"\p", r"\f")
        individual = (GAME / "src/aurora_individual.c").read_text()
        crc = individual[individual.index("u32 AuroraIndividualCrc32"):individual.index("bool32 AuroraIndividualValidatePayload")]
        harness = (ROOT / "tests/rom_helix_genesis_cases.c").read_text().split("/* CRC */")[0]
        headers = "\n".join(line for name in ("aurora_combat.h", "helix_genesis.h", "helix_signal.h")
                            for line in (GAME / "include" / name).read_text().splitlines()
                            if not line.startswith("#include"))
        harness = harness.replace('#include "helix_genesis.h"', headers)
        constants = sorted(set(re.findall(r"\b(?:FLAG_[A-Z0-9_]+|VAR_[A-Z0-9_]+)\b", genesis + signal))
                           | {"VAR_SIGNAL_QUEST_STATE", "VAR_SIGNAL_MOTIVATION"})
        defines = "\n".join(f"#define {name} {index}" for index, name in enumerate(constants))
        battle = (GAME / "include/constants/battle.h").read_text()
        defines += "\n" + "\n".join(re.findall(r"^#define B_OUTCOME_[A-Z_]+\s+.*$", battle, re.M))
        defines += "\n#define BATTLE_TYPE_TRAINER 8\n#define COMPOUND_STRING(s) ((const u8 *)(s))\n#define EOS 0"
        defines += "\n#define ARRAY_COUNT(a) (sizeof(a) / sizeof((a)[0]))"
        signal_constants = (GAME / "include/constants/ai_bridge.h").read_text()
        defines += "\n" + "\n".join(re.findall(r"^#define SIGNAL_[A-Z_]+\s+.*$", signal_constants, re.M))
        # The public export replaces accepted identity constants with synthetic
        # bindings. Preserve those bindings when this harness strips includes.
        defines += "\n" + (GAME / "include/constants/helix_public_fixture.h").read_text()
        harness = harness.replace("/* DEFINES */", defines)
        harness = harness.replace("#include <assert.h>", "#include <assert.h>\n#include <stdarg.h>")
        harness = harness.replace("u8 dynamaxLevel,teraType;", "u8 dynamaxLevel,teraType; u8 nickname[11];")
        getter_start = harness.index("static u32 GetBoxMonData(")
        getter_end = harness.index("static u32 GetMonData(", getter_start)
        harness = harness[:getter_start] + r'''
static u32 GetBoxMonData(struct BoxPokemon *mon, u32 field, ...)
{
    if (mon->corrupt) { mon->bad = true; mon->egg = true; }
    if (field == MON_DATA_NICKNAME)
    {
        va_list args;
        va_start(args, field);
        strcpy((char *)va_arg(args, u8 *), (const char *)mon->nickname);
        va_end(args);
        return 0;
    }
    switch (field)
    {
    case MON_DATA_SPECIES: return mon->species;
    case MON_DATA_IS_EGG: return mon->egg;
    case MON_DATA_SANITY_IS_BAD_EGG: return mon->bad;
    case MON_DATA_DYNAMAX_LEVEL: return mon->dynamaxLevel;
    case MON_DATA_TERA_TYPE: return mon->teraType;
    default: assert(false); return 0;
    }
}
''' + harness[getter_end:]
        harness += r'''
// The fixture admits a founder; subsequent signal reads must not stamp again.
static u32 birthCalls;
static void RecordMonBirthDate(struct Pokemon *mon) { assert(mon != NULL); birthCalls++; }
static struct { u16 language; } gHelixSettingsView;
static u8 gStringVar4[1000];
static void StringExpandPlaceholders(u8 *out, const u8 *text)
{
    u32 length = 0;
    while (*text && *text != '$')
    {
        if (!strncmp((const char *)text, "{STR_VAR_1}", 11))
        {
            const u8 *value = gStringVar1;
            text += 11;
            while (*value) { assert(length < 999); out[length++] = *value++; }
        }
        else { assert(length < 999); out[length++] = *text++; }
    }
    out[length] = EOS;
}
'''
        harness += crc + genesis + signal
        harness += (ROOT / "tests/rom_helix_signal_cases.c").read_text()
        if not enabled:
            harness = harness.replace("#define HELIX_GENESIS_ENABLED 1", "#define HELIX_GENESIS_ENABLED 0")
        return harness

    def test_real_native_founder_readiness_and_pages_are_read_only(self):
        self.compile_run(self.native_source())

    def test_disabled_build_preserves_save_and_uses_legacy_route(self):
        self.compile_run(self.native_source(enabled=False))

    def test_real_rom_text_preprocessor_preserves_signal_tables(self):
        preproc = GAME / "tools/preproc/preproc"
        if not preproc.is_file():
            self.skipTest("Build Emerald's preproc tool to verify ROM text conversion")
        source = (GAME / "src/helix_signal.c").read_text()
        tables = source[source.index("#define SIGNAL_PAIR"):source.index("u16 HelixSignalInspect")]
        scripts = (GAME / "data/maps/LittlerootTown/scripts.inc").read_text()
        labels = re.findall(r'HelixSignal_Text_\w+:\s*\.string "((?:[^"\\]|\\.)*)"', scripts)
        self.assertEqual(len(labels), 20)
        tables += "\nstatic const u8 *const menuText[] = {\n" + ",\n".join(
            f'COMPOUND_STRING("{label}")' for label in labels) + "\n};\n"
        cpp = subprocess.run([shutil.which("clang"), "-E", "-P", "-x", "c", "-"],
                             input="typedef unsigned char u8;\n" + tables,
                             text=True, capture_output=True, timeout=10)
        self.assertEqual(cpp.returncode, 0, cpp.stderr)
        encoded = subprocess.run([str(preproc), "-i", "helix_signal.c", str(GAME / "charmap.txt")],
                                 input=cpp.stdout, text=True, capture_output=True, timeout=10)
        self.assertEqual(encoded.returncode, 0, encoded.stderr)
        converted = re.sub(r'__attribute__\(\(section\("(?:\\.|[^"\\])*"\)\)\)', "", encoded.stdout)
        self.compile_run(converted + "\nint main(void) { return 0; }\n")

    def test_all_signal_copy_and_menus_fit_real_gba_normal_font(self):
        font = (GAME / "src/fonts.c").read_text()
        widths = [int(n) for n in re.findall(r"\d+", re.search(
            r"gFontNormalLatinGlyphWidths\[\] = \{(.*?)\};", font, re.S).group(1))]
        apply_native_latin_width_remap(widths)
        charmap = {}
        for line in (GAME / "charmap.txt").read_text().splitlines():
            match = re.match(r"'(.+)'\s*=\s*([0-9A-F]{2})\b", line)
            if match:
                charmap[match.group(1).replace(r"\'", "'")] = int(match.group(2), 16)
        widest = max((c for c in charmap if len(c) == 1), key=lambda c: widths[charmap[c]])
        source = (GAME / "src/helix_signal.c").read_text()
        tables = source[source.index("#define SIGNAL_PAIR"):source.index("u16 HelixSignalInspect")]
        strings = re.findall(r'"((?:[^"\\]|\\.)*)"', tables)
        self.assertGreaterEqual(len(strings), 28)
        for text in strings:
            text = text.replace("{STR_VAR_1}", widest * 10)
            for line in re.split(r"\\[npl]|\$", text):
                if not line:
                    continue
                self.assertFalse(set(line) - charmap.keys(), line)
                self.assertLessEqual(sum(widths[charmap[c]] for c in line), 208, line)
        scripts = (GAME / "data/maps/LittlerootTown/scripts.inc").read_text()
        labels = dict(re.findall(r'(HelixSignal_Text_\w+):\s*\.string "(.*?)\$"', scripts))
        self.assertEqual(len(labels), 20)
        used = set()
        for menu in re.findall(r"^\s*dynmultichoice.*HelixSignal_Text_.*$", scripts, re.M):
            names = re.findall(r"HelixSignal_Text_\w+", menu)
            self.assertEqual(len(names), 3)
            used.update(names)
        self.assertEqual(used, set(labels))
        for label in labels.values():
            self.assertFalse(set(label) - charmap.keys(), label)
            self.assertLessEqual(8 + sum(widths[charmap[c]] for c in label), 208, label)

    def run_signal_script(self, entry, *, state=1, motivation=1, choices=(), ready=(1,), language=0):
        """Execute the authored event branches; do not simulate native identity.

        The independent production-C cases above establish native readiness.
        Here its results and player choices drive the actual script instructions,
        allowing cancellation and last-moment failure to reach the real writes.
        """
        source = (GAME / "data/maps/LittlerootTown/scripts.inc").read_text()
        source = source[source.index("HelixSignal_Ivo::"):source.index("HelixSignal_Text_DiscoverEN:")]
        instructions, labels = [], {}
        for raw in source.splitlines():
            line = raw.split("@", 1)[0].strip()
            if not line:
                continue
            if line.endswith(":"):
                labels[line.rstrip(":")] = len(instructions)
            else:
                instructions.append(line)
        constants = {"NO": 0, "YES": 1, "MULTI_B_PRESSED": 127}
        definitions = "\n".join((GAME / "include/constants" / name).read_text()
                                for name in ("ai_bridge.h", "aurora_investigation.h"))
        for name, value in re.findall(r"^#define (SIGNAL_[A-Z_]+|AURORA_QUEST_[A-Z_]+)\s+(\d+)\b",
                                      definitions, re.M):
            constants[name] = int(value)
        values = {"VAR_SIGNAL_QUEST_STATE": state, "VAR_SIGNAL_MOTIVATION": motivation,
                  "VAR_AURORA_INVESTIGATION": 0}
        choices = iter(choices)
        ready = iter(ready)
        last_ready = 1
        pages, writes, stack = [], [], []
        pc = labels[entry]

        def value(token):
            if token.startswith("VAR_"):
                return values.get(token, 0)
            return constants[token] if token in constants else int(token, 0)

        for _ in range(1000):
            line = instructions[pc]
            pc += 1
            command, _, tail = line.partition(" ")
            args = [part.strip() for part in tail.split(",")]
            target = None
            if command == "setvar" or command == "copyvar":
                values[args[0]] = value(args[1])
                if args[0] == "VAR_SIGNAL_QUEST_STATE":
                    writes.append(values[args[0]])
            elif command == "addvar":
                values[args[0]] += value(args[1])
            elif command == "special":
                if tail == "GetHelixLabLanguage":
                    values["VAR_RESULT"] = language == 1
                elif tail == "GetHelixSignalReady":
                    last_ready = next(ready, last_ready)
                    values["VAR_RESULT"] = last_ready
                elif tail == "BufferHelixSignalPage":
                    pages.append(values["VAR_0x8004"])
                    values["VAR_RESULT"] = last_ready
                else:
                    self.fail(f"Unexpected field special: {tail}")
            elif command == "dynmultichoice" or (command == "msgbox" and args[-1] == "MSGBOX_YESNO"):
                values["VAR_RESULT"] = next(choices)
            elif command.startswith("goto_if_"):
                left, right = value(args[0]), value(args[1])
                condition = {"goto_if_eq": left == right, "goto_if_ne": left != right,
                             "goto_if_ge": left >= right}[command]
                if condition:
                    target = args[2]
            elif command == "goto":
                target = tail
            elif command == "call":
                stack.append(pc)
                target = tail
            elif command == "return":
                pc = stack.pop()
            elif command == "end":
                return values, pages, writes, None
            else:
                self.assertIn(command, {"msgbox", "closemessage", "showmonpic", "hidemonpic",
                                       "playse", "delay", "release", "hideobjectat", "showobjectat"})
            if target:
                if target not in labels:
                    return values, pages, writes, target
                pc = labels[target]
        self.fail("Field event failed to release after bounded test inputs")

    def test_cancel_wrong_rhythm_failure_and_retry_leave_progress_untouched(self):
        for language in (0, 1, 2):
            for choices in ((127,), (2,), (0, 127), (1, 127), (1, 2), (1, 0, 127), (1, 1, 0, 127)):
                with self.subTest(language=language, choices=choices):
                    values, _, writes, exit_to = self.run_signal_script(
                        "HelixSignal_Beacon", choices=choices, language=language)
                    self.assertEqual(values["VAR_SIGNAL_QUEST_STATE"], 1)
                    self.assertEqual(values["VAR_SIGNAL_MOTIVATION"], 1)
                    self.assertEqual(writes, [])
                    self.assertIsNone(exit_to)
                    self.assertEqual(values["VAR_0x800A"], 0)
            # Each gate must still refuse a missing, boxed, fainted, pending or
            # invalid companion even if an earlier gate was healthy.
            for unavailable in (0, 2, 3, 4, 5):
                for readiness, choices in (((unavailable,), (1,)), ((1, unavailable), (1, 1)),
                                           ((1, 1, unavailable), (1, 1, 1))):
                    values, pages, writes, _ = self.run_signal_script(
                        "HelixSignal_Beacon", choices=choices, ready=readiness, language=language)
                    self.assertEqual(values["VAR_SIGNAL_QUEST_STATE"], 1)
                    self.assertEqual(writes, [])
                    self.assertEqual(pages[-1], 12)

    def test_only_success_commits_discovery_and_ivo_commits_report(self):
        for language in (0, 1, 2):
            for choices in ((1, 1, 1), (1, 0, 1, 1, 1), (1, 1, 0, 1, 1, 1)):
                values, pages, writes, _ = self.run_signal_script(
                    "HelixSignal_Beacon", choices=choices, language=language)
                self.assertEqual(values["VAR_SIGNAL_QUEST_STATE"], 2)
                self.assertEqual(writes, [2])
                self.assertEqual(pages[-1], 8)
            values, pages, writes, _ = self.run_signal_script("HelixSignal_Ivo", state=2, language=language)
            self.assertEqual(values["VAR_SIGNAL_QUEST_STATE"], 3)
            self.assertEqual(writes, [3])
            self.assertEqual(pages, [9, 10])
            for state in (0, 2, 3):
                choices = (0, 127) if state == 3 else ()
                values, _, writes, _ = self.run_signal_script(
                    "HelixSignal_Beacon", state=state, choices=choices, language=language)
                self.assertEqual(values["VAR_SIGNAL_QUEST_STATE"], state)
                self.assertEqual(writes, [])
            values, _, writes, _ = self.run_signal_script("HelixSignal_Ivo", state=3, language=language)
            self.assertEqual(values["VAR_SIGNAL_QUEST_STATE"], 3)
            self.assertEqual(writes, [])

    def test_motivation_cancellation_and_explicit_legacy_replay(self):
        for language in (0, 1):
            for choice in (2, 127):
                values, _, writes, _ = self.run_signal_script("HelixSignal_Ivo", state=0,
                    motivation=0, choices=(choice,), language=language)
                self.assertEqual(values["VAR_SIGNAL_MOTIVATION"], 0)
                self.assertEqual(writes, [])
            for choice in (0, 1):
                values, _, writes, _ = self.run_signal_script("HelixSignal_Ivo", state=0,
                    motivation=0, choices=(choice,), language=language)
                self.assertEqual(values["VAR_SIGNAL_MOTIVATION"], choice + 1)
                self.assertEqual(writes, [1])
            values, _, writes, exit_to = self.run_signal_script("HelixSignal_Beacon", state=3,
                choices=(1,), language=language)
            self.assertEqual(exit_to, "LittlerootTown_EventScript_AuroraIndividual")
            self.assertEqual(writes, [])
            self.assertEqual(values["VAR_SIGNAL_QUEST_STATE"], 3)
        for state in (4, 255, 65535):
            for entry in ("HelixSignal_Ivo", "HelixSignal_Beacon"):
                values, pages, writes, exit_to = self.run_signal_script(entry, state=state)
                self.assertEqual(values["VAR_SIGNAL_QUEST_STATE"], state)
                self.assertEqual(pages, [12])
                self.assertEqual(writes, [])
                self.assertIsNone(exit_to)

    def test_field_slice_has_no_birth_reward_or_native_progress_mutators(self):
        scripts = (GAME / "data/maps/LittlerootTown/scripts.inc").read_text()
        source = scripts[scripts.index("HelixSignal_Ivo::"):scripts.index("HelixSignal_Text_DiscoverEN:")]
        self.assertEqual(set(re.findall(r"^\s*special (\w+)", source, re.M)),
                         {"GetHelixSignalReady", "BufferHelixSignalPage", "GetHelixLabLanguage"})
        self.assertEqual(set(re.findall(r"^\s*(?:setvar|copyvar|addvar) (VAR_\w+)", source, re.M)),
                         {"VAR_SIGNAL_QUEST_STATE", "VAR_SIGNAL_MOTIVATION", "VAR_0x8004", "VAR_0x800A"})
        self.assertNotRegex(source, r"(?im)^\s*(?:give\w+|additem|addmoney|trainerbattle\w*)\b")
        for marker in ("LittlerootTown_EventScript_Boy::", "LittlerootTown_EventScript_SignalClue::"):
            entry = scripts[scripts.index(marker):]
            authored = marker.removesuffix("::") + "_Authored:"
            if authored in entry:
                self.assertEqual(marker, "LittlerootTown_EventScript_Boy::")
                wrapper, entry = entry.split(authored, 1)
                # The optional shared conversation must terminate on every
                # accepted/cancelled/unavailable branch. Only NO enters the
                # unchanged authored signal route; no progress write is allowed.
                expected = """LittlerootTown_EventScript_Boy::
lock
faceplayer
special BufferHelixNpcConversation
msgbox gStringVar4, MSGBOX_YESNO
closemessage
goto_if_ne VAR_RESULT, YES, LittlerootTown_EventScript_Boy_UseAuthored
special RequestIvoDialogue
waitstate
goto_if_eq VAR_RESULT, 3, LittlerootTown_EventScript_Boy_SharedEnd
goto_if_eq VAR_RESULT, 1, LittlerootTown_EventScript_Boy_SharedText
special BufferHelixNpcUnavailable
LittlerootTown_EventScript_Boy_SharedText:
msgbox gStringVar4, MSGBOX_DEFAULT
LittlerootTown_EventScript_Boy_SharedEnd:
special EndAiDialogue
closemessage
releaseall
end
LittlerootTown_EventScript_Boy_UseAuthored:
releaseall"""
                self.assertEqual([line.strip() for line in wrapper.splitlines() if line.strip()],
                                 expected.splitlines())
            self.assertRegex(entry[:500], r"special GetHelixSignalRoute\s+goto_if_eq VAR_RESULT, 1, HelixSignal_\w+\s+goto_if_eq VAR_RESULT, 2, HelixSignal_Unavailable")


if __name__ == "__main__":
    unittest.main()
