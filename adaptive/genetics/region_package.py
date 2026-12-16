"""Bounded fixture regions translated to native maps through the existing queue.

No model output is executable. Only the fixed Helix field-research interaction
catalog is supported, and no action admits a Pokemon, changes XP or unlocks a
birth. Geometry generation, package review and compiled playability are separate.
"""
from __future__ import annotations

from collections import deque
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import time

from genetics.batches import BatchQueue
from genetics.adventure_package import publish
from genetics.primers import canonical, digest, hash_id

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "helix-region-native-v1"
CONVERTER = "helix-native-map-converter-v1"
ACTIONS = {kind: "HelixRegion_EventScript_" + kind.title() for kind in (
    "guide", "return", "researcher", "shelter", "exposure", "villager", "sign", "care")}
UTILITY_ACTIONS = {"utility_site_wall": "HelixRegion_EventScript_UtilityWall",
                   "utility_site_reeds": "HelixRegion_EventScript_UtilityReeds"}
UTILITY_SITES = [{"id": "helix-field-utility-" + label, "kind": "utility_site_" + label,
                  "x": x, "y": y, "script": UTILITY_ACTIONS["utility_site_" + label]}
                 for label, x, y in (("wall", 8, 8), ("reeds", 6, 21))]
ACTION_PAGES = {"guide": [0], "return": [1], "researcher": [2, 3, 10, 11, 12, 13, 18, 20, 21, 22],
                "shelter": [4, 6, 7, 9], "exposure": [5, 6, 8, 9], "villager": [16], "sign": [17], "care": []}
UTILITY_PAGES = {"villager": [15, 23, 24, 25, 33, 35],
                 **{kind: [15, *range(24, 35), 36] for kind in UTILITY_ACTIONS}}
RESEARCH = {"variable": 0x40FF, "marker": 0x5200,
            "valid_values": [0, 0x5201, 0x5203, 0x5205, 0x5207, 0x520F],
            "flags": {"started": 1, "shelter": 2, "exposure": 4, "complete": 8},
            "preconditions": ["ivo_investigation_complete", "existing_healthy_companion"],
            "reward": "persistent_discovery_only", "cancel": "no_write", "replay": "no_new_effect",
            "birth_admission": False, "breeding_xp": 0}
PREDECESSOR = {"region_id": "helix-field-v1", "revision": 1,
               "package_sha256": "e76ec2769ba43df3895a1be01d95097d634ec66d9c1fbef6e545900f28f38b01",
               "content_sha256": "97fd00e195fbdd54ba68d2ef8820ac76a787db8d5e124375667b7072b309293e",
               "compatibility": "helix-field-utility-v1"}
UTILITY = {"variable": 0x40FF, "research_mask": 0xF,
           "additional_valid_values": [0x521F, 0x523F, 0x525F],
           "states": {"offered": 0x521F, "installed_wall": 0x523F, "installed_reeds": 0x525F},
           "preconditions": ["field_guide_complete", "existing_healthy_companion"],
           "effect": "one_regional_water_bench", "relocation": "explicit_confirmation",
           "cancel": "no_write", "replay": "no_new_effect", "unknown_values": "preserve_and_refuse",
           "birth_admission": False, "breeding_xp": 0, "items": 0, "money": 0}


def versions(fixture):
    """Keep accepted v1 packages/results byte-identical when adding v2."""
    if fixture["schema_version"] == 2:
        return "helix-region-native-v2", "helix-native-map-converter-v2"
    return SCHEMA, CONVERTER


