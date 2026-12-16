"""Compile actual region + founder inspection under UBSan; protect old save bytes."""
from pathlib import Path
import re
import subprocess
import shutil
import unittest

from tests import test_rom_helix_signal as signal_tests

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "game"


class HelixRegionNativeTests(unittest.TestCase):
    def native_source(self):
        helper = signal_tests.HelixSignalNativeTests()
        native = helper.native_source().replace("int main(void)", "int existing_signal_main(void)")
        native = native.replace("#define HELIX_CROSS_TEST_ENABLE_UNRELEASED\n", "")
        header = "\n".join(line for line in (GAME / "include/helix_region.h").read_text().splitlines()
                           if not line.startswith("#include"))
        source = "\n".join(line for line in (GAME / "src/helix_region.c").read_text().splitlines()
                           if not line.startswith("#include")).replace(r"\p", r"\f")
        return native + "\n#define VAR_HELIX_FIELD_RESEARCH 0x40FF\n" + header + source

    def test_production_native_progression_and_immutable_companions(self):
        signal_tests.HelixSignalNativeTests().compile_run(self.native_source() + CASES)

    def test_actual_event_routes_require_each_confirmation_and_release_inputs(self):
        script = (GAME / "data/scripts/helix_region.inc").read_text()
        signal_tests.HelixSignalNativeTests().compile_run(
            self.native_source() + script_driver(script) + SCRIPT_CASES)

    def test_utility_confirmation_relocation_and_strict_save_extension(self):
        script = (GAME / "data/scripts/helix_region.inc").read_text()
        signal_tests.HelixSignalNativeTests().compile_run(
            self.native_source() + script_driver(script) + UTILITY_CASES)

    def test_care_acceptance_confirmation_relocation_and_replay(self):
        script = (GAME / "data/scripts/helix_region.inc").read_text()
        signal_tests.HelixSignalNativeTests().compile_run(
            self.native_source() + script_driver(script) + CARE_CASES)

    def test_care_regression_detects_effect_after_cancelled_confirmation(self):
        script = (GAME / "data/scripts/helix_region.inc").read_text()
        gate = "\tsetvar VAR_0x8005, 40\n\tcall HelixRegion_Ask\n\tgoto_if_ne VAR_RESULT, YES, HelixRegion_CareCancel"
        self.assertIn(gate, script)
        unsafe = script.replace(gate, "\tsetvar VAR_0x8005, 40\n\tcall HelixRegion_Ask")
        with self.assertRaisesRegex(AssertionError, "Assertion|assert"):
            signal_tests.HelixSignalNativeTests().compile_run(
                self.native_source() + script_driver(unsafe) + CARE_CASES)

    def test_event_regression_detects_recording_after_cancelled_observation(self):
        script = (GAME / "data/scripts/helix_region.inc").read_text()
        gate = "HelixRegion_RecordAsk:\n\tcall HelixRegion_Ask\n\tgoto_if_ne VAR_RESULT, YES, HelixRegion_Cancel"
        self.assertIn(gate, script)
        unsafe = script.replace(gate, "HelixRegion_RecordAsk:\n\tcall HelixRegion_Ask")
        with self.assertRaisesRegex(AssertionError, "Assertion|assert"):
            signal_tests.HelixSignalNativeTests().compile_run(
                self.native_source() + script_driver(unsafe) + SCRIPT_CASES)

    def test_text_fits_real_native_font_with_full_length_nickname(self):
        widths = [int(n) for n in re.findall(r"\d+", re.search(
            r"gFontNormalLatinGlyphWidths\[\] = \{(.*?)\};", (GAME / "src/fonts.c").read_text(), re.S)[1])]
        charmap = {}
        for line in (GAME / "charmap.txt").read_text().splitlines():
            match = re.match(r"'(.+)'\s*=\s*([0-9A-F]{2})\b", line)
            if match:
                charmap[match[1].replace(r"\'", "'")] = int(match[2], 16)
        widest = max((c for c in charmap if len(c) == 1), key=lambda c: widths[charmap[c]])
        source = (GAME / "src/helix_region.c").read_text()
        source = source[source.index("#define FIELD_PAIR"):source.index("static u16 FieldState")]
        for text in re.findall(r'"((?:[^"\\]|\\.)*)"', source):
            for line in re.split(r"\\[npl]|\$", text.replace("{STR_VAR_1}", widest * 10)):
                if line:
                    self.assertFalse(set(line) - charmap.keys(), line)
                    self.assertLessEqual(sum(widths[charmap[c]] for c in line), 208, line)
        cpp = subprocess.run([shutil.which("clang"), "-E", "-P", "-x", "c", "-"],
            input="typedef unsigned char u8;\n" + source, text=True, capture_output=True, check=True)
        encoded = subprocess.run([str(GAME / "tools/preproc/preproc"), "-i", "helix_region.c", str(GAME / "charmap.txt")],
            input=cpp.stdout, text=True, capture_output=True, check=True)
        converted = re.sub(r'__attribute__\(\(section\("(?:\\.|[^"\\])*"\)\)\)', "", encoded.stdout)
        signal_tests.HelixSignalNativeTests().compile_run(converted + "\nint main(void){return 0;}\n")

    def test_field_variable_does_not_overlap_existing_native_receipts(self):
        for name in ("aurora_combat.c", "aurora_adventure.c", "helix_genesis.c"):
            text = (GAME / "src" / name).read_text()
            for values in re.findall(r"^#define \w*VAR_IDS\s+([^\n]+)", text, re.M):
                self.assertNotIn(0x40FF, [int(x, 16) for x in re.findall(r"0x[0-9A-F]+", values)])
        self.assertNotRegex((GAME / "include/global.h").read_text(), r"helixRegion|fieldResearch")
        script = (GAME / "data/scripts/helix_region.inc").read_text()
        self.assertNotRegex(script, r"(?m)^\s*(?:give\w+|additem|addmoney|trainerbattle\w*|setflag)\b")
        self.assertNotRegex(script, r"(?m)^\s*(?:setvar|addvar|copyvar) VAR_(?!0x800[4567])")
        self.assertEqual(re.findall(r"(?m)^\s*setvar VAR_0x8007, (\d+)$", script), ["1", "2", "3"])
        self.assertNotIn("AdmitHelix", script)


