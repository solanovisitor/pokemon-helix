"""Verify completed, ordinary-input Helix individual Pokédex evidence.

Usage:
  uv run --offline python scripts/verify-helix-pokedex-evidence.py RUN1 RUN2 \
      --output artifacts/helix-pokedex/evidence.json

Each run needs pokedex-report.json (suite helix-individual-pokedex, status
passed-state-assertions), checkpoints, browse_sessions, final_state, inputs.jsonl,
build.json, stopped run.json and its ordinary emerald-hack.sav. A browse session
uses the runner's label + -native-list/-native-search/-current,
-cancel-unchanged/-species-pokedex/-reopened. Original list/search tasks and
ordinary SELECT/B/R inputs establish native entry; a direct companion entry
cannot pass. Other coverage uses actual helixPokedex exports, never labels.
Save/reload pairs use <label>-saved and <label>, with disconnect/reset inputs.

The aggregate requires both founders in EN/PT, every native page including both
trait sections and all eight DNA groups/legend, one complete boxed browse, and
an offline reload/reopen per run. Visual inspection remains a separate gate.
This reads local evidence only; it never starts an emulator, writes a save or
invokes registry reconciliation. Partial reports cannot produce passed output.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from genetics.genesis_package import verify_genesis_package
from genetics.genesis_snapshot import resolve_snapshot


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


shared = module("pokedex_shared_evidence", "verify-helix-signal-evidence.py")
digest, require = shared.digest, shared.require
REQUIRED_VIEWS = {(0, 0, 0), (1, 0, 0), (1, 1, 0), (2, 0, 0),
                  *((3, section, 0) for section in range(8)), (3, 7, 1)}
VIEW_FIELDS = {"open", "page", "section", "help", "inspection", "metadataReady", "recipe", "reserved"}
ALLOWED_COMMANDS = {"press", "capture", "release", "reset", "disconnect", "connect", "settingsdisconnect", "settingsconnect"}


def browse_invariant(state):
    """Exactly the retained fields sampled by LabRun.invariant()."""
    return {"helix": state["helix"]["raw"], "party": state["companion"]["party"],
            "boxed": state["companion"]["boxed"], "trainer": state["companion"]["trainer_id"],
            "quest": state["quest"], "motivation": state["motivation"],
            "individual": state["individual"], "roster": state["roster"]["raw"],
            "original": state["roster"]["original_raw"], "lab_clue": state["roster"]["lab_clue"],
            "investigation": state["companion"]["investigation"],
            "adventure": state["adventure"]["raw"], "combat": state["combat"]["raw"]}


def durable_identity(state):
    """Allow ordinary party/PC movement between browsing sessions, never XP."""
    return {"helix": state["helix"]["raw"], "collection": shared.collection(state),
            "experience": shared.experience(state), "trainer": state["companion"]["trainer_id"],
            "quest": state["quest"], "motivation": state["motivation"],
            "roster": state["roster"]["raw"], "original": state["roster"]["original_raw"],
            "lab_clue": state["roster"]["lab_clue"], "adventure": state["adventure"]["raw"],
            "combat": state["combat"]["raw"], "investigation": state["companion"]["investigation"]}


def native_view(state, selection):
    view = state.get("helixPokedex")
    require(isinstance(view, dict) and set(view) == VIEW_FIELDS, "Missing native Pokédex exports")
    require(all(type(v) is int and 0 <= v <= 0xffff for v in view.values()), "Invalid native UI field")
    require(view["open"] in (0, 1), "Invalid Pokédex open state")
    if not view["open"]:
        return None
    require(view["page"] in range(4) and view["help"] in (0, 1), "Invalid Pokédex page/help")
    require(view["reserved"] == 0 and view["metadataReady"] == 1, "Native metadata unavailable")
    require(view["recipe"] + 1 == selection["record"]["recipe"], "Wrong native founder recipe")
    require(view["inspection"] == (2 if selection["location"] == "party" else 3),
            "Native Pokédex location does not match exact founder")
    sections = 8 if view["page"] == 3 else 2 if view["page"] == 1 else 1
    require(view["section"] < sections and (not view["help"] or view["page"] == 3),
            "Invalid native section or non-DNA help")
    require(state["settings"]["language"] in (0, 1), "Invalid native language")
    return view["page"], view["section"], view["help"]


def verify(directory):
    directory = directory.resolve()
    report_path, input_path = directory / "pokedex-report.json", directory / "inputs.jsonl"
    report = json.loads(report_path.read_text())
    require(report.get("suite") == "helix-individual-pokedex"
            and report.get("status") == "passed-state-assertions", "Incomplete individual Pokédex run")
    build = json.loads((directory / "build.json").read_text())
    require(build.get("exit_code") == 0, "Unsuccessful compiled build")
    for key in ("rom_sha256", "elf_sha256", "helix_package_sha256"):
        require(report.get(key) == build[key], "Build binding differs: " + key)
    for artifact in build["artifacts"].values():
        require(digest(artifact["path"]) == artifact["sha256"], "Compiled artifact changed")
    require(digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Played ROM differs")
    package = verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"], "Retained package differs")
    seed = report["seed"]
    require(digest(seed["path"]) == seed["sha256"], "Source seed changed")

    native = module("pokedex_native_geometry", "verify-adventure-evidence.py")
    elf = native.NATIVE.Elf32(Path(build["artifacts"]["pokeemerald.elf"]["path"]).read_bytes())
    rom = Path(build["artifacts"]["pokeemerald.gba"]["path"]).read_bytes()
    for symbol in ("gHelixPokedexView", "gHelixPokedexPackageHash"):
        require(build["symbols"][symbol] == elf.symbols[symbol]["address"], "UI symbol differs: " + symbol)
    # ELF function symbols may carry the Thumb bit; the build's nm addresses do not.
    for symbol in ("CB2_Pokedex", "Task_HandlePokedexInput", "Task_HandleSearchTopBarInput"):
        require((build["symbols"][symbol] & ~1) == (elf.symbols[symbol]["address"] & ~1),
                "UI callable symbol differs: " + symbol)
    view_address = build["symbols"]["gHelixPokedexView"]
    require(0x02000000 <= view_address <= 0x02040000 - 16, "UI exports are outside EWRAM")
    require(native.NATIVE.read_rom(rom, build["symbols"]["gHelixPokedexPackageHash"], 32).hex()
            == package["package_sha256"], "Compiled Pokédex metadata binds another package")

    inputs = [json.loads(line) for line in input_path.read_text().splitlines()]
    captures, commands = {}, []
    for index, entry in enumerate(inputs):
        parts = entry["command"].split("|")
        require(len(parts) >= 2 and parts[1] in ALLOWED_COMMANDS, "Unexpected controller command")
        commands.append(parts)
        if parts[1] == "capture":
            require(len(parts) in (3, 4) and parts[2] not in captures, "Duplicate/invalid capture")
            captures[parts[2]] = (index, entry["state"])
    require(bool(inputs) and commands[-1][1] == "release", "Final injected inputs were not released")
    checkpoints = report["checkpoints"]
    require(bool(checkpoints), "No native checkpoints")
    first = checkpoints[0]["state"]
    baseline = durable_identity(first)
    indexed, capture_indices, open_views, previous_index = {}, {}, {}, -1
    for position, checkpoint in enumerate(checkpoints):
        name, state = checkpoint["name"], checkpoint["state"]
        indexed.setdefault(name, []).append((position, checkpoint))
        require(digest(checkpoint["screenshot"]) == checkpoint["screenshot_sha256"], "Screenshot changed: " + name)
        capture_name = Path(checkpoint["screenshot"]).stem
        require(capture_name in captures, "Screenshot lacks native capture input: " + name)
        index, captured = captures[capture_name]
        require(index > previous_index and captured == state, "Checkpoint differs from ordered capture: " + name)
        previous_index = index
        capture_indices[position] = index
        require(durable_identity(state) == baseline, "Identity/quest/XP changed during evidence run: " + name)
        require(all(mon["checksum_valid"] for area in ("party", "boxed")
                    for mon in state["companion"][area]), "Invalid native collection checksum: " + name)
        selected = resolve_snapshot(state, package)
        view = native_view(state, selected)
        if view is not None:
            open_views[position] = (selected["record"]["recipe"], state["settings"]["language"],
                                    selected["location"], view)

    def unique(name):
        require(len(indexed.get(name, [])) == 1, "Missing/repeated required Pokédex checkpoint: " + name)
        return indexed[name][0]

    def buttons(start, end):
        return [parts[2] for parts in commands[start + 1:end] if parts[1] == "press"]

    def original_screen(state, task):
        return (not state["helixPokedex"]["open"]
                and state["callback2"] & ~1 == build["symbols"]["CB2_Pokedex"] & ~1
                and build["symbols"][task] & ~1 in {address & ~1 for address in state["tasks"]})

    sessions, labels, coverage = [], set(), set()
    for session in report.get("browse_sessions", []):
        label = session["label"]
        require(label not in labels, "Repeated browsing session label")
        labels.add(label)
        positions = [unique(label + suffix)[0] for suffix in
                     ("-native-list", "-native-search", "-current", "-cancel-unchanged",
                      "-species-pokedex", "-reopened")]
        native_list, native_search, start, cancelled, species, reopened = positions
        require(positions == sorted(positions) and len(set(positions)) == 6, "Browsing checkpoints out of order")
        require(original_screen(checkpoints[native_list]["state"], "Task_HandlePokedexInput"),
                "Start menu did not enter the actual original Pokédex list")
        require(original_screen(checkpoints[native_search]["state"], "Task_HandleSearchTopBarInput"),
                "SELECT did not preserve original native search")
        require("SELECT" in buttons(capture_indices[native_list], capture_indices[native_search]),
                "Original search lacks ordinary SELECT input")
        entry_buttons = buttons(capture_indices[native_search], capture_indices[start])
        require("B" in entry_buttons and "R" in entry_buttons
                and entry_buttons.index("B") < entry_buttons.index("R"),
                "Native search return and R companion entry lack ordered ordinary inputs")
        require(session.get("unchanged") is True and session["before"] == session["after"],
                "Browsing session changed player data")
        first_view = open_views.get(start)
        require(first_view is not None and first_view[3] == (0, 0, 0), "Browse did not open Current page")
        recipe, language, location, _ = first_view
        require(session["language"] == language and session["location"] == location,
                "Session language/location differs from captured native UI")
        seen = set()
        for position in range(native_list, reopened + 1):
            state = checkpoints[position]["state"]
            require(browse_invariant(state) == session["before"], "Browsing checkpoint changed retained data")
            require(tuple(state[k] for k in ("group", "map", "x", "y"))
                    == tuple(checkpoints[start]["state"][k] for k in ("group", "map", "x", "y")),
                    "Player moved while browsing Pokédex")
            if position in open_views:
                values = open_views[position]
                require(values[:3] == (recipe, language, location), "Native browsing context changed")
                seen.add(values[3])
        require(REQUIRED_VIEWS <= seen, "Incomplete native page coverage: " + label)
        require(not checkpoints[cancelled]["state"]["helixPokedex"]["open"]
                and not checkpoints[cancelled]["state"]["locked"], "B did not return field controls")
        require("B" in buttons(capture_indices[start], capture_indices[cancelled]), "Cancel lacks ordinary B input")
        require(original_screen(checkpoints[species]["state"], "Task_HandlePokedexInput"),
                "SELECT did not open the actual original species Pokédex")
        fallback_buttons = buttons(capture_indices[cancelled], capture_indices[species])
        require("R" in fallback_buttons and "SELECT" in fallback_buttons
                and fallback_buttons.index("R") < fallback_buttons.index("SELECT"),
                "Companion reopen and species fallback lack ordered R/SELECT inputs")
        require(open_views.get(reopened) == (recipe, language, location, (0, 0, 0)), "Native Pokédex did not reopen")
        require("R" in buttons(capture_indices[species], capture_indices[reopened]),
                "Repeated companion entry bypassed native R control")
        coverage.add((recipe, language, location))
        sessions.append({"label": label, "recipe": recipe, "language": language, "location": location,
                         "views": sorted(seen), "retained_data_unchanged": True,
                         "native_list_select_search_b_return_r_entry_bound_to_inputs": True,
                         "cancel_species_fallback_reopen_bound_to_inputs": True})
    require(bool(sessions), "No complete browsing sessions")

    reloads = []
    for saved_position, saved_checkpoint in enumerate(checkpoints):
        if not saved_checkpoint["name"].endswith("-saved"):
            continue
        label = saved_checkpoint["name"][:-6]
        if label not in indexed:
            continue
        position, checkpoint = unique(label)
        require(position > saved_position, "Reload precedes its save")
        require(shared.retained_state(saved_checkpoint["state"]) == shared.retained_state(checkpoint["state"]),
                "Offline Save/Continue changed retained state")
        start, end = capture_indices[saved_position], capture_indices[position]
        between = [parts[1] for parts in commands[start + 1:end]]
        require("disconnect" in between and "reset" in between
                and between.index("disconnect") < between.index("reset") and not {"connect", "settingsconnect"}.intersection(between),
                "Reload lacks offline disconnect/reset sequence")
        prior_disconnect = max((i for i in range(start) if commands[i][1] == "settingsdisconnect"), default=-1)
        require(prior_disconnect >= 0 and not {"connect", "settingsconnect"}.intersection(p[1] for p in commands[prior_disconnect:end]),
                "Settings were not disconnected for reload")
        require(checkpoint["state"]["settings"]["available"] == 0, "Offline reload still has settings bridge")
        reopened = [i for i in open_views if i > position and checkpoints[i]["state"]["settings"]["available"] == 0
                    and not {"connect", "settingsconnect"}.intersection(p[1] for p in commands[end:capture_indices[i]])]
        require(bool(reopened), "Offline reload lacks an observed native Pokédex reopen")
        reloads.append({"label": label, "offline_reopen_checkpoint": checkpoints[min(reopened)]["name"],
                        "retained_state_identical": True})
    require(bool(reloads), "No completed offline Save/Continue and native Pokédex reopen")
    final = report["final_state"]
    require(durable_identity(final) == baseline, "Final identity/quest/XP differs")
    resolve_snapshot(final, package)
    require(not final["helixPokedex"]["open"] and not final["locked"], "Final controls not released to field")
    require(shared.retained_state(final) == shared.retained_state(checkpoints[-1]["state"]),
            "Final observation differs from last bound checkpoint")
    run = json.loads((directory / "run.json").read_text())
    require(run.get("stopped_at_utc"), "Run processes are not recorded stopped")
    require(run.get("mode") == "fixture" and run.get("rom_sha256") == build["rom_sha256"],
            "Wrong runtime mode or played ROM")
    proof = shared.saved_binding(directory, final, build)
    return {"directory": str(directory), "report_sha256": digest(report_path),
            "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
            "package_sha256": package["package_sha256"], "seed": seed, "seed_unchanged": True,
            "checkpoint_count": len(checkpoints), "input_count": len(inputs), "inputs_sha256": digest(input_path),
            "checkpoint_states_bound_to_input_captures": True, "all_screenshot_hashes_verified": True,
            "genesis_quest_xp_and_legacy_records_unchanged": True,
            "entry_contract": "native-pokedex-list-select-search-r-companion-v1",
            "browse_sessions": sessions, "coverage": sorted(coverage), "offline_reload_pairs": reloads,
            "final_save_sha256": digest(directory / "emerald-hack.sav"), "final_saved_evidence": proof,
            "stopped_at_utc": run["stopped_at_utc"], "diagnostics": report.get("diagnostics", [])}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    runs = [verify(path) for path in args.runs]
    require(len({r["directory"] for r in runs}) == len(runs), "Repeated evidence run")
    require(len({(r["rom_sha256"], r["elf_sha256"], r["package_sha256"]) for r in runs}) == 1,
            "Mixed ROM/ELF/package evidence")
    coverage = {tuple(item) for run in runs for item in run["coverage"]}
    require({(1, 0, "party"), (1, 1, "party"), (2, 0, "party"), (2, 1, "party")} <= coverage,
            "Both founders need complete EN/PT party browsing")
    require(any(location == "boxed" for _, _, location in coverage), "No complete boxed-founder browse")
    result = {"schema": 2, "verified_at_utc": datetime.now(timezone.utc).isoformat(), "passed": True,
              "runs": runs, "checkpoint_count": sum(r["checkpoint_count"] for r in runs),
              "coverage": sorted(coverage), "both_trait_sections_and_all_eight_dna_groups": True,
              "both_founders_and_languages": True, "party_and_pc": True,
              "original_native_list_search_and_r_companion_entry": True,
              "scope": "Local artifact, identity, ordinary-save and native UI capture binding. Separate screenshot review is required; no aesthetic acceptance or global ownership attestation is inferred."}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"passed": True, "runs": len(runs), "checkpoints": result["checkpoint_count"]}))


if __name__ == "__main__":
    main()