def validate_predecessor(fixture):
    """One reviewed extension of one pinned predecessor, not general upgrades."""
    require(canonical(fixture["predecessor"]) == canonical(PREDECESSOR), "Unsupported exact region predecessor")
    require(canonical(fixture["utility"]) == canonical(UTILITY), "Unsupported regional utility effects")
    before = json.loads((ROOT / "data/regions/helix-field-v1.json").read_bytes())
    require(digest(before) == PREDECESSOR["content_sha256"], "Pinned predecessor content changed")
    require(fixture["region_id"] == before["region_id"] and fixture["revision"] == 2,
            "Utility extension cannot replace region identity/revision")
    for key in ("package_sha256", "entry", "external_maps"):
        require(fixture[key] == before[key], "Utility extension changed retained " + key)
    require([m["name"] for m in fixture["maps"]] == [m["name"] for m in before["maps"]],
            "Utility extension changed retained map IDs/order")
    for old, new in zip(before["maps"], fixture["maps"]):
        if old["name"] != "HelixFieldVillage":
            require(new == old, "Utility extension changed retained trail/post")
            continue
        for key in old.keys() - {"grid", "events", "map_json"}:
            require(new[key] == old[key], "Utility extension changed retained village " + key)
        require(new["events"][:len(old["events"])] == old["events"], "Utility extension changed retained event IDs/actions")
        additions = new["events"][len(old["events"]):]
        require(additions == UTILITY_SITES, "Utility extension changed fixed site IDs/placements/actions")
        native, prior = new["map_json"], old["map_json"]
        require({k: v for k, v in native.items() if k != "bg_events"}
                == {k: v for k, v in prior.items() if k != "bg_events"},
                "Utility extension changed retained map IDs/header/objects/warps")
        require(native["bg_events"][:len(prior["bg_events"])] == prior["bg_events"]
                and len(native["bg_events"]) == len(prior["bg_events"]) + 2,
                "Utility extension changed retained background events")
        require(native["bg_events"][len(prior["bg_events"]):]
                == [{"type": "sign", "x": e["x"], "y": e["y"], "elevation": 0,
                     "player_facing_dir": "BG_EVENT_PLAYER_FACING_ANY", "script": e["script"]} for e in UTILITY_SITES],
                "Utility extension changed native site placement/approach")
        allowed = {(e["x"], e["y"]) for e in additions}
        for y, row in enumerate(old["grid"]):
            for x, tile in enumerate(row):
                require(new["grid"][y][x] == (0x0403 if (x, y) in allowed else tile),
                        "Utility extension changed geometry outside reviewed sites")
    return {"compatibility": PREDECESSOR["compatibility"], "predecessor": PREDECESSOR,
            "retained_map_addresses": [[m["group"], m["number"]] for m in before["maps"]],
            "retained_event_ids": [e["id"] for m in before["maps"] for e in m["events"]],
            "research_values_preserved": RESEARCH["valid_values"], "unknown_values": "preserve_and_refuse",
            "individual_package_unchanged": True, "general_region_upgrades": False}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def keys(value, required, optional=()):
    require(isinstance(value, dict) and set(required) <= value.keys()
            and not value.keys() - set(required) - set(optional), "Unknown or missing region fields")


def number(value, low, high, name):
    require(type(value) is int and low <= value <= high, "Invalid " + name)


def name(value, pattern, label):
    require(isinstance(value, str) and re.fullmatch(pattern, value) is not None, "Invalid " + label)


def xy(value, width, height):
    keys(value, ("x", "y"))
    number(value["x"], 0, width - 1, "x")
    number(value["y"], 0, height - 1, "y")
    return value["x"], value["y"]


def walkable(block):
    return block & 0xC00 == 0 and block >> 12 in (0, 3, 4)


def flood(grid, start, objects):
    height, width = len(grid), len(grid[0])
    def floor(x, y):
        return 0 <= x < width and 0 <= y < height and walkable(grid[y][x]) and (x, y) not in objects
    require(floor(*start), "Map spawn is blocked")
    seen, queue = {start}, deque([start])
    while queue:
        x, y = queue.popleft()
        for point in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if point not in seen and floor(*point):
                seen.add(point); queue.append(point)
    return seen


def neighbors(point):
    x, y = point
    return ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))