CASES = r'''
static void FieldAction(u16 action, u16 expected)
{
    struct SignalSnapshot before;
    TakeSignalSnapshot(&before);
    gSpecialVar_0x8006 = action;
    CommitHelixRegionAction();
    assert(gSpecialVar_Result == expected);
    if (expected == 1) before.save.vars[255] = save1.vars[255];
    AssertSignalSnapshot(&before);
}
static void FieldReads(void)
{
    struct SignalSnapshot before;
    TakeSignalSnapshot(&before);
    for (u16 language = 0; language < 3; language++)
    {
        gHelixSettingsView.language = language;
        for (u16 page = 0; page < ARRAY_COUNT(sFieldPages) + 2; page++)
        {
            gSpecialVar_0x8005 = page;
            BufferHelixRegionText();
            AssertSignalSnapshot(&before);
        }
    }
}
int main(void)
{
    struct SignalSnapshot before;
    for (u16 recipe = 1; recipe <= 2; recipe++)
    {
        PrepareSignalFounder(recipe);
        FieldReads();
        FieldAction(1, 0); // IVO must already have heard the result.
        VarSet(VAR_SIGNAL_QUEST_STATE, SIGNAL_QUEST_REPORTED);
        GetHelixRegionState(); assert(gSpecialVar_Result == 0);
        FieldAction(2, 0); FieldAction(3, 0); FieldAction(4, 0);
        FieldReads(); // Preview/cancellation has no write.
        FieldAction(1, 1); assert(VarGet(VAR_HELIX_FIELD_RESEARCH) == 0x5201);
        FieldAction(1, 2); FieldAction(0, 0); FieldAction(65535, 0);
        FieldAction(4, 0); // Cannot skip observations.
        gParties[0][0].hp = 0;
        FieldAction(2, 0); FieldReads();
        gParties[0][0].hp = 20;
        storage[0][0] = gParties[0][0].box;
        memset(&gParties[0][0], 0, sizeof(gParties[0][0]));
        FieldAction(2, 0); FieldReads(); // Boxed parent cannot work remotely.
        gParties[0][0].box = storage[0][0]; gParties[0][0].hp = 20;
        memset(storage, 0, sizeof(storage));
        FieldAction(recipe == 1 ? 2 : 3, 1);
        assert(FieldState() == (recipe == 1 ? 3 : 5));
        FieldAction(recipe == 1 ? 2 : 3, 2); FieldAction(4, 0);
        FieldAction(recipe == 1 ? 3 : 2, 1); assert(FieldState() == 7);
        FieldReads(); // Wrong comparison and final cancellation preserve notes.
        FieldAction(4, 1); assert(FieldState() == 15);
        TakeSignalSnapshot(&before);
        for (u16 action = 1; action <= 4; action++) FieldAction(action, 2);
        FieldReads(); AssertSignalSnapshot(&before);
        GetHelixCrossState(); assert(gSpecialVar_Result == 9);
        AdmitHelixCross(); assert(gSpecialVar_Result == 9);
        AssertSignalSnapshot(&before);
        for (u16 bad = 0x5200; bad < 0x5211; bad++)
        {
            if (bad == 0x5201 || bad == 0x5203 || bad == 0x5205 || bad == 0x5207 || bad == 0x520F) continue;
            VarSet(VAR_HELIX_FIELD_RESEARCH, bad);
            assert(FieldState() == 0xFFFF);
            FieldAction(1, 0); FieldAction(2, 0); FieldAction(4, 0); FieldReads();
        }
    }
    return 0;
}
'''


