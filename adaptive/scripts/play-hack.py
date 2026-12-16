"""Launch one isolated authored-game session and its local companion."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import shutil
import socket
import subprocess
import sys
import time
import uuid

from hack_common import ARTIFACTS, PLAY, ROOT, digest, verified_copy, write_json

sys.path.insert(0, str(ROOT))
from companion.settings import SettingsStore


def save_identity(play_dir: Path) -> str:
    """Keep per-directory NPC memory across emulator/companion restarts."""
    identity_path = play_dir / "save-identity.json"
    if identity_path.exists():
        try:
            record = json.loads(identity_path.read_text())
            value = record["save_id"]
            if record.get("schema") != 1 or not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
                raise ValueError
            return value
        except (OSError, KeyError, ValueError, TypeError):
            raise RuntimeError("Invalid save-identity.json; restore its recorded identity or use a new play directory.") from None
    value = uuid.uuid4().hex
    write_json(identity_path, {"schema": 1, "save_id": value,
                              "created_at_utc": datetime.now(timezone.utc).isoformat()})
    return value


def companion_python() -> Path:
    # The build helpers intentionally use a stdlib-only Python. The graph runtime
    # must use the project's dependency environment, even from python-local.sh.
    executable = ROOT / ".venv/bin/python"
    if not executable.is_file():
        raise RuntimeError("Agent runtime is missing; run uv sync --python 3.12 first.")
    check = subprocess.run([str(executable), "-c", "import langgraph, langsmith"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if check.returncode:
        raise RuntimeError("Agent dependencies are missing; run uv sync --python 3.12 first.")
    return executable

def process_identity(pid: int) -> str | None:
    result = subprocess.run(["ps", "-p", str(pid), "-o", "lstart=", "-o", "command="], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def same_process(process: dict) -> bool:
    return process_identity(process["pid"]) == process.get("identity") and process.get("identity") is not None


def record_process(process: subprocess.Popen, name: str) -> dict:
    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        identity = process_identity(process.pid)
        if identity:
            return {"pid": process.pid, "identity": identity}
        if process.poll() is not None:
            raise RuntimeError(f"{name} exited immediately with status {process.returncode}.")
        time.sleep(0.01)
    process.terminate()
    raise RuntimeError(f"Could not record {name} process identity; launch cancelled.")


def stop_owned(run: dict) -> None:
    # Close the companion first; the bridge observes EOF and releases injected inputs.
    for name in ("program_service", "companion", "emulator"):
        process = run.get("processes", {}).get(name)
        if process and same_process(process):
            os.kill(process["pid"], signal.SIGTERM)
            print(f"Stopped this session's {name} (pid {process['pid']}).")


def stop(play_dir: Path) -> None:
    run_file = play_dir / "run.json"
    if not run_file.exists():
        print("No managed hack session is recorded. Other mGBA processes were left untouched.")
        return
    run = json.loads(run_file.read_text())
    stop_owned(run)
    run["stopped_at_utc"] = datetime.now(timezone.utc).isoformat()
    write_json(run_file, run)
    print(f"Saves remain in {play_dir}. No baseline process or save was changed.")


def emulator_command(executable, play_dir, rom, speed=1):
    """Direct binary launch; transient pacing must not use an exec wrapper."""
    if type(speed) is not int or speed not in (1, 2):
        raise ValueError("Emulation speed must be 1 or 2")
    pacing = [] if speed == 1 else ["-C", "fpsTarget=119.45500113921166",
                                  "-C", "audioSync=1", "-C", "videoSync=0", "-C", "frameskip=0"]
    return [str(executable), *pacing, "-C", f"savegamePath={play_dir}",
            "-C", f"savestatePath={play_dir}", str(rom)]


def start(args: argparse.Namespace) -> None:
    play_dir = args.play_dir
    native_offline = getattr(args, "native_offline", False)
    dynamic_projects=getattr(args,"dynamic_projects",None)
    segmented_projects=bool(getattr(args,"segmented_projects",False))
    if segmented_projects and not dynamic_projects:raise RuntimeError("--segmented-projects requires explicit --dynamic-projects mode")
    project_port=getattr(args,"project_port",8770)
    if dynamic_projects not in (None,"fixture","sdk-fixture","live-qualification"):
        raise ValueError("Unsupported dynamic project mode")
    project_model=getattr(args,"project_model",None)
    project_max_attempts=getattr(args,"project_max_attempts",None)
    project_live_config=getattr(args,"project_live_config",None)
    if dynamic_projects=="live-qualification":
        if (not isinstance(project_model,str) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,160}",project_model)
            or type(project_max_attempts) is not int or not 1<=project_max_attempts<=1024):
            raise ValueError("Live project qualification requires explicit --project-model and --project-max-attempts (1..1024)")
        if project_live_config is None:
            raise ValueError("Live project qualification requires explicit --project-live-config")
    elif project_model is not None or project_max_attempts is not None or project_live_config is not None:
        raise ValueError("Project model and attempts require explicit live-qualification mode")
    if dynamic_projects and (not 1024<=project_port<=65535 or project_port==args.port
            or getattr(args,"voice_mode","off")!="off" and project_port==args.voice_port):
        raise ValueError("Dynamic project service needs a distinct port between 1024 and 65535")
    emulation_speed = getattr(args, "emulation_speed", 1)
    if emulation_speed != 1 and not native_offline:
        raise ValueError("Accelerated verification requires explicit native offline mode")
    if native_offline and (args.mode != "fixture" or getattr(args, "voice_mode", "off") != "off"):
        raise ValueError("Native offline mode cannot enable inference or voice")
    npc_runtime = getattr(args, "npc_runtime", "legacy")
    npc_personalities = getattr(args, "npc_personalities", None)
    if (npc_runtime == "shared") != bool(npc_personalities):
        raise ValueError("Shared NPC runtime requires an explicit personality catalog")
    if npc_runtime == "shared" and native_offline:
        raise ValueError("Shared NPC runtime requires the host companion")
    npc_live_config=getattr(args,"npc_live_config",None)
    if npc_runtime=="shared" and args.mode=="openrouter":
        from companion.npc_live import NpcLiveConfig
        if not npc_live_config or not dynamic_projects:
            raise ValueError("Shared live NPC runtime requires --npc-live-config and fresh dynamic project context")
        live_envelope=NpcLiveConfig.load(npc_live_config)
        if live_envelope.model!=args.model:
            raise ValueError("Shared live NPC model must match its explicit price envelope")
    elif npc_live_config:
        raise ValueError("NPC live configuration requires shared OpenRouter mode")
    if npc_personalities:
        from game_agents.npc_personality import PersonalityCatalog
        catalog = PersonalityCatalog.load(npc_personalities)
        if catalog.world_id != "local-world":
            raise ValueError("Shared NPC personality catalog belongs to another world")
    settings_path = getattr(args, "settings", None) or play_dir / "settings.json"
    settings_snapshot = None if native_offline else SettingsStore(settings_path).require_runtime(
        mode=args.mode, voice_mode=getattr(args, "voice_mode", "off"))
    if dynamic_projects == "live-qualification":
        from companion.planner_live import configured_permission
        from companion.credentials import resolve_runtime_key
        project_settings = SettingsStore(settings_path)
        project_settings.require_runtime(mode="openrouter")
        project_key = resolve_runtime_key(project_settings, "openrouter")
        project_envelope, _ = configured_permission(settings_path=settings_path,
            config_path=project_live_config, api_key=project_key, model=project_model)
        del project_key
    run_file = play_dir / "run.json"
    if run_file.exists():
        run = json.loads(run_file.read_text())
        if any(same_process(process) for process in run.get("processes", {}).values()):
            raise RuntimeError("A managed hack session is already running. Save in-game, then use make stop before launching another.")
    manifest_path = getattr(args, "build_dir", ARTIFACTS) / "build.json"
    if not manifest_path.is_file():
        raise RuntimeError("Hack build missing; run make build-hack first.")
    manifest = json.loads(manifest_path.read_text())
    if run_file.exists():
        prior = json.loads(run_file.read_text())
        if (prior.get("adventure_id") or manifest.get("adventure_id")) and prior.get("rom_sha256") != manifest.get("rom_sha256"):
            raise RuntimeError("This directory belongs to a different retained adventure ROM. Use a new --play-dir; its ROM, save and evidence were left unchanged.")
    rom_language = manifest.get("language", "pt-BR")
    if rom_language not in {"en", "en-US", "pt-BR"}:
        raise RuntimeError("Unsupported ROM language; rebuild the hack.")
    language = "native-save" if native_offline else SettingsStore(settings_path).dialogue_language(getattr(args, "language", None))
    if manifest.get("exit_code") != 0:
        raise RuntimeError("The latest hack build failed; run make build-hack successfully before playing.")
    for filename in ("pokeemerald.gba", "pokeemerald.elf"):
        artifact = manifest["artifacts"][filename]
        if digest(Path(artifact["path"])) != artifact["sha256"]:
            raise RuntimeError(f"Build artifact identity mismatch: {filename}; rebuild the hack.")
    if dynamic_projects:
        from companion.project_launch import project_config
        project_config(manifest,port=project_port,branch="0"*32,session="0"*32,segmented=segmented_projects)
    mailbox = manifest.get("symbols", {}).get("gAiBridgeMailbox")
    if not isinstance(mailbox, int) or not 0x02000000 <= mailbox < 0x02040000:
        raise RuntimeError("Hack ELF has no expected EWRAM gAiBridgeMailbox symbol; rebuild the AI-enabled source.")
    individual_mailbox = manifest.get("symbols", {}).get("gAuroraIndividualMailbox")
    if individual_mailbox is not None and not 0x02000000 <= individual_mailbox <= 0x02040000 - 2164:
        raise RuntimeError("Invalid individual mailbox in build manifest.")
    settings_mailbox = manifest.get("symbols", {}).get("gHelixSettingsMailbox")
    lab_mailbox = manifest.get("symbols", {}).get("gHelixLabMailbox")
    if lab_mailbox is not None and (type(lab_mailbox) is not int
            or not 0x02000000 <= lab_mailbox <= 0x02040000 - 92):
        raise RuntimeError("Invalid laboratory mailbox in build manifest.")
    settings_abi = manifest.get("symbols", {}).get("gHelixSettingsAbi")
    if settings_mailbox is not None and (type(settings_mailbox) is not int
            or not 0x02000000 <= settings_mailbox <= 0x02040000 - 48):
        raise RuntimeError("Invalid settings mailbox in build manifest.")
    if settings_mailbox is not None:
        rom_data = Path(manifest["artifacts"]["pokeemerald.gba"]["path"]).read_bytes()
        if (type(settings_abi) is not int or settings_abi % 2
                or not 0x08000000 <= settings_abi <= 0x0A000000 - 4
                or rom_data[settings_abi - 0x08000000:settings_abi - 0x08000000 + 4] != b"\x01\x00\x30\x00"):
            raise RuntimeError("Unsupported settings ABI; rebuild this ROM before loading the 48-byte adapter.")
    app = Path(os.environ.get("MGBA_APP", "/Applications/mGBA.app"))
    executable = app / "Contents/MacOS/mGBA"
    if not executable.is_file():
        raise RuntimeError(f"mGBA missing: {executable}; install with brew install --cask mgba-app.")
    if args.mode == "openrouter":
        if not (args.model or os.environ.get("OPENROUTER_MODEL")):
            raise RuntimeError("Live mode needs an explicit OPENROUTER_MODEL (or --model).")
        if not os.environ.get("OPENROUTER_API_KEY"):
            from companion.credentials import CredentialStore
            # Metadata only. The companion resolves the chosen key into its own
            # memory after consent; no credential is copied into emulator argv/env.
            if CredentialStore(settings_path.parent).status()["openrouter"] != "present":
                raise RuntimeError("Live mode needs an explicit OpenRouter key in the environment or this play directory's optional Keychain entry.")
    runtime_python = None if native_offline and not dynamic_projects else companion_python()
    if dynamic_projects:
        with socket.socket() as check:
            try:check.bind(("127.0.0.1",project_port))
            except OSError as error:raise RuntimeError(f"Project port {project_port} is occupied; stop its owner or pass --project-port.") from error
    if not native_offline:
        with socket.socket() as check:
            check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                check.bind(("127.0.0.1", args.port))
            except OSError as error:
                raise RuntimeError(f"Port {args.port} is occupied; stop its owner or pass --port.") from error
    save = play_dir / "emerald-hack.sav"
    if args.save_seed and save.exists():
        raise RuntimeError(f"Refusing to replace existing save {save}; use a new isolated --play-dir.")
    if args.save_seed and not args.save_seed.is_file():
        raise RuntimeError(f"Save seed missing: {args.save_seed}")
    play_dir.mkdir(parents=True, exist_ok=True)
    project_branch=None
    if dynamic_projects:
        from companion.project_launch import persistent_project_branch
        project_branch=persistent_project_branch(play_dir,manifest["rom_sha256"])
    save_id = None if native_offline else save_identity(play_dir)
    memory_db = play_dir / "memory.sqlite3"
    rom = play_dir / "emerald-hack.gba"
    verified_copy(Path(manifest["artifacts"]["pokeemerald.gba"]["path"]), rom, manifest["rom_sha256"])
    if args.save_seed:
        shutil.copy2(args.save_seed, save)
    bootstrap = play_dir / "bridge-bootstrap.lua"
    session = uuid.uuid4().hex
    npc_bootstrap = ""
    if npc_runtime == "shared" and dynamic_projects:
        from companion.project_launch import npc_context_bootstrap
        npc_bootstrap = npc_context_bootstrap(ROOT, manifest)
    bootstrap.write_text("-- Generated by make play-hack for this exact ROM.\n"
                         + npc_bootstrap
                         + "BRIDGE_CONFIG = {\n"
                         + f"  mailbox = {mailbox},\n  port = {args.port},\n"
                         + (f"  conversation_active = {manifest['symbols']['gAiBridgeConversationActive']},\n"
                            if 'gAiBridgeConversationActive' in manifest['symbols'] else "")
                         + (f"  individual_mailbox = {individual_mailbox},\n" if individual_mailbox is not None else "")
                         + (f"  lab_mailbox = {lab_mailbox},\n" if lab_mailbox is not None else "")
                         + (f"  settings_mailbox = {settings_mailbox},\n  settings_abi = {settings_abi},\n" if settings_mailbox is not None else "")
                         + f"  rom_crc32 = {json.dumps(manifest['rom_crc32'])},\n  session = {json.dumps(session)},\n"
                         + "}\n"
                         + f"dofile({json.dumps(str(ROOT / 'bridge/bridge.lua'))})\n"
                         + (f"dofile({json.dumps(str(ROOT / 'bridge/individual.lua'))})\n" if individual_mailbox is not None else "")
                         + (f"dofile({json.dumps(str(ROOT / 'bridge/settings.lua'))})\n" if settings_mailbox is not None else "")
                         + (f"dofile({json.dumps(str(ROOT / 'bridge/lab.lua'))})\n" if lab_mailbox is not None else ""))
    if native_offline:
        bootstrap.write_text("-- Authored ROM mode; explicit local project bridges follow.\n" if dynamic_projects
                             else "-- Native offline session: no host bridges loaded.\n")
    project_command=None
    project_metadata=None
    if dynamic_projects:
        from companion.project_launch import bootstrap_text
        branch=project_branch
        configs=project_config(manifest,port=project_port,branch=branch,segmented=segmented_projects,session=session)
        with bootstrap.open("a") as stream:
            stream.write("\n-- Explicit local dynamic project host.\n"+bootstrap_text(ROOT,configs))
        project_store=play_dir/"projects"/"programs.sqlite3"
        project_command=[str(runtime_python),"-m","companion.quest_program_service","--candidate-build",str(manifest_path.resolve()),
            {"sdk-fixture":"--director-qualification","fixture":"--fixture-qualification",
             "live-qualification":"--live-director-qualification"}[dynamic_projects],
            "--store",str(project_store),"--port",str(project_port)]
        if segmented_projects:project_command.append("--segmented-projects")
        if npc_runtime == "shared" and dynamic_projects in {"sdk-fixture", "live-qualification"}:
            project_command.extend(["--npc-project-store", str(project_store.with_suffix(".npc-projects.sqlite")),
                                    "--npc-project-branch", branch])
        if dynamic_projects=="live-qualification":
            project_command.extend(["--model",project_model,"--max-external-attempts",str(project_max_attempts),
                "--live-config", str(project_live_config.resolve()), "--settings", str(settings_path.resolve())])
        project_metadata={"mode":dynamic_projects,"segmented":segmented_projects,"branch":branch,"store":str(project_store),"port":project_port,
                          "build_sha256":manifest["rom_sha256"],"paid_provider":dynamic_projects=="live-qualification"}
        if dynamic_projects=="live-qualification":
            project_metadata.update(model=project_model,max_external_attempts=project_max_attempts,native_release=False,
                budget_id=project_envelope.budget_id, max_total_usd=project_envelope.max_total_usd,
                max_requests=project_envelope.max_requests, reserved_nanos_per_request=project_envelope.reserve_nanos)
    run = {"native_offline": native_offline, "session": session, "mode": args.mode, "runtime": "native-offline" if native_offline else "local", "orchestration": None if native_offline else "langgraph",
           "language": language, "rom_language": rom_language,
           "save_id": save_id, "memory_db": str(memory_db),
           "model": (args.model or os.environ.get("OPENROUTER_MODEL")) if args.mode == "openrouter" else "fixture-v1",
           "started_at_utc": datetime.now(timezone.utc).isoformat(),
           "settings": None if native_offline else str(settings_path.resolve()), "settings_revision": None if native_offline else settings_snapshot["revision"],
           "host_timezone": None if native_offline else settings_snapshot["observed"]["timezone"],
           "rom_sha256": manifest["rom_sha256"], "bootstrap": str(bootstrap), "port": args.port, "processes": {}}
    if project_metadata:
        run["dynamic_projects"]=project_metadata
        if native_offline:run["runtime"]="native-with-local-projects"
    if manifest.get("adventure_id"):
        run.update(adventure_id=manifest["adventure_id"],
                   adventure_package_sha256=manifest["adventure_package_sha256"])
    companion_command = [str(runtime_python), "-m", "companion", "--mode", args.mode, "--host", "127.0.0.1",
                         "--port", str(args.port), "--log", str(play_dir / "companion.jsonl"),
                         "--settings", str(settings_path.resolve()),
                         "--save-id", save_id, "--memory-db", str(memory_db)]
    if getattr(args, "language", None) is not None:
        companion_command.extend(["--language", args.language])
    if npc_runtime == "shared":
        companion_command.extend(["--npc-runtime", "shared", "--npc-personalities", str(npc_personalities.resolve())])
        if npc_live_config:
            companion_command.extend(["--npc-live-config",str(npc_live_config.resolve())])
        if dynamic_projects:
            companion_command.extend(["--npc-context-store",str(project_store.with_suffix(".contexts.sqlite")),"--npc-context-programs",str(project_store),
                "--npc-context-history",str(project_store.with_suffix(".history.sqlite")),
                "--npc-context-build",manifest["rom_sha256"],"--npc-context-branch",branch,"--npc-context-session",session])
            if dynamic_projects in {"sdk-fixture", "live-qualification"}:
                companion_command.extend(["--npc-project-store",str(project_store.with_suffix(".npc-projects.sqlite"))])
        run["orchestration"], run["model"] = "deepagents-shared", args.model if args.mode=="openrouter" else "fixture/helix-npc"
    if args.model:
        companion_command.extend(["--model", args.model])
    if getattr(args, "trainer_db", None):
        companion_command.extend(["--trainer-db", str(args.trainer_db.resolve()), "--trainer-id", args.trainer_id])
    if getattr(args, "voice_mode", "off") != "off":
        companion_command.extend(["--voice-mode", args.voice_mode, "--voice-port", str(args.voice_port),
                                  "--voice-max-turns", str(args.voice_max_turns)])
        if args.voice_retention_reviewed:
            companion_command.append("--voice-retention-reviewed")
    try:
        if project_command:
            with (play_dir/"program-service.log").open("a") as log:
                program_service=subprocess.Popen(project_command,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
            run["processes"]["program_service"]=record_process(program_service,"project service")
            write_json(run_file,run)
            deadline=time.monotonic()+10
            while True:
                if program_service.poll() is not None:raise RuntimeError(f"Project service exited; inspect {play_dir/'program-service.log'}.")
                try:
                    with socket.create_connection(("127.0.0.1",project_port),timeout=.1):break
                except OSError:
                    if time.monotonic()>=deadline:raise RuntimeError(f"Project service did not start; inspect {play_dir/'program-service.log'}.")
                    time.sleep(.05)
        if not native_offline:
            with (play_dir / "companion-console.log").open("a") as log:
                companion = subprocess.Popen(companion_command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
            run["processes"]["companion"] = record_process(companion, "companion")
            write_json(run_file, run)
            deadline = time.monotonic() + (30 if npc_runtime=="shared" else 5)
            while True:
                if companion.poll() is not None:
                    raise RuntimeError(f"Companion exited; inspect {play_dir / 'companion-console.log'}.")
                try:
                    with socket.create_connection(("127.0.0.1", args.port), timeout=0.1):
                        break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError(f"Companion did not start listening; inspect {play_dir / 'companion-console.log'}.")
                    time.sleep(0.05)
        # Launch the executable as a separate process; `open -a` can reuse a user's window.
        with (play_dir / "mgba.log").open("a") as log:
            emulator = subprocess.Popen(emulator_command(executable, play_dir, rom, emulation_speed),
                                        cwd=play_dir, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                        start_new_session=True, restore_signals=False)
            # Preserve Python's ignored SIGPIPE in this owned emulator. mGBA's
            # Lua socket may write during peer shutdown; it must return an error
            # instead of terminating the game. This changes no global setting.
        run["processes"]["emulator"] = record_process(emulator, "mGBA")
        run["emulation_speed"] = emulation_speed
        write_json(run_file, run)
        time.sleep(0.4)
        if emulator.poll() is not None:
            raise RuntimeError(f"mGBA exited immediately; inspect {play_dir / 'mgba.log'}.")
        write_json(run_file, run)
    except BaseException:
        stop_owned(run)
        run["launch_failed_at_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(run_file, run)
        raise
    if native_offline and not dynamic_projects:
        print(f"Started native offline Helix. No companion service or bridge is running.\nSaves: {play_dir}\nSave normally before stopping this session.")
        return
    if dynamic_projects:
        qualifier="bounded external model qualification; provisional native capabilities" if dynamic_projects=="live-qualification" else "local host, no paid provider"
        print(f"Dynamic projects: {dynamic_projects}; {qualifier}. Accepted programs and branch remain in {play_dir/'projects'}. ")
    print(f"Started the hack in its own mGBA window ({args.mode} mode).\nSaves: {play_dir}\n"
          f"Load the Lua bridge once: Tools → Scripting → File → Load script → {bootstrap}\n"
          "This mGBA version has no command-line script loader. The NPC uses authored fallback until the bridge is loaded.\n"
          "Save in-game before make stop. The existing baseline window remains independent.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-offline", action="store_true", help="Run authored ROM gameplay without GBA1 companion; optional --dynamic-projects starts its explicit local project host")
    parser.add_argument("--segmented-projects",action="store_true",help="Explicit version2 multi-segment project qualification; requires matching native build")
    parser.add_argument("--dynamic-projects",choices=("fixture","sdk-fixture","live-qualification"),help="Explicit pinned candidate project host; fixture modes are offline, live qualification requires explicit model and attempt cap")
    parser.add_argument("--project-live-config",type=Path,help="Explicit immutable planner provider, rates and total USD envelope")
    parser.add_argument("--project-model",help="Explicit model for provisional live project qualification")
    parser.add_argument("--project-max-attempts",type=int,help="Persistent live project dispatch cap (1..1024)")
    parser.add_argument("--project-port",type=int,default=8770)
    parser.add_argument("--mode", choices=("fixture", "openrouter"), default="fixture")
    parser.add_argument("--emulation-speed", type=int, choices=(1, 2), default=1,
                        help="Transient native-offline verification pacing; default 1, no persisted setting")
    parser.add_argument("--model")
    parser.add_argument("--npc-runtime", choices=("legacy", "shared"), default="legacy")
    parser.add_argument("--npc-personalities", type=Path, help="Explicit pinned shared NPC personality catalog")
    parser.add_argument("--npc-live-config",type=Path,help="Explicit immutable price and currency envelope for shared live NPC qualification")
    parser.add_argument("--language", choices=("en", "en-US", "pt-BR"), help="Explicit dialogue override; default follows host settings")
    parser.add_argument("--settings", type=Path, help="Local preferences JSON; defaults to play-dir/settings.json")
    parser.add_argument("--trainer-db", type=Path)
    parser.add_argument("--trainer-id")
    parser.add_argument("--voice-mode", choices=("off", "fixture", "live"), default="off")
    parser.add_argument("--voice-port", type=int, default=8766)
    parser.add_argument("--voice-max-turns", type=int, default=3)
    parser.add_argument("--voice-retention-reviewed", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--play-dir", "--directory", type=Path, default=PLAY, help="Isolated ROM/save/log directory")
    parser.add_argument("--save-seed", type=Path, help="Copy an existing save only when the target has no save")
    parser.add_argument("--build-dir", type=Path, default=ARTIFACTS,
                        help="Retained build directory; defaults to the legacy adventure")
    parser.add_argument("--stop", action="store_true")
    args = parser.parse_args()
    args.play_dir = args.play_dir.resolve()
    if args.play_dir in (ROOT / ".local/play", ROOT / ".local/baseline", ARTIFACTS, ROOT, ROOT / "game"):
        parser.error("--play-dir must be a separate directory, away from preserved baseline/build/source files")
    if not 1024 <= args.port <= 65535:
        parser.error("--port must be between 1024 and 65535")
    if bool(args.trainer_db) != bool(args.trainer_id):
        parser.error("--trainer-db and --trainer-id must be selected together")
    if args.voice_mode != "off" and (not 1024 <= args.voice_port <= 65535 or args.voice_port == args.port):
        parser.error("--voice-port must be a distinct port between 1024 and 65535")
    if not 1 <= args.voice_max_turns <= 20:
        parser.error("--voice-max-turns must be between 1 and 20")
    if args.stop:
        stop(args.play_dir)
    else:
        start(args)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, KeyError, json.JSONDecodeError) as error:
        raise SystemExit(str(error)) from error