def validate(fixture):
    keys(fixture, ("schema_version", "region_id", "revision", "predecessor", "package_sha256", "entry", "maps", "external_maps"), ("utility",))
    require(type(fixture["schema_version"]) is int and fixture["schema_version"] in (1, 2), "Unsupported region schema")
    extended = fixture["schema_version"] == 2
    require(("utility" in fixture) == extended, "Utility contract requires region schema two")
    actions = ACTIONS | UTILITY_ACTIONS if extended else ACTIONS
    name(fixture["region_id"], r"[a-z][a-z0-9-]{1,63}", "region id")
    number(fixture["revision"], 1, 65535, "revision")
    if not extended:
        require(fixture["predecessor"] is None, "First region has no published region predecessor")
    hash_id(fixture["package_sha256"])
    maps = fixture["maps"]
    require(isinstance(maps, list) and 1 <= len(maps) <= 16, "Unbounded region map count")
    # The trusted Guide/Return scripts expose one route to Oldale in this
    # converter version. More entrances require an explicit new action contract.
    require(isinstance(fixture["external_maps"], list) and len(fixture["external_maps"]) == 1,
            "This region requires one explicit external return route")
    by_name, by_id, addresses, receipts, reachable, summary = {}, {}, set(), set(), {}, []
    layout_ids = set()
    for item in maps:
        keys(item, ("name", "group", "number", "layout", "grid", "border", "map_json", "events", "spawn"))
        name(item["name"], r"Helix[A-Za-z0-9]{1,50}", "native map name")
        require(item["name"] not in by_name, "Duplicate map name")
        number(item["group"], 0, 127, "signed map group")
        number(item["number"], 0, 127, "signed map number")
        address = item["group"], item["number"]
        require(address not in addresses, "Duplicate native map address")
        addresses.add(address); by_name[item["name"]] = item
        layout = item["layout"]
        keys(layout, ("id", "width", "height", "primary_tileset", "secondary_tileset", "border_width", "border_height"))
        name(layout["id"], r"LAYOUT_HELIX_[A-Z0-9_]{1,60}", "layout id")
        require(layout["id"] not in layout_ids, "Duplicate layout id")
        layout_ids.add(layout["id"])
        for field in ("primary_tileset", "secondary_tileset"):
            require(layout[field] in {"gTileset_General", "gTileset_Petalburg", "gTileset_Building", "gTileset_GenericBuilding"}, "Unreviewed tileset")
        width, height = layout["width"], layout["height"]
        number(width, 4, 80, "map width"); number(height, 4, 80, "map height")
        require((width + 15) * (height + 14) <= 10240, "Map exceeds engine tile buffer")
        for field in ("border_width", "border_height"):
            number(layout[field], 1, 4, field)
        require(layout["border_width"] == layout["border_height"] == 2,
                "Emerald layouts use a fixed two-by-two border")
        grid = item["grid"]
        require(isinstance(grid, list) and len(grid) == height
                and all(isinstance(row, list) and len(row) == width for row in grid), "Map grid dimensions differ")
        for tile in [tile for row in grid for tile in row] + item["border"]:
            number(tile, 0, 65535, "metatile block")
        require(len(item["border"]) == layout["border_width"] * layout["border_height"], "Border size differs")
        if (layout["primary_tileset"], layout["secondary_tileset"]) == ("gTileset_Building", "gTileset_GenericBuilding"):
            # Match Emerald's native House1/House2 opaque black exterior. The
            # all-transparent metatile zero exposes underlying BG state and a
            # source preview that fills it black is not evidence of native black.
            require(item["border"] == [1, 1, 1, 1], "Interior border must use native opaque black metatile one")
            require(all(tile & 0x3FF != 0 for row in grid for tile in row), "Transparent interior metatile zero is not a black wall")
        native = item["map_json"]
        keys(native, ("id", "name", "layout", "music", "region", "region_map_section", "requires_flash", "weather", "map_type",
                      "allow_cycling", "allow_escaping", "allow_running", "show_map_name", "battle_scene", "connections",
                      "object_events", "warp_events", "coord_events", "bg_events"))
        require(native["name"] == item["name"] and native["layout"] == layout["id"], "Native map/header mismatch")
        for field in ("id", "music", "region", "region_map_section", "weather", "map_type", "battle_scene"):
            name(native[field], r"[A-Z][A-Z0-9_]{1,90}", field)
        require(native["id"] not in by_id, "Duplicate map constant")
        by_id[native["id"]] = item
        for field in ("requires_flash", "allow_cycling", "allow_escaping", "allow_running", "show_map_name"):
            require(type(native[field]) is bool, "Invalid native boolean")
        for field, bound in (("object_events", 12), ("warp_events", 16), ("coord_events", 0), ("bg_events", 16)):
            require(isinstance(native[field], list) and len(native[field]) <= bound, "Unsupported native event count")
        require(native["connections"] is None or (isinstance(native["connections"], list) and len(native["connections"]) <= 4), "Unsupported connection count")
        events = item["events"]
        require(isinstance(events, list) and len(events) <= 28, "Unbounded typed events")
        for event in events:
            keys(event, ("id", "kind", "x", "y", "script"))
            name(event["id"], r"[a-z][a-z0-9-]{1,70}", "stable event id")
            require(event["id"] not in receipts, "Reused event receipt id")
            receipts.add(event["id"])
            require(event["kind"] in actions and event["script"] == actions[event["kind"]], "Unsupported event action")
            xy({k: event[k] for k in ("x", "y")}, width, height)
        typed = {(e["x"], e["y"], e["script"]) for e in events}
        require(len({(e["x"], e["y"]) for e in events}) == len(events), "Overlapping typed events")
        actual, occupied = set(), set()
        for event in native["object_events"] + native["bg_events"]:
            point = xy({k: event[k] for k in ("x", "y")}, width, height)
            number(event["elevation"], 0, 15, "event elevation")
            require(event["script"] in actions.values(), "Unapproved native script")
            actual.add((*point, event["script"]))
        require(len(actual) == len(native["object_events"]) + len(native["bg_events"]), "Duplicate native interaction")
        require(actual == typed, "Typed/native event boundary mismatch")
        for obj in native["object_events"]:
            keys(obj, ("graphics_id", "x", "y", "elevation", "movement_type", "movement_range_x", "movement_range_y", "trainer_type", "trainer_sight_or_berry_tree_id", "script", "flag"), ("local_id",))
            for field in ("graphics_id", "movement_type", "trainer_type"):
                name(obj[field], r"[A-Z][A-Z0-9_]{1,90}", field)
            require(obj["movement_type"] in {"MOVEMENT_TYPE_FACE_UP", "MOVEMENT_TYPE_FACE_DOWN", "MOVEMENT_TYPE_FACE_LEFT", "MOVEMENT_TYPE_FACE_RIGHT"}, "Moving objects need a separate reachability contract")
            require(obj["trainer_type"] == "TRAINER_TYPE_NONE" and obj["flag"] == "0" and obj["trainer_sight_or_berry_tree_id"] == "0", "Region objects may not start battles or mutate flags")
            require(obj["movement_range_x"] == obj["movement_range_y"] == 0, "Moving objects unsupported")
            if "local_id" in obj:
                name(obj["local_id"], r"LOCALID_[A-Z0-9_]{1,70}", "local object id")
            point = obj["x"], obj["y"]
            require(point not in occupied, "Overlapping objects")
            occupied.add(point)
        for event in native["bg_events"]:
            keys(event, ("type", "x", "y", "elevation", "player_facing_dir", "script"))
            require(event["type"] == "sign" and event["player_facing_dir"] in {"BG_EVENT_PLAYER_FACING_ANY", "BG_EVENT_PLAYER_FACING_NORTH", "BG_EVENT_PLAYER_FACING_SOUTH", "BG_EVENT_PLAYER_FACING_EAST", "BG_EVENT_PLAYER_FACING_WEST"}, "Unsupported sign type")
        seen = flood(grid, xy(item["spawn"], width, height), occupied)
        reachable[item["name"]] = seen
        for event in events:
            point = event["x"], event["y"]
            require(any(p in seen for p in neighbors(point)), "Inaccessible interaction: " + event["id"])
        approaches = {"BG_EVENT_PLAYER_FACING_NORTH": (0, 1), "BG_EVENT_PLAYER_FACING_SOUTH": (0, -1),
                      "BG_EVENT_PLAYER_FACING_EAST": (-1, 0), "BG_EVENT_PLAYER_FACING_WEST": (1, 0)}
        for event in native["bg_events"]:
            if event["player_facing_dir"] in approaches:
                dx, dy = approaches[event["player_facing_dir"]]
                require((event["x"] + dx, event["y"] + dy) in seen, "Directional sign has no valid approach")
        summary.append({"name": item["name"], "group": item["group"], "number": item["number"],
                        "width": width, "height": height, "buffer_cells": (width + 15) * (height + 14),
                        "reachable_tiles": len(seen), "objects": len(occupied), "events": len(events)})
    graph = {key: set() for key in by_name}
    for item in maps:
        native, seen = item["map_json"], reachable[item["name"]]
        for warp in native["warp_events"]:
            keys(warp, ("x", "y", "elevation", "dest_map", "dest_warp_id"))
            number(warp["elevation"], 0, 15, "warp elevation")
            point = xy({k: warp[k] for k in ("x", "y")}, item["layout"]["width"], item["layout"]["height"])
            tile = item["grid"][point[1]][point[0]] & 0x3FF
            if item["layout"]["secondary_tileset"] == "gTileset_Petalburg" and tile == 0x287:
                # METATILE_Petalburg_Door_Oldale: TryDoorWarp requires northward
                # input from the square immediately south of the animated door.
                require((point[0], point[1] + 1) in seen, "Door warp has no south approach")
            elif item["layout"]["secondary_tileset"] == "gTileset_GenericBuilding" and tile in (0x208, 0x209):
                require(point in seen, "Inaccessible interior exit warp")
            else:
                raise ValueError("Unreviewed warp metatile behavior")
            require(warp["dest_map"] in by_id, "Dangling region warp")
            name(warp["dest_warp_id"], r"[0-9]{1,3}", "warp index")
            target = by_id[warp["dest_map"]]
            index = int(warp["dest_warp_id"])
            require(index < len(target["map_json"]["warp_events"]), "Missing destination warp")
            back = target["map_json"]["warp_events"][index]
            require(back["dest_map"] == native["id"], "Warp has no return route")
            graph[item["name"]].add(target["name"])
        directions = set()
        for connection in native["connections"] or []:
            keys(connection, ("map", "offset", "direction"))
            direction = connection["direction"]
            require(direction in ("up", "down", "left", "right") and direction not in directions, "Invalid/duplicate connection direction")
            directions.add(direction); number(connection["offset"], -127, 127, "connection offset")
            require(connection["map"] in by_id, "Dangling connection")
            target = by_id[connection["map"]]
            opposite = {"up": "down", "down": "up", "left": "right", "right": "left"}[direction]
            require(any(c == {"map": native["id"], "offset": -connection["offset"], "direction": opposite}
                        for c in target["map_json"]["connections"] or []), "Connection is not reciprocal")
            w, h = item["layout"]["width"], item["layout"]["height"]
            tw, th = target["layout"]["width"], target["layout"]["height"]
            candidates = []
            for x, y in seen:
                if direction == "up" and y == 0: candidates.append((x - connection["offset"], th - 1))
                if direction == "down" and y == h - 1: candidates.append((x - connection["offset"], 0))
                if direction == "left" and x == 0: candidates.append((tw - 1, y - connection["offset"]))
                if direction == "right" and x == w - 1: candidates.append((0, y - connection["offset"]))
            require(any(point in reachable[target["name"]] for point in candidates), "Connection has no traversable boundary")
            graph[item["name"]].add(target["name"])
    keys(fixture["entry"], ("map", "x", "y"))
    start = fixture["entry"]["map"]
    require(start in by_name and (fixture["entry"]["x"], fixture["entry"]["y"]) in reachable[start], "Invalid region arrival")
    require(sum(e["kind"] == "return" for item in maps for e in item["events"]) == 1,
            "Region needs exactly one reachable return guide")
    reached, pending = {start}, [start]
    while pending:
        for target in graph[pending.pop()]:
            if target not in reached: reached.add(target); pending.append(target)
    require(reached == set(by_name), "Region graph is disconnected")
    for external in fixture["external_maps"]:
        keys(external, ("name", "id", "group", "number", "entry"))
        name(external["name"], r"[A-Za-z][A-Za-z0-9]{1,50}", "external name")
        name(external["id"], r"MAP_[A-Z0-9_]{1,70}", "external map")
        require((external["name"], external["id"]) == ("OldaleTown", "MAP_OLDALE_TOWN"),
                "Trusted return action is bound to Oldale")
        number(external["group"], 0, 127, "external group"); number(external["number"], 0, 127, "external map index")
        xy(external["entry"], 128, 128)
    report = {"schema": versions(fixture)[0], "maps": summary, "action_kinds": sorted(actions), "research": RESEARCH,
              "action_pages": ACTION_PAGES, "text_authority": "game/src/helix_region.c",
              "all_maps_connected": True, "native_rendering_and_gameplay": "requires_compiled_mgba_acceptance"}
    if extended:
        report["compatibility"] = validate_predecessor(fixture)
        report["utility"] = UTILITY
        report["action_pages"] = ACTION_PAGES | UTILITY_PAGES
    return report