def script_driver(source, *, quest=False):
    """Translate only the real event control flow; all progression calls stay C.

    The adapter supplies native yes/no values and records display/warp effects.
    It refuses unknown commands, so a new action cannot silently bypass coverage.
    """
    # New optional menus preserve default option0 for these older scenarios.
    # Quest-specific tests opt into actual C calls and explicit menu inputs.
    if "HelixQuest_GuideTask:" not in source:
        source += "\n" + (GAME / "data/scripts/helix_quest.inc").read_text()
    commands, labels = [], {}
    for raw in source.splitlines():
        line = raw.split("@", 1)[0].strip()
        if not line:
            continue
        if line.endswith(":"):
            labels[line.rstrip(":")] = len(commands)
        else:
            op, _, args = line.partition(" ")
            commands.append((op, [v.strip() for v in args.split(",")]))
    variables = {"VAR_RESULT": "gSpecialVar_Result", "YES": "1"}
    variables.update({f"VAR_0x800{i}": f"gSpecialVar_0x800{i}" for i in (4, 5, 6, 7, 8, 9)})
    variables["VAR_0x800A"] = "gSpecialVar_0x800A" if quest else "fieldQuestUnavailable"
    def value(text):
        if text in variables:
            return variables[text]
        if text.isdigit():
            return text
        raise AssertionError("Unsupported event value: " + text)
    cases = []
    for index, (op, args) in enumerate(commands):
        next_pc = index + 1
        if op in ("lock", "lockall"):
            body = "fieldLocked = true;"
        elif op in ("release", "releaseall"):
            body = "fieldLocked = false;"
        elif op in ("faceplayer", "closemessage", "waitstate"):
            body = ""
        elif op == "setvar":
            body = f"{value(args[0])} = {value(args[1])};"
        elif op == "setmetatile":
            assert args in (["8", "8", "3", "TRUE"], ["6", "21", "3", "TRUE"],
                            ["8", "8", "5", "TRUE"], ["6", "21", "5", "TRUE"])
            body = f"fieldTiles[{0 if args[0] == '8' else 1}] = {args[2]};"
        elif op == "goto":
            body = f"pc = {labels[args[0]]}; continue;"
        elif op in ("goto_if_eq", "goto_if_ne"):
            comparison = "==" if op.endswith("eq") else "!="
            body = f"if ({value(args[0])} {comparison} {value(args[1])}) {{ pc = {labels[args[2]]}; continue; }}"
        elif op == "call":
            body = f"assert(depth < 8); stack[depth++] = {next_pc}; pc = {labels[args[0]]}; continue;"
        elif op == "return":
            body = "assert(depth); pc = stack[--depth]; continue;"
        elif op == "end":
            body = "assert(!depth && !fieldLocked && !fieldPortrait); return;"
        elif op == "showmonpic":
            body = f"assert({value(args[0])} == SPECIES_HELIX_FOUNDER_ONE || {value(args[0])} == SPECIES_HELIX_FOUNDER_TWO); fieldPortrait = true; fieldPortraitCount++;"
        elif op == "hidemonpic":
            body = "assert(fieldPortrait); fieldPortrait = false;"
        elif op == "warp":
            assert args in (["MAP_HELIX_FIELD_VILLAGE", "15", "24"], ["MAP_OLDALE_TOWN", "12", "12"])
            body = f"fieldWarp = {1 if args[0] == 'MAP_HELIX_FIELD_VILLAGE' else 2};"
        elif op == "msgbox":
            assert args[0] == "gStringVar4" and args[1] in ("MSGBOX_DEFAULT", "MSGBOX_YESNO")
            body = "assert(fieldAnswerRead < fieldAnswerCount); gSpecialVar_Result = fieldAnswers[fieldAnswerRead++];" if args[1] == "MSGBOX_YESNO" else ""
        elif op == "special":
            special = args[0]
            quest_specials = {"GetHelixQuestState", "GetHelixQuestLocation", "CommitHelixQuestAction", "BufferHelixQuestText", "ShowHelixQuestMenu", "ClearHelixQuestPreview"}
            assert special in {"CheckHelixRegionCompanion", "GetHelixRegionState", "GetHelixUtilityState", "GetHelixCareState", "CommitHelixRegionAction", "BufferHelixRegionText", "BufferHelixLabPage", "HealPlayerParty", "DrawWholeMapView"} | quest_specials
            if special in quest_specials:
                if not quest:
                    body = "gSpecialVar_Result = 0;" if special in {"ShowHelixQuestMenu", "GetHelixQuestLocation"} else ""
                elif special == "CommitHelixQuestAction":
                    body = "{u16 previous = QuestRaw(); CommitHelixQuestAction(); fieldQuestCommits++; if (QuestRaw() != previous) fieldQuestEffects++;}"
                else:
                    body = special + "();"
                    if special == "ShowHelixQuestMenu":
                        body += " assert(fieldAnswerRead < fieldAnswerCount); gSpecialVar_Result = fieldAnswers[fieldAnswerRead++]; assert(gSpecialVar_Result == 127 || gSpecialVar_Result < testMenuSize); fieldQuestMenus++;"
                    elif special == "BufferHelixQuestText":
                        body += " assert(gSpecialVar_0x8005 < ARRAY_COUNT(fieldQuestPages)); fieldQuestPages[gSpecialVar_0x8005]++;"
            elif special == "BufferHelixLabPage":
                # Existing lab text has its own production test; care's durable
                # effect is the same ordinary HealPlayerParty used by the ROM.
                body = "assert(gSpecialVar_0x8004 == 4 || gSpecialVar_0x8004 == 5); gSpecialVar_Result = HELIX_INSPECT_PARTY;"
            elif special == "DrawWholeMapView":
                body = "fieldRedraws++;"
            else:
                body = special + "();"
                if special == "BufferHelixRegionText":
                    body += " assert(gSpecialVar_0x8005 < ARRAY_COUNT(fieldPages)); fieldPages[gSpecialVar_0x8005]++;"
                if special == "CommitHelixRegionAction":
                    body += " fieldCommits++;"
                if special == "HealPlayerParty":
                    body += " fieldHeals++;"
        else:
            raise AssertionError("Unsupported event command: " + op)
        cases.append(f"case {index}: {body} pc = {next_pc}; break;")
    entry_defines = "\n".join(f"#define FIELD_ENTRY_{label.removeprefix('HelixRegion_EventScript_').upper()} {pc}"
                              for label, pc in labels.items() if label.startswith("HelixRegion_EventScript_"))
    return "\n" + entry_defines + r'''
static bool fieldLocked, fieldPortrait;
static u16 fieldAnswers[8], fieldAnswerCount, fieldAnswerRead;
static u16 fieldWarp, fieldHeals, fieldCommits, fieldPortraitCount, fieldPages[47], fieldTiles[2], fieldRedraws;
static u16 fieldQuestUnavailable, fieldQuestCommits, fieldQuestEffects, fieldQuestMenus, fieldQuestPages[30];
static void ExecuteFieldScript(u16 pc, const u16 *answers, u16 count)
{
    u16 stack[8], depth = 0;
    assert(count <= 8);
    memset(fieldAnswers, 0, sizeof(fieldAnswers));
    if (count) memcpy(fieldAnswers, answers, count * sizeof(*answers));
    fieldAnswerCount = count; fieldAnswerRead = 0;
    fieldWarp = fieldHeals = fieldCommits = fieldPortraitCount = 0;
    fieldRedraws = 0;
    fieldQuestCommits = fieldQuestEffects = fieldQuestMenus = 0;
    fieldLocked = fieldPortrait = false;
    memset(fieldPages, 0, sizeof(fieldPages));
    memset(fieldQuestPages, 0, sizeof(fieldQuestPages));
    for (u16 steps = 0; steps < 500; steps++)
    {
        switch (pc)
        {
''' + "\n".join(cases) + r'''
        default: assert(false);
        }
    }
    assert(false); // Every public interaction must terminate and release input.
}
'''


