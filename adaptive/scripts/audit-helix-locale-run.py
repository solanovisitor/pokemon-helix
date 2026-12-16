#!/usr/bin/env python3
"""Read-only audit of completed bilingual menu captures; visual approval is separate."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("locale_coral_evidence", Path(__file__).with_name("verify-helix-coral-evidence.py"))
coral = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coral)
from genetics.roster import decode_png

require, digest = coral.require, coral.digest
SUMMARY = ("info-types", "skills", "battle-moves-types", "contest-moves-types")
DETAILS = tuple(f"{kind}-detail-{index}" for kind in SUMMARY[2:] for index in range(4))
BAG_DESCRIPTION_POCKETS = (0, 4)
POKEDEX_FIELDS = (("name", (), 10), ("color", ("DOWN",), 11),
                  ("type-left", ("DOWN",), 19), ("type-right", ("RIGHT",), 19),
                  ("order", ("DOWN",), 6))
TASKS = {"start-menu": "Task_ShowStartMenu", "classic-options": "Task_OptionMenuProcessInput",
         "helix-settings": "Task_OptionMenuProcessInput", "trainer-front": "Task_TrainerCard",
         "trainer-back": "Task_TrainerCard", "party": "Task_HandleChooseMonInput",
         "party-context-summary": "Task_HandleSelectionMenuInput"}
STABLE_PATHS = tuple((key,) for key in ("quest", "motivation", "individual", "request", "saved", "group", "map", "x", "y")) + (
    ("settings", "classic_raw"), ("settings", "revision"),
    ("helixLab", "raw"), ("helixLab", "medium"), ("helixLab", "reader"),
    ("helixInterview", "raw"), ("companion", "party"), ("companion", "boxed"),
    ("companion", "trainer_id"), ("companion", "investigation"),
    ("roster", "raw"), ("roster", "original_raw"), ("roster", "lab_clue"),
) + tuple((key, "raw") for key in ("helix", "helixCross", "adventure", "combat", "helixRegion", "helixQuest", "helixExpansion", "helixUniversal"))
LIGHT_PATHS = (("request",), ("saved",), ("settings", "classic_raw"), ("settings", "revision"),
               ("helixLab", "raw"), ("helixInterview", "raw"))


def get(state, path):
    for key in path:
        require(isinstance(state, dict) and key in state, "missing observed field: " + ".".join(path))
        state = state[key]
    return state


def safe_path(value, root=ROOT):
    root = Path(root).resolve()
    path = (root / value).resolve()
    require(path.is_relative_to(root) and ".local" not in path.relative_to(root).parts,
            "audit paths must stay inside the public repository")
    return path


def required_names(language):
    prefix = "locale-" + language + "-"
    return ([prefix + name for name in TASKS]
            + [prefix + "bag-pocket-" + str(i) for i in range(5)]
            + [prefix + f"bag-descriptions-pocket-{pocket}-row-0" for pocket in BAG_DESCRIPTION_POCKETS]
            + [prefix + "summary-" + name for name in SUMMARY + DETAILS])


def has_task(state, name, symbols):
    require(type(symbols.get(name)) is int, "missing compiled task symbol: " + name)
    tasks = get(state, ("tasks",))
    require(isinstance(tasks, list) and all(type(value) is int for value in tasks), "invalid captured task list")
    return (symbols[name] & ~1) in [value & ~1 for value in tasks]


def no_host_ack(state):
    require(get(state, ("settings", "available")) == 0
            and get(state, ("settings", "capabilities")) == 0
            and get(state, ("helixLab", "bridge_result")) == 0,
            "host acknowledgement observed")
    mailbox = get(state, ("helixLab", "mailbox"))
    require(type(mailbox) is str and re.fullmatch(r"(?:00)+", mailbox), "host laboratory mailbox used")


def compiled_contest_effects(build, report, *, root=ROOT):
    """Read immutable move data from the hash-bound ELF; never run target code."""
    moves = set()
    for point in report.get("checkpoints", []):
        if "-summary-contest-moves-types-detail-" not in point.get("name", ""):
            continue
        party = get(point["state"], ("companion", "party"))
        require(isinstance(party, list) and 0 < len(party) <= 6, "invalid observed Summary party")
        for mon in party:
            values = mon.get("moves")
            require(isinstance(values, list) and len(values) == 4
                    and all(type(n) is int and 0 <= n < 4096 for n in values), "invalid observed move IDs")
            moves.update(n for n in values if n)
    require(0 < len(moves) <= 96, "missing or excessive compiled move lookup")
    elf = safe_path(build["artifacts"]["pokeemerald.elf"]["path"], root)
    require(digest(elf) == build["elf_sha256"], "compiled Contest effect ELF changed")
    command = [str(coral.TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-nx", "-batch",
               "-iex", "set auto-load off", "-ex", "file " + str(elf)]
    for move in sorted(moves):
        effect = f"gContestEffects[gMovesInfo[{move}].contestEffect]"
        command += ["-ex", f'printf "move={move} effect=%u appeal=%u jam=%u description=%u\\n", '
                    f'gMovesInfo[{move}].contestEffect, {effect}.appeal, {effect}.jam, (unsigned int){effect}.description']
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    require(result.returncode == 0, "compiled Contest effect lookup failed")
    values = re.findall(r"^move=(\d+) effect=(\d+) appeal=(\d+) jam=(\d+) description=(\d+)$", result.stdout, re.M)
    require(len(values) == len(moves) and {int(v[0]) for v in values} == moves, "incomplete compiled Contest effects")
    effects = {}
    for row in values:
        move, effect, appeal, jam, description = map(int, row)
        require(0 <= effect <= 255 and 0 <= appeal <= 255 and 0 <= jam <= 255
                and 0x08000000 <= description < 0x0A000000, "invalid compiled Contest effect data")
        effects[move] = {"effect": effect, "appeal": appeal, "jam": jam, "description_address": description}
    return effects


def review_summary_images(summary, contest_effects):
    groups, exceptions = {}, []
    for point in summary:
        groups.setdefault(point["screenshot_sha256"], []).append(point)
    for points in groups.values():
        if len(points) < 2:
            continue
        require(all(re.fullmatch(r"locale-(en|pt)-summary-contest-moves-types-detail-[0-3]", p["name"]) for p in points),
                "Summary pages reuse identical screenshot bytes outside Contest details")
        # No Summary cursor index is observed. The finite route's sole healthy
        # party member makes its move array unambiguous; index is inferred from
        # the separately validated A, DOWN-only selection trace, never a label.
        party = get(points[0]["state"], ("companion", "party"))
        require(len(party) == 1 and party[0].get("checksum_valid") is True
                and party[0].get("is_egg") is False and party[0].get("is_bad_egg") is False,
                "identical Contest screenshots require one healthy observed party member")
        moves = party[0].get("moves")
        require(isinstance(moves, list) and len(moves) == 4
                and all(type(n) is int and 0 < n < 4096 for n in moves), "Contest selection needs four nonempty moves")
        selected = [moves[int(p["name"][-1])] for p in points]
        require(all(n in contest_effects for n in selected), "identical Contest screenshots lack compiled move effects")
        first = contest_effects[selected[0]]
        require(all(contest_effects[n] == first for n in selected),
                "identical Contest screenshots have different compiled effects")
        exceptions.append({"checkpoint_names": [p["name"] for p in points],
                           "move_ids": selected, "compiled_effect": first,
                           "screenshot_sha256": points[0]["screenshot_sha256"],
                           "selection_evidence": "single observed party member; native task plus A then DOWN input order; cursor index is inferred, not observed"})
    return exceptions


def settled_cancel(index, commands, inputs, symbols, task, end):
    require(index + 1 <= end and commands[index][1:3] == ["press", "B"]
            and commands[index + 1][1] == "release", "Pokedex cancellation lacks its settled release")
    require(has_task(inputs[index + 1]["state"], task, symbols), "Pokedex settled cancellation has wrong task")
    return index + 2


def review_pokedex(prefix, by_name, commands, inputs, symbols, end):
    sequence = [("list", "Task_HandlePokedexInput", None),
                ("list-menu", "Task_HandlePokedexStartMenuInput", ["START"]),
                ("top-search", "Task_HandleSearchTopBarInput", ["B", "SELECT"]),
                ("top-shift", "Task_HandleSearchTopBarInput", ["RIGHT"]),
                ("top-cancel", "Task_HandleSearchTopBarInput", ["RIGHT"])]
    for field, movement, count in POKEDEX_FIELDS:
        sequence.append(("field-" + field, "Task_HandleSearchMenuInput",
                         ["LEFT", "LEFT", "A"] if field == "name" else ["B", *movement]))
        for row in range(count):
            sequence.append((f"{field}-option-{row}", "Task_HandleSearchParameterInput", ["A"] if row == 0 else ["DOWN"]))
    previous = None
    for label, task, expected in sequence:
        name = prefix + "pokedex-" + label
        require(len(by_name.get(name, [])) == 1, "missing or duplicated Pokedex view: " + name)
        point = by_name[name][0]
        require(has_task(point["state"], task, symbols), "Pokedex view has wrong native task: " + label)
        if previous is not None:
            require(previous["input_index"] < point["input_index"], "Pokedex capture order changed")
            presses = [c[2] for c in commands[previous["input_index"] + 1:point["input_index"]] if c[1] == "press"]
            require(presses == expected, "Pokedex navigation or parameter cancellation differs: " + label)
            if label.startswith("field-") and label != "field-name":
                settled_cancel(previous["input_index"] + 1, commands, inputs, symbols,
                               "Task_HandleSearchMenuInput", end)
        previous = point
    # Four B presses discard the final parameter, leave the field menu, leave
    # the search top bar and close the original list. No OK/SHIFT is executed.
    index = previous["input_index"] + 1
    for task in ("Task_HandleSearchMenuInput", "Task_HandleSearchTopBarInput", "Task_HandlePokedexInput"):
        index = settled_cancel(index, commands, inputs, symbols, task, end)
    # List exit returns through the Start menu on this native path. Its B-only
    # close_menus loop is bounded at ten presses before the final observation.
    count = 0
    while index <= end and commands[index][1:3] == ["press", "B"] and count < 11:
        count += 1
        index += 1
    require(count >= 1 and index <= end and commands[index][1] == "release",
            "Pokedex final menus were not cancelled with bounded B-only inputs")
    state = inputs[index]["state"]
    require(type(symbols.get("CB2_Overworld")) is int
            and get(state, ("callback2",)) & ~1 == symbols["CB2_Overworld"] & ~1
            and get(state, ("locked",)) == 0 and get(state, ("script",)) == 0,
            "Pokedex final release is not a free field observation")
    require(get(state, ("settings", "language")) == int(prefix == "locale-pt-"),
            "Pokedex cancellation crossed the locale boundary")
    return {"captures_per_language": len(sequence), "parameter_option_counts": {f: n for f, _, n in POKEDEX_FIELDS},
            "parameter_policy": "A opens each list; DOWN browses; B discards every parameter; no search or sort commit"}


def review_ranges(directory, report, inputs, commands, captures, symbols, *, contest_effects=None, require_pokedex=False):
    """Bind actual captures first; metadata booleans never substitute for observations."""
    indexed = coral.bind_checkpoints(directory, report, captures)
    points = sorted((p for group in indexed.values() for p in group), key=lambda p: p["input_index"])
    ranges = report.get("locale_ui")
    require(isinstance(ranges, list) and 0 < len(ranges) <= 8, "missing completed locale_ui range")
    require(report.get("host_bridge_loaded") is False, "host bridge loaded")
    results, previous_end, covered = [], -1, set()
    contest_effects = contest_effects or {}
    for metadata in ranges:
        bounds = metadata.get("checkpoint_indices")
        require(isinstance(bounds, list) and len(bounds) == 2 and all(type(n) is int for n in bounds), "invalid locale checkpoint range")
        first, last = bounds
        require(previous_end < first < last < len(points), "overlapping or out-of-range locale stage")
        previous_end = last
        covered.update(range(first, last + 1))
        selected = points[first:last + 1]
        original = metadata.get("original_language")
        require(type(original) is int and original in (0, 1), "invalid original language")
        require(metadata.get("restored_language") == original and metadata.get("languages_viewed") == [original, 1 - original], "locale metadata language order differs")
        require(metadata.get("ordinary_saves_added") == 0 and metadata.get("host_bridge_loaded") is False, "locale metadata claims a save or host")
        baseline = selected[0]["state"]
        require(get(baseline, ("settings", "language")) == original, "first captured language differs")
        require(selected[0]["name"] == "locale-" + ("pt" if original else "en") + "-start-menu", "locale range does not begin with the original-language Start menu")
        require(selected[-1]["name"] == "locale-original-language-restored"
                and get(selected[-1]["state"], ("settings", "language")) == original,
                "original language was not restored in a capture")
        by_name = {}
        for point in selected:
            by_name.setdefault(point["name"], []).append(point)
            state = point["state"]
            for path in STABLE_PATHS:
                require(get(state, path) == get(baseline, path), "locale stage changed " + ".".join(path))
            no_host_ack(state)
            match = re.match(r"locale-(en|pt)-", point["name"])
            if match:
                require(type(state["settings"]["language"]) is int
                        and state["settings"]["language"] == int(match[1] == "pt"), "checkpoint prefix differs from captured language")
            png = Path(point["screenshot"])
            require(png.stat().st_size <= 512 * 1024, "oversized locale screenshot")
            width, height, *_ = decode_png(png.read_bytes())
            require((width, height) == (240, 160), "locale evidence must be a native 240x160 PNG")
        require(metadata.get("lab_raw") == get(baseline, ("helixLab", "raw"))
                and metadata.get("interview_raw") == get(baseline, ("helixInterview", "raw")), "receipt metadata differs from captures")
        identical_contest_details, pokedex = [], {}
        for language in ("en", "pt"):
            for name in required_names(language):
                require(len(by_name.get(name, [])) == 1, "missing or duplicated locale page: " + name)
            prefix = "locale-" + language + "-"
            for label, task in TASKS.items():
                require(has_task(by_name[prefix + label][0]["state"], task, symbols), "page has wrong native task: " + label)
            require(by_name[prefix + "classic-options"][0]["state"]["settings"]["page"] == 0
                    and by_name[prefix + "helix-settings"][0]["state"]["settings"]["page"] == 1, "wrong captured Options page")
            for pocket in range(5):
                state = by_name[prefix + "bag-pocket-" + str(pocket)][0]["state"]
                require(state["companion"]["bag_pocket"] == pocket and has_task(state, "Task_BagMenu_HandleInput", symbols), "wrong captured Bag pocket")
            for pocket in BAG_DESCRIPTION_POCKETS:
                state = by_name[prefix + f"bag-descriptions-pocket-{pocket}-row-0"][0]["state"]
                cursor = get(state, ("companion", "bag_cursor"))
                observed_pocket = get(state, ("companion", "bag_pocket"))
                require(type(cursor) is int and cursor == 0
                        and type(observed_pocket) is int and observed_pocket == pocket
                        and has_task(state, "Task_BagMenu_HandleInput", symbols),
                        "Bag first description lacks its observed pocket, cursor zero or input task")
            summary = [by_name[prefix + "summary-" + name][0] for name in SUMMARY + DETAILS]
            require(len({p["state"]["callback2"] for p in summary}) == 1, "Summary callback changed")
            base = [by_name[prefix + "summary-" + name][0] for name in SUMMARY]
            require([p["input_index"] for p in base] == sorted(p["input_index"] for p in base), "Summary base-page order changed")
            for name in SUMMARY:
                require(has_task(by_name[prefix + "summary-" + name][0]["state"], "Task_HandleInput", symbols), "Summary base page has wrong task")
            for page in range(1, 4):
                presses = [c[2] for c in commands[base[page - 1]["input_index"] + 1:base[page]["input_index"]] if c[1] == "press"]
                expected = ["RIGHT"] if page < 3 else ["A", "DOWN", "DOWN", "DOWN", "B", "RIGHT"]
                require(presses == expected, "Summary page navigation differs")
            for kind in SUMMARY[2:]:
                previous = by_name[prefix + "summary-" + kind][0]
                for index in range(4):
                    point = by_name[prefix + "summary-" + kind + "-detail-" + str(index)][0]
                    require(has_task(point["state"], "Task_HandleInput_MoveSelect", symbols), "detail page is not native move selection")
                    presses = [c[2] for c in commands[previous["input_index"] + 1:point["input_index"]] if c[1] == "press"]
                    require(presses == (["A"] if index == 0 else ["DOWN"]), "move detail input order differs")
                    previous = point
            identical_contest_details.extend(review_summary_images(summary, contest_effects))
            if require_pokedex or any(name.startswith(prefix + "pokedex-") for name in by_name):
                pokedex[language] = review_pokedex(prefix, by_name, commands, inputs, symbols, selected[-1]["input_index"])
            front, back = (by_name[prefix + "trainer-" + side][0] for side in ("front", "back"))
            require(front["state"]["callback2"] == back["state"]["callback2"], "Trainer flip changed callback")
            require(front["screenshot_sha256"] != back["screenshot_sha256"], "Trainer sides reuse identical screenshot bytes")
            require(all(not has_task(p["state"], "Task_DoCardFlipTask", symbols) for p in (front, back)), "Trainer capture was taken during its flip")
            require([c[2] for c in commands[front["input_index"] + 1:back["input_index"]] if c[1] == "press"] == ["A"], "Trainer card back lacks the native flip")
        initial_prefix = "locale-" + ("pt" if original else "en") + "-"
        other_prefix = "locale-" + ("en" if original else "pt") + "-"
        require(max(p["input_index"] for p in selected if p["name"].startswith(initial_prefix))
                < min(p["input_index"] for p in selected if p["name"].startswith(other_prefix)), "captured language blocks are interleaved")
        begin, end = selected[0]["input_index"], selected[-1]["input_index"]
        for index in range(begin, end + 1):
            command, state = commands[index], inputs[index]["state"]
            require(command[1] in ("press", "capture", "release"), "nonordinary locale command")
            for path in LIGHT_PATHS:
                require(get(state, path) == get(baseline, path), "input trace changed " + ".".join(path))
            no_host_ack(state)
            require(not has_task(state, "Task_HandleInput_MovePositionSwitch", symbols), "locale route entered move reordering")
            if command[1] == "press" and command[2] == "A" and index > begin:
                previous = inputs[index - 1]["state"]
                require(not has_task(previous, "Task_BagMenu_HandleInput", symbols), "locale route selected a Bag item action")
                require(not has_task(previous, "Task_HandleInput_MoveSelect", symbols), "locale route confirmed move reordering")
        for save in report.get("ordinary_saves", []):
            for name in (save["label"], save["label"] + "-saved"):
                require(all(not begin <= p["input_index"] <= end for p in indexed.get(name, [])), "ordinary save overlaps locale stage")
        results.append({"checkpoint_indices": bounds, "input_indices": [begin, end], "captures": len(selected),
                        "original_language": original, "restored_language": original,
                        "summary_categories_per_language": 6, "summary_captures_per_language": 12,
                        "trainer_sides_per_language": 2,
                        "equivalent_contest_detail_images": identical_contest_details,
                        "pokedex": pokedex,
                        "bag_first_description_pockets_per_language": list(BAG_DESCRIPTION_POCKETS),
                        "observed_invariants_sha256": hashlib.sha256(json.dumps([get(baseline, p) for p in STABLE_PATHS], sort_keys=True).encode()).hexdigest(),
                        "screenshots": [{"path": str(Path(p["screenshot"]).relative_to(directory)), "sha256": p["screenshot_sha256"]} for p in selected]})
    require(all(index in covered for index, point in enumerate(points) if point["name"].startswith("locale-")), "locale capture omitted from declared ranges")
    return results


def pokedex_seed_facts(directory, build, *, root=ROOT):
    """The finite Hoenn option tour starts at numerical order, without unlocks."""
    seed = coral.read_json(directory / "seed.json")
    path = safe_path(seed["path"], root)
    require(digest(path) == seed["sha256"], "Pokedex copied source seed changed")
    native = coral.NativeSave(build)
    saved = native.reader.read_saved_blocks(path.read_bytes(), native.geometry)
    command = [str(coral.TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-nx", "-batch", "-iex", "set auto-load off",
               "-ex", "file " + str(native.elf_path)]
    for field in ("order", "mode", "nationalMagic"):
        command += ["-ex", f'printf "{field}=%u\\n", (unsigned int)&((struct SaveBlock2*)0)->pokedex.{field}']
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    offsets = dict((name, int(value)) for name, value in re.findall(r"^(order|mode|nationalMagic)=(\d+)$", result.stdout, re.M))
    require(result.returncode == 0 and set(offsets) == {"order", "mode", "nationalMagic"}, "incomplete compiled Pokedex seed layout")
    block = saved["block2"]
    require(all(0 <= n < len(block) for n in offsets.values()), "Pokedex seed offset outside decoded block")
    values = {name: block[offset] for name, offset in offsets.items()}
    require(values == {"order": 0, "mode": 0, "nationalMagic": 0},
            "Pokedex finite option tour requires the copied numerical Hoenn seed")
    return {"seed_sha256": seed["sha256"], "compiled_offsets": offsets, "values": values,
            "scope": "checksum-valid source seed; viewing may increment the ordinary checked-Pokedex counter; no complete RAM/save equality claim"}


def audit_run(directory, *, root=ROOT, require_pokedex=False):
    directory = safe_path(directory, root)
    report = coral.read_json(directory / "interview-report.json")
    run = coral.read_json(directory / "run.json")
    build = coral.read_json(directory / "build.json")
    require(report.get("suite") == "helix-quest-v19" and report.get("status") == "passed-state-assertions", "run is not final and passed")
    require(run.get("native_offline") is True and run.get("mode") == "fixture" and set(run.get("processes", {})) == {"emulator"}, "run is not native-only fixture")
    require(run.get("stopped_at_utc") and coral.birth.aware_time(run["stopped_at_utc"]) >= coral.birth.aware_time(run["started_at_utc"]), "run is not stopped")
    process = run["processes"]["emulator"]
    require(type(process.get("pid")) is int and process["pid"] > 0 and type(process.get("identity")) is str and process["identity"], "missing emulator identity")
    current = subprocess.run(["ps", "-p", str(process["pid"]), "-o", "lstart=", "-o", "command="], capture_output=True, text=True, timeout=10)
    require(current.returncode in (0, 1) and current.stdout.strip() != process["identity"], "owned emulator is still running")
    require(build.get("exit_code") == 0 and report["rom_sha256"] == run["rom_sha256"] == build["rom_sha256"]
            and report["elf_sha256"] == build["elf_sha256"] and report["source_identity_sha256"] == build["source_identity_sha256"], "ROM/ELF/source binding differs")
    require(digest(directory / "emerald-hack.gba") == build["rom_sha256"], "copied run ROM changed")
    bootstrap = (directory / "bridge-bootstrap.lua").read_text()
    require(all(s not in bootstrap for s in ("BRIDGE_CONFIG", "bridge/bridge.lua", "bridge/settings.lua", "bridge/individual.lua", "bridge/lab.lua")), "host bridge bootstrap present")
    inputs, commands, captures = coral.birth.read_inputs(directory)
    require(all(c[1] in ("press", "capture", "release", "reset", "disconnect", "settingsdisconnect") for c in commands), "RAM/save write or host-connect command present")
    has_pokedex = any("-pokedex-" in p.get("name", "") and p.get("name", "").startswith("locale-") for p in report.get("checkpoints", []))
    seed_facts = pokedex_seed_facts(directory, build, root=root) if require_pokedex or has_pokedex else None
    effects = compiled_contest_effects(build, report, root=root)
    ranges = review_ranges(directory, report, inputs, commands, captures, build["symbols"],
                           contest_effects=effects, require_pokedex=require_pokedex)
    files = ["interview-report.json", "run.json", "build.json", "inputs.jsonl", "bridge-bootstrap.lua"]
    return {"schema_version": 2, "pokedex_required": require_pokedex,
            "pokedex_coverage_verified": all(set(r["pokedex"]) == {"en", "pt"} for r in ranges),
            "pokedex_seed_facts": seed_facts, "compiled_contest_effects": effects, "status": "passed-read-only-locale-input-state-binding", "run": str(directory),
            "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"], "source_identity_sha256": build["source_identity_sha256"],
            "files": {name: digest(directory / name) for name in files}, "locale_ranges": ranges,
            "auditor_sources": {name: digest(ROOT / name) for name in ("scripts/audit-helix-locale-run.py", "scripts/verify-helix-coral-evidence.py", "scripts/verify-helix-birth-evidence.py", "genetics/roster.py", "game/src/pokemon_summary_screen.c") },
            "limitations": ["Summary selection is inferred from native tasks and A/DOWN-only input, not an observed cursor index. Equal Contest details are allowed only for one healthy party member and identical effect/appeal/jam/description in the hash-bound ELF; the native selector blinks hidden 7 of 32 frames.",
                            "Pokedex parameter row identities are task/input inferred, not an observed search cursor. Labels and rendered coverage still need visual review; no search, sort, unlock or registration is exercised.",
                            "Screenshots are hash-bound and decoded, not OCR or visual approval; all rendered page identities, labels and card sides still need image review.",
                            "Bag description coverage requires cursor zero in pockets 0 and 4 for both languages. Additional rows may repeat Close Bag; no item count, scroll position or distinct-item coverage is inferred.",
                            "Inventory scope is observed lab medium/reader fields plus no Bag action or save event. Full five-pocket bytes are verified separately by the ordinary-save auditor.",
                            "Local settings refresh request/status counters may change without a host; dialogue request, settings availability/capabilities/revision and lab mailbox are checked.",
                            "The copied ROM is rehashed here; independent ELF/source decoding remains separate compiled-audit evidence.",
                            "The auditor performs no emulator action, save mutation or inference. Ordinary native Pokedex viewing may increment its checked-Pokedex statistic; full RAM equality and full-game translation are not claimed."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--require-pokedex", action="store_true", help="Require the complete original Hoenn list/search menu tour in both languages")
    args = parser.parse_args()
    output = safe_path(args.output)
    require(not output.exists(), "refusing to overwrite retained locale audit")
    result = audit_run(args.run, require_pokedex=args.require_pokedex)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps({"output": str(output), "sha256": digest(output), "status": result["status"]}))


if __name__ == "__main__":
    main()