def native_files(fixture):
    validate(fixture)
    files, layouts = {}, []
    prior_maps = ({m["name"]: m for m in json.loads((ROOT / "data/regions/helix-field-v1.json").read_bytes())["maps"]}
                  if fixture["schema_version"] == 2 else {})
    for item in fixture["maps"]:
        stem = "data/layouts/" + item["name"]
        layout = {**item["layout"], "name": item["name"] + "_Layout",
                  "border_filepath": stem + "/border.bin", "blockdata_filepath": stem + "/map.bin", "layout_version": "emerald"}
        layouts.append(layout)
        values = [v for row in item["grid"] for v in row]
        files[stem + "/map.bin"] = struct.pack("<" + "H" * len(values), *values)
        files[stem + "/border.bin"] = struct.pack("<" + "H" * len(item["border"]), *item["border"])
        native = item["map_json"]
        if prior_maps:
            native = ordered_like(native, prior_maps[item["name"]]["map_json"])
        files["data/maps/" + item["name"] + "/map.json"] = (json.dumps(native, indent=2) + "\n").encode()
        callback = ("\tmap_script MAP_SCRIPT_ON_LOAD, HelixFieldVillage_OnLoad\n\t.byte 0\n\n"
                    "HelixFieldVillage_OnLoad:\n\tcall HelixRegion_ApplyUtilityLayout\n\tend\n"
                    if fixture["schema_version"] == 2 and item["name"] == "HelixFieldVillage" else "\t.byte 0\n")
        files["data/maps/" + item["name"] + "/scripts.inc"] = (item["name"] + "_MapScripts::\n" + callback).encode()
    return files, layouts


