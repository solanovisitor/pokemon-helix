#!/usr/bin/env python3
"""Inspect or edit local Helix preferences; no account signup or provider calls."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from companion.settings import SettingsError, SettingsStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, default=Path(".local/play-helix/settings.json"),
                        help="Separate host JSON; select the launcher's play directory")
    subcommands = parser.add_subparsers(dest="command")
    subcommands.add_parser("status", help="Read-only; absent preferences use safe defaults without writing")
    edit = subcommands.add_parser("set", help="Atomic local preference change; never invokes a provider")
    edit.add_argument("--revision", type=int, required=True, help="Current status revision (0 if missing)")
    edit.add_argument("--connectivity", choices=("offline", "ask"))
    edit.add_argument("--voice", choices=("off", "on"))
    edit.add_argument("--microphone", choices=("disabled", "ask"))
    edit.add_argument("--timezone", help="auto or a validated IANA zone, e.g. America/Sao_Paulo")
    edit.add_argument("--language", choices=("en-US", "pt-BR"))
    args = parser.parse_args()
    try:
        store = SettingsStore(args.settings)
        if args.command == "set":
            changes = {}
            if args.connectivity is not None:
                changes["connectivity"] = args.connectivity
            if args.voice is not None:
                changes["voice_enabled"] = args.voice == "on"
            if args.microphone is not None:
                changes["microphone"] = args.microphone
            if args.timezone is not None:
                changes["timezone"] = {"mode": "auto", "iana": None} if args.timezone == "auto" else {"mode": "manual", "iana": args.timezone}
            if args.language is not None:
                changes["language"] = args.language
            result = store.update(changes, expected_revision=args.revision)
        else:
            result = store.snapshot()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (SettingsError, OSError):
        # Do not reflect malformed JSON, arbitrary paths or private supplied data.
        parser.error("Setup failed. Check the settings file, current revision and supported options; no account or provider was started.")


if __name__ == "__main__":
    main()
