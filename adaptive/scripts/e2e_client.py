"""Bounded control of our test-only mGBA Lua adapter; no memory writes."""
from __future__ import annotations

import json
from pathlib import Path
import time


class Emulator:
    def __init__(self, directory: Path):
        self.directory = directory
        self.sequence = max(int(time.time() * 1000), self.state().get("command", 0) + 1)

    def state(self) -> dict:
        for attempt in range(5):
            try:
                return json.loads((self.directory / "state.json").read_text())
            except (OSError, json.JSONDecodeError):
                if attempt < 4:
                    time.sleep(0.01)  # Observer may be between truncate/write.
        return {}

    def wait(self, predicate, timeout=10, description="game state"):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.state()
            if predicate(state):
                return state
            time.sleep(0.05)
        raise TimeoutError(f"Timed out waiting for {description}: {self.state()}")

    def command(self, operation, argument="", frames=8):
        self.sequence = max(self.sequence, self.state().get("command", 0)) + 1
        line = f"{self.sequence}|{operation}|{argument}|{frames}\n"
        temporary = self.directory / "command.tmp"
        temporary.write_text(line)
        temporary.replace(self.directory / "command.txt")
        result = self.wait(lambda s: s.get("command") == self.sequence and not s.get("busy"), description=line.strip())
        with (self.directory / "inputs.jsonl").open("a") as stream:
            stream.write(json.dumps({"at":time.time(), "command":line.strip(), "state":result}) + "\n")
        return result

    def press(self, key, frames=8):
        return self.command("press", key, frames)

    def capture(self, name):
        return self.command("capture", name)

    def advance(self, frames=30):
        start = self.state()["frame"]
        return self.wait(lambda s:s.get("frame", 0) >= start + frames, description=f"{frames} frames")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("operation", choices=["state", "press", "capture", "reset", "release", "disconnect", "connect", "settingsdisconnect", "settingsconnect"])
    parser.add_argument("argument", nargs="?", default="")
    parser.add_argument("frames", nargs="?", type=int, default=8)
    args = parser.parse_args()
    emulator = Emulator(args.directory)
    print(json.dumps(emulator.state() if args.operation == "state" else emulator.command(args.operation, args.argument, args.frames)))