def ordered_like(value, template):
    """Preserve reviewed native JSON bytes regardless of fixture key order.

    Queue inputs and package fixtures are canonical JSON. V2 follows the pinned
    predecessor's native key order so those inputs export the same native bytes
    as the authored manifest; v1 output is deliberately unchanged.
    """
    if isinstance(value, dict):
        return {key: ordered_like(value[key], template.get(key))
                for key in [*template, *sorted(value.keys() - template.keys())] if key in value}
    if isinstance(value, list):
        return [ordered_like(item, template[min(i, len(template) - 1)])
                for i, item in enumerate(value)] if template else value
    return value


class RegionQueue(BatchQueue):
    """Reuse bounded claims, independent completion and fencing; fixture only."""
    def __init__(self, directory, *, max_workers=4):
        super().__init__(directory, max_workers=max_workers)
        stages = [row[0] for row in self.db.execute("SELECT DISTINCT stage FROM jobs")]
        if any(stage not in ("region-outline", "region-events", "region-native-validation")
               and re.fullmatch(r"region-map-Helix[A-Za-z0-9]{1,50}", stage) is None for stage in stages):
            self.close()
            raise ValueError("Region workers require a region-only queue; existing jobs were not claimed")

    def plan(self, adventure):
        raise ValueError("Region workers accept plan_region fixtures only")

    def plan_region(self, fixture):
        validate(fixture)
        schema, converter = versions(fixture)
        content = digest(fixture)
        source = self.path / "inputs" / (content + ".json")
        source.parent.mkdir(exist_ok=True)
        publish(source, canonical(fixture))
        stages = ["region-outline", *["region-map-" + m["name"] for m in fixture["maps"]], "region-events", "region-native-validation"]
        ids = {stage: digest([schema, converter, content, stage]) for stage in stages}
        with self.transaction():
            for stage in stages:
                payload = {"schema": schema, "converter": converter, "content_sha256": content,
                           "region_id": fixture["region_id"], "stage": stage, "external_generation": False}
                raw = canonical(payload).decode()
                prior = self.db.execute("SELECT payload FROM jobs WHERE id=?", (ids[stage],)).fetchone()
                require(prior is None or prior[0] == raw, "Changed queued stage input")
                self.db.execute("INSERT OR IGNORE INTO jobs(id,adventure_id,owner_id,stage,payload,payload_sha256) VALUES(?,?,?,?,?,?)",
                                (ids[stage], content, digest([content, stage]), stage, raw, digest(payload)))
                if prior is None: self._event(ids[stage], "planned", {"input_sha256": digest(payload)}, time.time())
            for stage in stages:
                dependencies = [] if stage == stages[0] else ([ids[s] for s in stages[1:-1]] if stage == stages[-1] else [ids[stages[0]]])
                self.db.executemany("INSERT OR IGNORE INTO dependencies VALUES(?,?)", [(ids[stage], dep) for dep in dependencies])
        return {"content_sha256": content, "job_ids": ids, "max_workers": self.max_workers}

    def begin_external(self, *args, **kwargs):
        raise ValueError("Region fixture workers cannot invoke external inference")

    def result(self, payload):
        keys(payload, ("schema", "converter", "content_sha256", "region_id", "stage", "external_generation"))
        hash_id(payload["content_sha256"])
        fixture = json.loads((self.path / "inputs" / (payload["content_sha256"] + ".json")).read_bytes())
        require(digest(fixture) == payload["content_sha256"], "Queued region content changed")
        checked = validate(fixture)
        schema, converter = versions(fixture)
        require((payload["schema"], payload["converter"], payload["region_id"], payload["external_generation"])
                == (schema, converter, fixture["region_id"], False), "Queued region contract changed")
        files, layouts = native_files(fixture)
        stage = payload["stage"]
        if stage == "region-outline": value = {"entry": fixture["entry"], "maps": [m["name"] for m in fixture["maps"]]}
        elif stage == "region-events":
            value = {"events": [e for m in fixture["maps"] for e in m["events"]], "contracts": RESEARCH}
            if fixture["schema_version"] == 2: value["utility"] = UTILITY
        elif stage.startswith("region-map-"):
            selected = stage[len("region-map-"):]
            require(selected in [m["name"] for m in fixture["maps"]], "Unknown map stage")
            value = {"files": {k: sha256(v).hexdigest() for k, v in files.items() if "/" + selected + "/" in k}}
        elif stage == "region-native-validation": value = {"validation": checked, "layouts": layouts, "files": {k: sha256(v).hexdigest() for k, v in files.items()}}
        else: raise ValueError("Unsupported region job")
        return {"schema": schema, "input_sha256": digest(payload), "result": value}

    def _verify_result(self, row, result_sha256):
        payload = json.loads(row["payload"])
        require(digest(payload) == row["payload_sha256"], "Changed job payload")
        expected = self.result(payload)
        raw = (self.path / "results" / (result_sha256 + ".json")).read_bytes()
        require(raw == canonical(expected) and digest(expected) == result_sha256, "Region result differs from validated deterministic output")

    def run_fixture(self, worker="region-fixture"):
        count = 0
        while claim := self.claim(worker):
            value = self.result(claim["payload"]); checksum = digest(value)
            path = self.path / "results" / (checksum + ".json")
            path.parent.mkdir(exist_ok=True)
            publish(path, canonical(value))
            self.complete(claim["job_id"], claim["token"], checksum)
            count += 1
        return count