SCRIPT_CASES = r'''
static void RunField(u16 entry, const u16 *answers, u16 count, u16 expectedState)
{
    struct SignalSnapshot before;
    TakeSignalSnapshot(&before);
    ExecuteFieldScript(entry, answers, count);
    assert(FieldState() == expectedState && fieldAnswerRead == count);
    before.save.vars[255] = save1.vars[255];
    AssertSignalSnapshot(&before);
}
int main(void)
{
    const u16 yes[] = {1}, twice[] = {1, 1};
    for (u16 recipe = 1; recipe <= 2; recipe++)
    for (u16 language = 0; language <= 1; language++)
    {
        PrepareSignalFounder(recipe); gHelixSettingsView.language = language;
        RunField(FIELD_ENTRY_RESEARCHER, NULL, 0, 0);
        assert(fieldPages[15] && !fieldCommits);
        VarSet(VAR_SIGNAL_QUEST_STATE, SIGNAL_QUEST_REPORTED);
        for (u16 cancel = 0; cancel <= 127; cancel += 127)
        {
            u16 no[] = {cancel};
            RunField(FIELD_ENTRY_GUIDE, no, 1, 0); assert(!fieldWarp);
            RunField(FIELD_ENTRY_RETURN, no, 1, 0); assert(!fieldWarp);
            RunField(FIELD_ENTRY_RESEARCHER, no, 1, 0); assert(!fieldCommits);
            RunField(FIELD_ENTRY_CARE, no, 1, 0); assert(!fieldHeals);
        }
        RunField(FIELD_ENTRY_GUIDE, yes, 1, 0); assert(fieldWarp == 1);
        RunField(FIELD_ENTRY_RETURN, yes, 1, 0); assert(fieldWarp == 2);
        RunField(FIELD_ENTRY_SHELTER, NULL, 0, 0); assert(fieldPages[20] && !fieldCommits);
        RunField(FIELD_ENTRY_EXPOSURE, NULL, 0, 0); assert(fieldPages[20] && !fieldCommits);
        RunField(FIELD_ENTRY_RESEARCHER, yes, 1, 1); assert(fieldCommits == 1 && fieldPages[22]);
        RunField(FIELD_ENTRY_RESEARCHER, NULL, 0, 1); assert(fieldPages[3] && !fieldCommits);
        for (u16 site = 0; site < 2; site++)
        {
            u16 entry = (recipe == 1 ? site == 0 : site == 1) ? FIELD_ENTRY_SHELTER : FIELD_ENTRY_EXPOSURE;
            u16 state = FieldState();
            for (u16 cancel = 0; cancel <= 127; cancel += 127)
            {
                u16 no[] = {cancel}, previewOnly[] = {1, cancel};
                RunField(entry, no, 1, state); assert(!fieldCommits && !fieldPortraitCount);
                RunField(entry, previewOnly, 2, state); assert(!fieldCommits && fieldPortraitCount == 1);
            }
            RunField(entry, twice, 2, state | (entry == FIELD_ENTRY_SHELTER ? 2 : 4));
            assert(fieldCommits == 1 && fieldPortraitCount == 1 && fieldPages[9]);
            RunField(entry, NULL, 0, FieldState()); assert(!fieldCommits && !fieldPortraitCount && fieldPages[21]);
        }
        assert(FieldState() == 7);
        for (u16 cancel = 0; cancel <= 127; cancel += 127)
        {
            u16 no[] = {cancel}, noGuide[] = {1, cancel};
            RunField(FIELD_ENTRY_RESEARCHER, no, 1, 7); assert(!fieldCommits && fieldPages[11]);
            RunField(FIELD_ENTRY_RESEARCHER, noGuide, 2, 7); assert(!fieldCommits && fieldPages[14]);
        }
        RunField(FIELD_ENTRY_RESEARCHER, twice, 2, 15); assert(fieldCommits == 1 && fieldPages[13]);
        RunField(FIELD_ENTRY_RESEARCHER, NULL, 0, 15); assert(!fieldCommits && fieldPages[13]);
        RunField(FIELD_ENTRY_SHELTER, NULL, 0, 15); assert(!fieldCommits && fieldPages[21]);
        RunField(FIELD_ENTRY_EXPOSURE, NULL, 0, 15); assert(!fieldCommits && fieldPages[21]);
        const u16 decline[] = {0};
        RunField(FIELD_ENTRY_VILLAGER, decline, 1, 15); assert(fieldPages[23] && !fieldCommits);
        RunField(FIELD_ENTRY_SIGN, NULL, 0, 15); assert(fieldPages[17]);
        // The care branch changes HP through the ordinary native helper only.
        struct SignalSnapshot before;
        gParties[0][0].hp = 1; TakeSignalSnapshot(&before);
        ExecuteFieldScript(FIELD_ENTRY_CARE, yes, 1);
        assert(fieldHeals == 1 && fieldAnswerRead == 1 && gParties[0][0].hp == 25);
        before.parties[0][0].hp = 25; AssertSignalSnapshot(&before);
        GetHelixCrossState(); assert(gSpecialVar_Result == 9);
        AdmitHelixCross(); assert(gSpecialVar_Result == 9);
        AssertSignalSnapshot(&before);
    }
    return 0;
}
'''

