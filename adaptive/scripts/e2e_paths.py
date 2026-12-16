"""Static-map routes for ordinary-input emulator checks; never writes game RAM."""
from collections import deque
import json
from pathlib import Path
import struct

GAME = Path(__file__).resolve().parents[1] / "game"


def walk_map(run, name: str, target: tuple[int, int]):
    """Walk ground tiles, stopping at battles/scripts for the caller to handle.

    Observed collisions cause bounded replanning; dynamic story effects are
    never bypassed. Routes may cross grass and trigger normal wild encounters.
    """
    data = json.loads((GAME / "data/maps" / name / "map.json").read_text())
    layouts = json.loads((GAME / "data/layouts/layouts.json").read_text())["layouts"]
    layout = next(item for item in layouts if item["id"] == data["layout"])
    raw = (GAME / layout["blockdata_filepath"]).read_bytes()
    width, height = layout["width"], layout["height"]
    blocked = {(o["x"], o["y"]) for o in data["object_events"] if o["flag"] == "0"}
    expected_map = run.map_of(run.emu.state())
    directions = (("UP", 0, -1), ("LEFT", -1, 0), ("RIGHT", 1, 0), ("DOWN", 0, 1))
    def passable(position):
        x, y = position
        if not (0 <= x < width and 0 <= y < height) or position in blocked:
            return False
        tile = struct.unpack_from("<H", raw, 2 * (y * width + x))[0]
        return tile & 0x0C00 == 0 and tile >> 12 in (0, 3, 4)
    for _ in range(200):
        state = run.emu.state()
        run.require(run.map_of(state) == expected_map and run.free(state), "Map route interrupted by battle, story or warp")
        start = (state["x"], state["y"])
        if start == target:
            return
        queue, paths = deque([start]), {start: []}
        while queue and target not in paths:
            pos = queue.popleft()
            for key, dx, dy in directions:
                nxt = (pos[0] + dx, pos[1] + dy)
                if nxt not in paths and passable(nxt):
                    paths[nxt] = paths[pos] + [(key, nxt)]
                    queue.append(nxt)
        if target not in paths:
            raise ValueError(f"No walkable route on {name} from {start} to {target}")
        key, nxt = paths[target][0]
        after = run.press(key)
        if run.free(after) and (after["x"], after["y"]) == start:
            # Turning on ice/at a wall or a moving NPC gets one fresh attempt.
            after = run.press(key)
            if run.free(after) and (after["x"], after["y"]) == start:
                blocked.add(nxt)
    raise TimeoutError(f"Route exceeded bounded steps on {name}")