def export_region(fixture, directory):
    """Create a new immutable package; exact reruns may verify/reuse it."""
    directory = Path(directory)
    validation = validate(fixture)
    schema, converter = versions(fixture)
    files, layouts = native_files(fixture)
    files["fixture.json"] = canonical(fixture)
    files["layout-entries.json"] = canonical(layouts)
    files["validation.json"] = canonical(validation)
    manifest = {"schema": schema, "converter": converter, "region_id": fixture["region_id"], "revision": fixture["revision"],
                "predecessor": fixture["predecessor"], "helix_package_sha256": fixture["package_sha256"],
                "content_sha256": digest(fixture), "source_mode": "deterministic_fixture", "acquisition_policy": "no_new_individuals",
                "files": {k: sha256(v).hexdigest() for k, v in sorted(files.items())}}
    manifest["package_sha256"] = digest(manifest)
    files["manifest.json"] = canonical(manifest)
    if directory.exists():
        require({str(p.relative_to(directory)) for p in directory.rglob("*") if p.is_file()} == set(files), "Existing region package inventory differs")
        require(all((directory / k).read_bytes() == v for k, v in files.items()), "Existing region package is immutable")
    else:
        directory.mkdir(parents=True)
        for relative, raw in files.items():
            path = directory / relative; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(raw)
    return manifest