UTILITY_CASES = r'''
static void UtilityEvent(u16 entry, const u16 *answers, u16 count, u16 raw)
{
    struct SignalSnapshot before;
    TakeSignalSnapshot(&before);
    ExecuteFieldScript(entry, answers, count);
    assert(VarGet(VAR_HELIX_FIELD_RESEARCH) == raw);
    assert(fieldAnswerRead == count);
    before.save.vars[255] = save1.vars[255];
    AssertSignalSnapshot(&before);
}
int main(void)
{
    const u16 yes[] = {1}, twice[] = {1,1};
    for (u16 recipe = 1; recipe <= 2; recipe++)
    for (u16 language = 0; language <= 1; language++)
    {
        PrepareSignalFounder(recipe); gHelixSettingsView.language = language;
        VarSet(VAR_SIGNAL_QUEST_STATE, SIGNAL_QUEST_REPORTED);
        struct SignalSnapshot invalidBefore; TakeSignalSnapshot(&invalidBefore);
        for (u32 raw = 0; raw <= 65535; raw++)
        {
            VarSet(VAR_HELIX_FIELD_RESEARCH, raw);
            bool legal = raw == 0 || raw == 0x5201 || raw == 0x5203 || raw == 0x5205
                      || raw == 0x5207 || raw == 0x520F || raw == 0x521F || raw == 0x523F || raw == 0x525F
                      || raw == 0x527F || raw == 0x529F || raw == 0x52BF || raw == 0x52DF;
            assert((FieldState() != 0xFFFF) == legal);
            GetHelixRegionState();
            assert((gHelixRegionView.care != 0xFFFF) == legal);
            if (!legal && recipe == 1 && language == 0)
            {
                for (u16 action = 8; action <= 9; action++)
                {
                    gSpecialVar_0x8006 = action; CommitHelixRegionAction();
                    assert(gSpecialVar_Result == 0 && VarGet(VAR_HELIX_FIELD_RESEARCH) == raw);
                }
            }
        }
        invalidBefore.save.vars[255] = save1.vars[255];
        AssertSignalSnapshot(&invalidBefore);
        for (u16 raw = 0; raw <= 7; raw++)
        {
            VarSet(VAR_HELIX_FIELD_RESEARCH, raw == 0 ? 0 : 0x5200 | raw);
            struct SignalSnapshot before; TakeSignalSnapshot(&before);
            for (u16 action = 5; action <= 7; action++)
            { gSpecialVar_0x8006 = action; CommitHelixRegionAction(); assert(gSpecialVar_Result == 0); }
            AssertSignalSnapshot(&before);
        }
        VarSet(VAR_HELIX_FIELD_RESEARCH, 0x520F);
        UtilityEvent(FIELD_ENTRY_UTILITYWALL, NULL, 0, 0x520F); assert(fieldPages[36]);
        for (u16 cancel = 0; cancel <= 127; cancel += 127)
        {
            u16 no[] = {cancel};
            UtilityEvent(FIELD_ENTRY_VILLAGER, no, 1, 0x520F); assert(!fieldCommits);
        }
        UtilityEvent(FIELD_ENTRY_VILLAGER, yes, 1, 0x521F); assert(fieldCommits == 1);
        UtilityEvent(FIELD_ENTRY_VILLAGER, NULL, 0, 0x521F); assert(!fieldCommits);
        u16 stages[] = {FIELD_ENTRY_UTILITYWALL, FIELD_ENTRY_UTILITYREEDS, FIELD_ENTRY_UTILITYWALL};
        for (u16 stage = 0; stage < 3; stage++)
        {
            u16 raw = VarGet(VAR_HELIX_FIELD_RESEARCH), entry = stages[stage];
            for (u16 cancel = 0; cancel <= 127; cancel += 127)
            {
                u16 no[] = {cancel}, preview[] = {1,cancel};
                UtilityEvent(entry, no, 1, raw); assert(!fieldCommits && !fieldRedraws);
                UtilityEvent(entry, preview, 2, raw);
                assert(!fieldCommits && !fieldRedraws && fieldPortraitCount == 1);
            }
            gParties[0][0].hp = 0;
            UtilityEvent(entry, NULL, 0, raw); assert(fieldPages[15] && !fieldCommits);
            gParties[0][0].hp = 20;
            storage[0][0] = gParties[0][0].box;
            memset(&gParties[0][0], 0, sizeof(gParties[0][0]));
            UtilityEvent(entry, NULL, 0, raw); assert(fieldPages[15] && !fieldCommits);
            gParties[0][0].box = storage[0][0]; gParties[0][0].hp = 20;
            memset(storage, 0, sizeof(storage));
            raw = entry == FIELD_ENTRY_UTILITYWALL ? 0x523F : 0x525F;
            UtilityEvent(entry, twice, 2, raw);
            assert(fieldCommits == 1 && fieldRedraws == 1 && fieldPortraitCount == 1);
            assert(fieldTiles[0] == (raw == 0x523F ? 5 : 3));
            assert(fieldTiles[1] == (raw == 0x525F ? 5 : 3));
            UtilityEvent(entry, NULL, 0, raw); assert(!fieldCommits && fieldPages[46]);
            const u16 noCare[] = {0};
            UtilityEvent(FIELD_ENTRY_VILLAGER, noCare, 1, raw); assert(!fieldCommits && fieldPages[37] && fieldPages[42]);
            UtilityEvent(FIELD_ENTRY_RESEARCHER, NULL, 0, raw); assert(!fieldCommits && fieldPages[13]);
            struct SignalSnapshot before; TakeSignalSnapshot(&before);
            for (u16 action = 1; action <= 5; action++)
            { gSpecialVar_0x8006 = action; CommitHelixRegionAction(); assert(gSpecialVar_Result == 2); }
            GetHelixCrossState(); assert(gSpecialVar_Result == 9);
            AdmitHelixCross(); assert(gSpecialVar_Result == 9);
            AssertSignalSnapshot(&before);
        }
    }
    return 0;
}
'''