def verify_predecessor_package(directory):
    """Revalidate the complete immutable v3 export before extending it."""
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_bytes())
    require(manifest.get("package_sha256") == PREDECESSOR["package_sha256"],
            "Unsupported predecessor package identity")
    # Native map JSON deliberately preserves the reviewed source's key order;
    # the package fixture itself uses canonical key order. Reconstruct from the
    # pinned source, then compare the complete original export without rewriting.
    fixture = json.loads((ROOT / "data/regions/helix-field-v1.json").read_bytes())
    require(digest(fixture) == PREDECESSOR["content_sha256"]
            and (directory / "fixture.json").read_bytes() == canonical(fixture), "Predecessor fixture identity differs")
    expected = export_region(fixture, directory)
    require(manifest == expected, "Predecessor package manifest differs")
    return {"package_sha256": manifest["package_sha256"], "content_sha256": manifest["content_sha256"],
            "verified_files": len(manifest["files"]), "general_region_upgrades": False}


def verify_native(fixture, game):
    """Check generated maps are the exact native inputs and appended IDs resolve."""
    game = Path(game); files, layouts = native_files(fixture)
    for path, raw in files.items():
        require((game / path).read_bytes() == raw, "Installed native map differs: " + path)
    groups = json.loads((game / "data/maps/map_groups.json").read_text())
    registered = json.loads((game / "data/layouts/layouts.json").read_text())["layouts"]
    for item, layout in zip(fixture["maps"], layouts):
        group = groups["group_order"][item["group"]]
        require(groups[group][item["number"]] == item["name"], "Map address differs from fixture")
        require(next((v for v in registered if v["id"] == layout["id"]), None) == layout, "Installed layout differs")
    for external in fixture["external_maps"]:
        require(external["group"] < len(groups["group_order"]), "External map group is missing")
        group = groups["group_order"][external["group"]]
        require(external["number"] < len(groups[group]) and groups[group][external["number"]] == external["name"], "External map address differs from fixture")
        header = json.loads((game / "data/maps" / external["name"] / "map.json").read_text())
        require(header["id"] == external["id"] and header["name"] == external["name"], "External map identity differs")
        layout = next(v for v in registered if v["id"] == header["layout"])
        x, y = xy(external["entry"], layout["width"], layout["height"])
        raw = (game / layout["blockdata_filepath"]).read_bytes()
        require(walkable(struct.unpack_from("<H", raw, 2 * (y * layout["width"] + x))[0])
                and (x, y) not in {(o["x"], o["y"]) for o in header["object_events"]}, "External return point is blocked")
    scripts = (game / "data/scripts/helix_region.inc").read_text()
    travel = (("Guide", next(m["map_json"]["id"] for m in fixture["maps"] if m["name"] == fixture["entry"]["map"]), fixture["entry"]),
              ("Return", fixture["external_maps"][0]["id"], fixture["external_maps"][0]["entry"]))
    for action, destination, point in travel:
        match = re.search(r"HelixRegion_EventScript_" + action + r"::\n(.*?)(?=\nHelixRegion_|\Z)", scripts, re.S)
        require(match is not None and re.findall(r"^\s*warp\s+(MAP_[A-Z0-9_]+),\s*(\d+),\s*(\d+)\s*$", match[1], re.M)
                == [(destination, str(point["x"]), str(point["y"]))], "Trusted travel action differs from fixture: " + action)
    return {"exact_native_files": len(files), "map_addresses_verified": len(layouts),
            "external_addresses_and_arrivals_verified": len(fixture["external_maps"]), "compiled_playability": "not_established"}


def verify_append_only(before, game):
    """Preserve every original positional ID/layout plus the laboratory/Oldale."""
    game = Path(game)
    old_groups = before["game/data/maps/map_groups.json"]["json"]
    new_groups = json.loads((game / "data/maps/map_groups.json").read_text())
    order = old_groups["group_order"]
    require(new_groups["group_order"][:len(order)] == order, "Existing map group IDs changed")
    require(all(new_groups[key] == value for key, value in old_groups.items() if key != "group_order"), "Existing map numbers changed")
    old_layouts = before["game/data/layouts/layouts.json"]["json"]
    new_layouts = json.loads((game / "data/layouts/layouts.json").read_text())
    require(new_layouts["layouts"][:len(old_layouts["layouts"])] == old_layouts["layouts"], "Existing map layouts changed")
    require(new_layouts["layouts_table_label"] == old_layouts["layouts_table_label"], "Layout table identity changed")
    old_town = before["game/data/maps/OldaleTown/map.json"]["json"]
    new_town = json.loads((game / "data/maps/OldaleTown/map.json").read_text())
    require({k: v for k, v in old_town.items() if k != "object_events"}
            == {k: v for k, v in new_town.items() if k != "object_events"}, "Existing Oldale geometry/warps/events changed")
    objects = old_town["object_events"]
    require(new_town["object_events"][:len(objects)] == objects and len(new_town["object_events"]) == len(objects) + 1
            and new_town["object_events"][-1]["script"] == ACTIONS["guide"], "Oldale may append only its new field guide")
    lab = game / "data/maps/HelixLaboratory/map.json"
    require(sha256(lab.read_bytes()).hexdigest() == before["game/data/maps/HelixLaboratory/map.json"]["sha256"], "Laboratory geometry changed")
    return {"existing_groups_preserved": len(order), "existing_maps_preserved": sum(len(old_groups[k]) for k in order),
            "existing_layouts_preserved": len(old_layouts["layouts"]), "oldale_change": "one_guide_appended_only",
            "laboratory_map_unchanged": True}