CARE_CASES = r'''
static void CareEvent(u16 entry, const u16 *answers, u16 count, u16 raw, u16 care)
{
    struct SignalSnapshot before;
    TakeSignalSnapshot(&before);
    ExecuteFieldScript(entry, answers, count);
    assert(VarGet(VAR_HELIX_FIELD_RESEARCH) == raw && fieldAnswerRead == count);
    GetHelixCareState(); assert(gSpecialVar_Result == care);
    before.save.vars[255] = save1.vars[255];
    AssertSignalSnapshot(&before);
    assert(!fieldHeals);
}
static void CareAction(u16 action, u16 expected, u16 raw)
{
    struct SignalSnapshot before; TakeSignalSnapshot(&before);
    gSpecialVar_0x8006 = action; CommitHelixRegionAction();
    assert(gSpecialVar_Result == expected && VarGet(VAR_HELIX_FIELD_RESEARCH) == raw);
    before.save.vars[255] = save1.vars[255]; AssertSignalSnapshot(&before);
}
int main(void)
{
    const u16 yes[] = {1}, twice[] = {1, 1};
    const u16 words[3][2] = {{0x523F, 0x525F}, {0x527F, 0x529F}, {0x52BF, 0x52DF}};
    const u16 entries[] = {FIELD_ENTRY_UTILITYWALL, FIELD_ENTRY_UTILITYREEDS};
    const u16 descriptor[] = {1, 0x527F, 0x529F, 0x52BF, 0x52DF, 8, 9};
    assert(sizeof(gHelixRegionView) == 14 && offsetof(struct HelixRegionView, care) == 12);
    assert(!memcmp(gHelixCareDescriptor, descriptor, sizeof(descriptor)));
    for (u16 recipe = 1; recipe <= 2; recipe++)
    for (u16 language = 0; language <= 1; language++)
    {
        PrepareSignalFounder(recipe); gHelixSettingsView.language = language;
        // No IVO report, guide or installation can be manufactured by care.
        CareAction(8, 0, 0); CareAction(9, 0, 0);
        VarSet(VAR_SIGNAL_QUEST_STATE, SIGNAL_QUEST_REPORTED);
        const u16 prior[] = {0, 0x5201, 0x5203, 0x5205, 0x5207, 0x520F, 0x521F};
        for (u16 i = 0; i < ARRAY_COUNT(prior); i++)
        {
            VarSet(VAR_HELIX_FIELD_RESEARCH, prior[i]);
            CareAction(8, 0, prior[i]); CareAction(9, 0, prior[i]);
        }
        for (u16 originalSite = 0; originalSite < 2; originalSite++)
        {
            u16 site = originalSite, raw = words[0][site], entry = entries[site];
            VarSet(VAR_HELIX_FIELD_RESEARCH, raw);
            CareEvent(entry, NULL, 0, raw, 0);
            assert(fieldPages[46] && !fieldCommits && !fieldPortraitCount);
            CareAction(9, 0, raw);
            for (u16 cancel = 0; cancel <= 127; cancel += 127)
            {
                const u16 no[] = {cancel};
                CareEvent(FIELD_ENTRY_VILLAGER, no, 1, raw, 0);
                assert(fieldPages[37] && fieldPages[42] && !fieldCommits);
            }
            raw = words[1][site];
            CareEvent(FIELD_ENTRY_VILLAGER, yes, 1, raw, 1);
            assert(fieldPages[37] && fieldPages[38] && fieldCommits == 1);
            CareAction(8, 2, raw);
            CareEvent(FIELD_ENTRY_VILLAGER, NULL, 0, raw, 1);
            assert(fieldPages[38] && !fieldCommits);
            for (u16 cancel = 0; cancel <= 127; cancel += 127)
            {
                const u16 no[] = {cancel}, preview[] = {1, cancel};
                CareEvent(entry, no, 1, raw, 1);
                assert(fieldPages[45] && fieldPages[42] && !fieldPages[39] && !fieldCommits && !fieldPortraitCount);
                CareEvent(entry, preview, 2, raw, 1);
                assert(fieldPages[39] && fieldPages[40] && fieldPages[42] && fieldPortraitCount == 1 && !fieldCommits);
                // A cancelled relocation also preserves accepted care.
                CareEvent(entries[1 - site], no, 1, raw, 1);
                assert(!fieldCommits && !fieldRedraws);
                CareEvent(entries[1 - site], preview, 2, raw, 1);
                assert(!fieldCommits && !fieldRedraws);
            }
            // The bench may move while waiting; its accepted task follows it.
            site = 1 - site; entry = entries[site]; raw = words[1][site];
            CareEvent(entry, twice, 2, raw, 1);
            assert(fieldCommits == 1 && fieldRedraws == 1 && !fieldPages[41]);
            assert(fieldTiles[site] == 5 && fieldTiles[1 - site] == 3);
            CareEvent(FIELD_ENTRY_RESEARCHER, NULL, 0, raw, 1);
            assert(fieldPages[13] && !fieldCommits);
            // A fainted, boxed, missing or duplicate founder cannot water.
            struct Pokemon founder = gParties[0][0];
            gParties[0][0].hp = 0;
            CareEvent(entry, NULL, 0, raw, 1); assert(fieldPages[15] && !fieldCommits);
            CareAction(9, 0, raw);
            gParties[0][0] = founder;
            storage[0][0] = founder.box; memset(&gParties[0][0], 0, sizeof(gParties[0][0]));
            CareEvent(entry, NULL, 0, raw, 1); assert(fieldPages[15] && !fieldCommits);
            CareAction(9, 0, raw);
            memset(storage, 0, sizeof(storage));
            CareEvent(entry, NULL, 0, raw, 1); assert(fieldPages[15] && !fieldCommits);
            gParties[0][0] = founder; storage[0][0] = founder.box;
            CareEvent(entry, NULL, 0, raw, 1); assert(fieldPages[15] && !fieldCommits);
            memset(storage, 0, sizeof(storage));
            gParties[0][0].box.corrupt = true;
            CareEvent(entry, NULL, 0, raw, 1); assert(fieldPages[15] && !fieldCommits);
            CareAction(9, 0, raw);
            gParties[0][0] = founder;
            raw = words[2][site];
            CareEvent(entry, twice, 2, raw, 2);
            assert(fieldPages[45] && fieldPages[39] && fieldPages[40] && fieldPages[41]);
            assert(fieldCommits == 1 && fieldPortraitCount == 1 && !fieldRedraws);
            CareAction(8, 2, raw); CareAction(9, 2, raw);
            CareEvent(entry, NULL, 0, raw, 2); assert(fieldPages[43] && !fieldCommits && !fieldPortraitCount);
            CareEvent(FIELD_ENTRY_VILLAGER, NULL, 0, raw, 2); assert(fieldPages[44] && !fieldCommits);
            // Moving a completed bench does not offer or perform watering again.
            site = 1 - site; entry = entries[site]; raw = words[2][site];
            CareEvent(entry, twice, 2, raw, 2); assert(fieldCommits == 1 && fieldRedraws == 1);
            CareEvent(entry, NULL, 0, raw, 2); assert(fieldPages[43] && !fieldCommits);
            for (u16 action = 1; action <= 5; action++) CareAction(action, 2, raw);
            struct SignalSnapshot before; TakeSignalSnapshot(&before);
            GetHelixCrossState(); assert(gSpecialVar_Result == 9);
            AdmitHelixCross(); assert(gSpecialVar_Result == 9);
            AssertSignalSnapshot(&before);
        }
    }
    return 0;
}
'''
