#!/usr/bin/env python3
"""Read-only ordinary-save audit of explicitly expected HFR1 research cycles.

Expectation JSON: {"checkpoints": [{"path": "save.sav", "lab_phase": 3,
"method": 1, "collections": 1, "processings": 1, "uses": 1,
"storage": {"archive_count": 0, "next_serial": 3, "slots": [...]}}]}.
Counts are relative to the baseline. Storage expectations must name both slots,
including every occupied slot's identity, package, checkpoint and effect mask.
Paths are relative to the expectation file. No emulator or save writes occur.

Canonical block, RTC and flash-sector handling derives from the reviewed
artifacts/plan004/audit-candidate09-saves.py and candidate10 director audits.
Those historical private artifacts are provenance, never runtime dependencies.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import asdict
import datetime
from hashlib import sha256
import importlib.util
import inspect
import json
from pathlib import Path
import re
import sqlite3
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from companion.field_research import DESCRIPTOR, ORAN_BERRY
from companion.quest_program_service import decode_storage, validate_payload
from game_agents.expansion_budget import require, write_immutable


def load_decoder():
    path = ROOT / "scripts/audit-content-expansion-saves.py"
    spec = importlib.util.spec_from_file_location("field_research_save_decoder", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(raw):
    return sha256(raw).hexdigest()


def ranges(left, right):
    require(len(left) == len(right), "compared block sizes differ")
    result = []
    for i, (a, b) in enumerate(zip(left, right, strict=True)):
        if a == b:
            continue
        if result and result[-1][1] == i:
            result[-1][1] += 1
        else:
            result.append([i, i + 1])
    return [{"offset": a, "size": b-a, "before": left[a:b].hex(), "after": right[a:b].hex()} for a, b in result]


def rtc(raw):
    data = bytes.fromhex(raw)
    require(len(data) == 16 and data[7] == 0x40, "RTC trailer shape differs")
    def bcd(value):
        require(value >> 4 <= 9 and value & 15 <= 9, "invalid RTC BCD")
        return (value >> 4)*10 + (value & 15)
    year, month, day, weekday, hour, minute, second = map(bcd, data[:7])
    stamp = datetime.datetime(2000+year, month, day, hour, minute, second,
        tzinfo=datetime.timezone(datetime.timedelta(hours=-3)))
    unix = struct.unpack_from("<Q", data, 8)[0]
    require(weekday == (stamp.weekday()+1) % 7 and int(stamp.timestamp()) == unix, "RTC fields disagree")
    return {"local": stamp.isoformat(), "unix_seconds": unix, "raw": raw}


def saved_storage(raw, *, trainer, namespace, allow_legacy_empty=False):
    """Represent the exact old zero tail without claiming a migrated receipt."""
    if allow_legacy_empty and raw == bytes(256):
        # HelixDynamic.EnsureStorage derives the new namespace from these exact
        # retained trainer/genome identities. No HCS checkpoint exists yet.
        identity = bytes.fromhex(namespace) + struct.pack('<I', trainer)
        require(len(identity) == 16 and any(identity), 'legacy namespace shape differs')
        return {'version':0,'origin':'legacy_zero_tail','store_id':identity.hex(),
            'archive_head':'00'*16,'archive_count':0,'next_serial':1,
            'slots':[{'status':0},{'status':0}]}
    return asdict(decode_storage(raw))


def consistent_payloads(variants, *, capabilities):
    """Localization may change text only, never an opaque package's effects."""
    metadata=[validate_payload(raw,capabilities=capabilities) for raw in variants]
    require(len({m['language'] for m in metadata})==len(variants),'duplicate retained payload language')
    def mechanics(raw):
        return (raw[:11],raw[16:72],raw[76:80],
            tuple(raw[80+i*16:84+i*16]+raw[88+i*16:96+i*16] for i in range(raw[8])),
            tuple(raw[592+i*8] for i in range(raw[9])))
    require(all(mechanics(raw)==mechanics(variants[0]) for raw in variants),'retained locale mechanics differ')
    return metadata


class Auditor:
    def __init__(self, build_dir, source, *, history=None, programs=None, toolchain=None):
        self.decoder = load_decoder()
        if toolchain is not None:
            import hack_common
            require((toolchain/'bin/arm-none-eabi-gdb').is_file(), 'missing explicitly selected audit toolchain')
            hack_common.TOOLCHAIN=toolchain.resolve()
        self.source = source.resolve()
        self.history, self.programs = history, programs
        build_dir = build_dir.resolve()
        self.build = json.loads((build_dir / "build.json").read_text())
        revision=subprocess.check_output(['git','-C',str(self.source),'rev-parse','HEAD'],text=True).strip()
        patch=subprocess.check_output(['git','-C',str(self.source),'diff','HEAD','--'])
        require(revision==self.build['game_revision'] and sha(patch)==self.build['tracked_patch_sha256'],
            'audit source revision/patch differs from exact build')
        for filename, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
            require(sha((build_dir / filename).read_bytes()) == self.build[key], "build artifact hash differs")
            self.build["artifacts"][filename]["path"] = str(build_dir / filename)
        native = self.native = self.decoder.helper("verify-helix-coral-evidence").NativeSave(self.build)
        with tempfile.TemporaryDirectory(prefix='field-audit-elf-') as temporary:
            binary=Path(temporary)/'load.bin'
            subprocess.run([str(native.evidence.TOOLCHAIN/'bin/arm-none-eabi-objcopy'),'-O','binary',
                str(build_dir/'pokeemerald.elf'),str(binary)],check=True,capture_output=True)
            self.decoder.helper('adopt-personalized-build').verify_padded_rom(
                binary.read_bytes(),(build_dir/'pokeemerald.gba').read_bytes())
        require(native.geometry["save_block_1"] == 15824 and native.geometry["save_block_2"] == 3884
            and native.geometry["storage_bytes"] == 34144, "exact HCS5 save geometry required")
        require(native.read("gHelixFieldResearchDescriptor", 48) == struct.pack("<12I", *DESCRIPTOR), "HFR1 descriptor differs")
        native.inventory_layout = self.decoder.helper("audit-helix-lab-v17").inventory_layout(native)
        native.package = native.read("gHelixGenesisPackageHash", 32).hex()
        require(native.package == self.build["helix_package_sha256"], "genesis package differs")
        require(native.read('gHelixCrossAdmissionReleased',4) == bytes(4), 'CORAL admission was enabled')
        native.contracts = {"gHelixPokedexGenome": sha(native.read("gHelixPokedexGenome", native.elf.symbols["gHelixPokedexGenome"]["size"]))}
        expressions = {"move_size": "sizeof(struct MoveInfo)", "pp_offset": "&((struct MoveInfo*)0)->pp",
            "stats_offset": "&((struct SaveBlock1*)0)->gameStats", "berry_powder": "&((struct SaveBlock2*)0)->berryCrush.berryPowderAmount",
            "map_view": "&((struct SaveBlock1*)0)->mapView", "objects": "&((struct SaveBlock1*)0)->objectEvents",
            "templates": "&((struct SaveBlock1*)0)->objectEventTemplates", "object_bytes": "sizeof(struct ObjectEvent)",
            "template_bytes": "sizeof(struct ObjectEventTemplate)"}
        command = [str(native.evidence.TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(native.elf_path)]
        for key, expression in expressions.items():
            command += ["-ex", f'printf "{key}=%u\\n", (unsigned int)({expression})']
        self.values = {k: int(v) for k, v in re.findall(r"^(\w+)=(\d+)$", subprocess.check_output(command, text=True), re.M)}
        require(self.values.keys() == expressions.keys(), "missing exact ELF audit geometry")
        require({k: self.values[k] for k in ("map_view", "objects", "templates", "object_bytes", "template_bytes")}
            == {"map_view": 52, "objects": 2608, "templates": 3184, "object_bytes": 36, "template_bytes": 24}, "renderer geometry differs")
        native.move_size = self.values["move_size"]; native.move_pp_offset = self.values["pp_offset"]
        native.stats_offset = self.values["stats_offset"]
        groups = json.loads((source / "data/maps/map_groups.json").read_text())
        native.map_names = {(g, i): name for g, key in enumerate(groups["group_order"]) for i, name in enumerate(groups[key])}
        self.layouts = json.loads((source / "data/layouts/layouts.json").read_text())["layouts"]
        self.engine_sources = {name: sha((source/name).read_bytes()) for name in self.decoder.ENGINE_PINS}
        self.engine_sources['src/fieldmap.c'] = sha((source/'src/fieldmap.c').read_bytes())
        require(self.engine_sources['src/fieldmap.c'] == 'aba6abe11db684815fda78a3ce7c7bf220e59696236d4a9305c7b0d4bcac1e5d',
            'map viewport/connection engine source differs')
        for name,expected in self.decoder.ENGINE_PINS.items():
            actual=(source/name).read_bytes()
            if name=='src/overworld.c' and sha(actual)!=expected:
                # Native foundation c51eefd885 adds only the typed history poll;
                # verify the complete remaining engine file against the old pin.
                for addition in (b'#include "helix_dynamic.h"\n',b'    HelixDynamicPollHistory();\n'):
                    require(actual.count(addition)==1,'unreviewed overworld history hook')
                    actual=actual.replace(addition,b'',1)
            require(sha(actual)==expected,'retained walking/Pokemon engine source pin differs: '+name)
        native.field_enabled = native.layout("gHelixContentExpansionDescriptor", 8)[5]
        # Only adapt the legacy assertion to the separately verified appended ELF
        # layout. All strict sector, registry, Pokémon and receipt checks remain.
        code = inspect.getsource(self.decoder.snapshot)
        require(code.count("len(block1) == 15568") == 1, "strict snapshot adapter needs review")
        scope = dict(self.decoder.__dict__)
        exec(code.replace("len(block1) == 15568", "len(block1) == 15824"), scope)
        self.snapshot = scope["snapshot"]

    def canonical_blocks(self, saved):
        native = self.native
        b1, b2 = bytearray(saved["block1"]), bytearray(saved["block2"])
        key = struct.unpack_from("<I", b2, native.geometry["encryption_key"])[0]
        for pocket in ("items", "keyItems", "pokeBalls", "TMsHMs", "berries"):
            start = native.inventory_layout[pocket + "_offset"]
            for at in range(start, start + native.inventory_layout[pocket + "_size"], 4):
                struct.pack_into("<H", b1, at+2, struct.unpack_from("<H", b1, at+2)[0] ^ (key & 65535))
        for name, fmt, mask in (("money", "<I", 0xffffffff), ("coins", "<H", 65535)):
            at = native.inventory_layout[name + "_offset"]
            struct.pack_into(fmt, b1, at, struct.unpack_from(fmt, b1, at)[0] ^ (key & mask))
        for at in range(native.stats_offset, native.stats_offset+256, 4):
            struct.pack_into("<I", b1, at, struct.unpack_from("<I", b1, at)[0] ^ key)
        at = self.values["berry_powder"]
        struct.pack_into("<I", b2, at, struct.unpack_from("<I", b2, at)[0] ^ key)
        b2[native.geometry["encryption_key"]:native.geometry["encryption_key"]+4] = bytes(4)
        return bytes(b1), bytes(b2)

    def read(self, path, *, baseline=False):
        state = self.snapshot(self.native, path)
        raw = path.read_bytes(); saved, _ = self.native.decode(path)
        b1, b2 = self.canonical_blocks(saved)
        state["native_storage"] = saved_storage(saved["block1"][15568:15824],
            trainer=state['trainer'],namespace=state['store']['namespace_hex'],allow_legacy_empty=baseline)
        store = state["native_storage"]
        if store['version']:
            require(store["saved_generation"] == state["counter"] and store["saved_mutation_revision"] == store["mutation_revision"], "native checkpoint not ordinary saved")
        state["rtc"] = rtc(raw[0x20000:].hex())
        state["play_time"] = list(struct.unpack_from("<HBBB", b2, 14))
        require(state["play_time"][1] < 60 and state["play_time"][2] < 60 and state["play_time"][3] < 60, "invalid play time")
        sectors = {int.from_bytes(raw[p*4096+4084:p*4096+4086], "little"): raw[p*4096:p*4096+3968]
            for p in range(saved["slot"]*14, (saved["slot"]+1)*14)}
        state["full_pc_storage_sha256"] = sha(b"".join(sectors[i] for i in range(5, 14))[:self.native.geometry["storage_bytes"]])
        state["game_stats"] = list(struct.unpack_from("<64I", b1, self.native.stats_offset))
        return state, (b1, b2)

    def map_state(self, state, b1, *, continued_maps=()):
        name = state["map_name"]
        require(name in self.decoder.WALK_MAPS, "unreviewed field-research map")
        data = json.loads((self.source / "data/maps" / name / "map.json").read_text())
        layout = next(x for x in self.layouts if x["id"] == data["layout"])
        width, height = layout["width"], layout["height"]
        raw = self.native.read(layout["name"] + "_Blockdata", width*height*2)
        require(raw == (self.source / layout["blockdata_filepath"]).read_bytes(), "map source differs from ROM")
        stride = width+15
        grid = [0x3ff] * (stride*(height+14))
        for y in range(height):
            for x in range(width):
                grid[(y+7)*stride+x+7] = struct.unpack_from("<H", raw, 2*(y*width+x))[0]
        self.fill_connections(name,data,grid,width,height)
        x, y = struct.unpack_from("<hh", b1)
        require(0 <= x < width and 0 <= y < height, "saved position outside authored map")
        view = struct.pack("<210H", *(grid[yy*stride+xx] for yy in range(y,y+14) for xx in range(x,x+15)))
        require(b1[52:472] == view, "saved viewport differs from exact compiled map")
        require(struct.unpack_from("<H", b1, 50)[0] == self.layouts.index(layout)+1, "saved map layout differs")
        count = len(data["object_events"])
        templates = self.native.read(name + "_ObjectEvents", count*24)
        expected_templates=templates + bytes((64-count)*24)
        accepted_templates=[expected_templates]
        if name in continued_maps:
            # Pinned overworld.c:LoadSaveblockObjEventScripts refreshes script
            # fields of all 64 slots, including the unused zero-tail slots.
            # Reproduce those exact adjacent ROM bytes, never mask the tail.
            rom_templates=self.native.read(name+'_ObjectEvents',64*24)
            refreshed=bytearray(expected_templates)
            for i in range(64):refreshed[i*24+16:i*24+20]=rom_templates[i*24+16:i*24+20]
            accepted_templates.append(bytes(refreshed))
        require(b1[3184:4720] in accepted_templates, "saved object templates differ from exact current ROM")
        active = []
        for i in range(16):
            obj = b1[2608+i*36:2644+i*36]; flags = struct.unpack_from("<I", obj)[0]
            if not flags & 1:
                continue
            if flags & (1 << 16):
                require(i == 0 and struct.unpack_from("<4h", obj, 16) == (x+7,y+7,x+7,y+7), "player object disagrees with saved position")
            else:
                matched = [templates[j*24:(j+1)*24] for j in range(count) if templates[j*24] == obj[8]]
                require(len(matched) == 1, "active object lacks authored template")
                template = matched[0]
                require(obj[9:11] == bytes((b1[5],b1[4])) and obj[4:6] == template[1:3][::-1]
                    and obj[6] == template[9] and obj[7] == template[12], "active NPC identity changed")
                tx, ty = struct.unpack_from("<hh", template, 4); ox, oy = struct.unpack_from("<hh", obj, 16)
                require(abs(ox-tx-7) <= template[10] & 15 and abs(oy-ty-7) <= template[10] >> 4, "active NPC exceeds authored movement bounds")
            active.append({"slot": i, "raw": obj.hex(), "player": bool(flags & (1 << 16))})
        require(sum(x["player"] for x in active) == 1, "missing or duplicate player object")
        return {"map": name, "position": [x,y], "active_objects": active,
            "inactive_objects": "Engine rendering scratch; not persistent quest actors."}

    def fill_connections(self, name, data, grid, width, height):
        """Reproduce pinned fieldmap.c's four bounded border-copy routines."""
        connections=data['connections'] or []
        pointer=struct.unpack_from('<I',self.native.read(name,16),12)[0]
        if not connections:
            require(pointer==0,'compiled map has undeclared connections');return
        require(pointer==self.native.elf.symbols[name+'_MapConnections']['address'], 'map connection pointer differs')
        header=struct.pack('<II',len(connections),self.native.elf.symbols[name+'_MapConnectionsList']['address'])
        require(self.native.read(name+'_MapConnections',8)==header,'compiled connection list shape differs')
        records=bytearray();stride=width+15;full_height=height+14
        for connection in connections:
            target=next(((group,number,map_name) for (group,number),map_name in self.native.map_names.items()
                if json.loads((self.source/'data/maps'/map_name/'map.json').read_text())['id']==connection['map']),None)
            require(target is not None,'unknown connected map')
            group,number,map_name=target
            connected=json.loads((self.source/'data/maps'/map_name/'map.json').read_text())
            layout=next(x for x in self.layouts if x['id']==connected['layout'])
            cw,ch=layout['width'],layout['height'];offset=connection['offset'];direction=connection['direction']
            require(direction in ('down','up','left','right'),'unsupported viewport connection')
            records.extend(struct.pack('<B3xiBB2x',('down','up','left','right').index(direction)+1,offset,group,number))
            raw=self.native.read(layout['name']+'_Blockdata',cw*ch*2)
            require(raw==(self.source/layout['blockdata_filepath']).read_bytes(),'connected source differs from ROM')
            if direction in ('down','up'):
                x=max(0,offset+7);sx=max(0,-offset-7);w=min(cw-sx,stride-x)
                y=height+7 if direction=='down' else 0;sy=0 if direction=='down' else ch-7;h=7
            else:
                y=max(0,offset+7);sy=max(0,-offset-7);h=min(ch-sy,full_height-y)
                x=0 if direction=='left' else width+7;sx=cw-7 if direction=='left' else 0
                w=7 if direction=='left' else 8
            require(w>0 and h>0 and 0<=sx and sx+w<=cw and 0<=sy and sy+h<=ch,
                'connection outside compiled source')
            for yy in range(h):
                for xx in range(w):
                    grid[(y+yy)*stride+x+xx]=struct.unpack_from('<H',raw,2*((sy+yy)*cw+sx+xx))[0]
        require(self.native.read(name+'_MapConnectionsList',len(records))==records,'compiled connection metadata differs')

    def receipts(self, before, after):
        """Hash HCO5 independently, starting only at the actual ordinary saved head."""
        old, new = before['native_storage'], after['native_storage']
        require(new['store_id'] == old['store_id'] and new['archive_count'] >= old['archive_count'], 'native history namespace/regression')
        head, ordinal = new['archive_head'], new['archive_count']
        archived, links, payloads = [], [], {}
        def namespace(checkpoint):
            return (checkpoint['serial'],checkpoint['instance_id'],checkpoint['package_sha256'])
        if ordinal != old['archive_count']:
            require(self.history is not None, 'archive DB required to verify renewal history')
            with sqlite3.connect('file:'+str(self.history.resolve())+'?mode=ro',uri=True) as db:
                while ordinal > old['archive_count']:
                    rows = db.execute('SELECT branch,store_id,head,ordinal,parent,operation,identity,checkpoint,body_sha '
                        'FROM native_archive_operations WHERE store_id=? AND head=?',(new['store_id'],head)).fetchall()
                    require(len(rows) == 1, 'missing or ambiguous accepted archive link')
                    row = rows[0]
                    canonical = json.dumps(row[:8],ensure_ascii=False,sort_keys=True,separators=(',',':'))
                    require(row[3] == ordinal and row[5] == 0x501 and sha(canonical.encode()) == row[8], 'unsupported/corrupt HCO5 retirement')
                    cp = bytes.fromhex(row[7]); require(len(cp) == 96, 'archived checkpoint size differs')
                    preimage = b'HCO5'+bytes.fromhex(new['store_id'])+bytes.fromhex(row[4])+struct.pack('<II',ordinal,row[5])+cp
                    require(sha256(preimage).digest()[:16].hex() == head, 'independent archive commitment mismatch')
                    record = db.execute('SELECT body,sha FROM native_archives WHERE identity=?',(row[6],)).fetchone()
                    require(record is not None and sha(record[0].encode()) == record[1], 'corrupt archived body')
                    body = json.loads(record[0]); wire = bytes.fromhex(body['storage_wire_hex']); storage = decode_storage(wire)
                    slot = body['slot']; require(slot in (0,1), 'invalid archive source slot')
                    require(body['build_sha256'] == self.build['rom_sha256'] and body['branch'] == row[0]
                        and storage.store_id == new['store_id'] and storage.archive_head == row[4]
                        and storage.archive_count+1 == ordinal and storage.version == 5
                        and wire[64+slot*96:160+slot*96] == cp, 'archive source does not bind exact checkpoint')
                    checkpoint = asdict(storage.slots[slot])
                    require(checkpoint['status'] == 2 and checkpoint['pending_effect'] == 255, 'retired instance was not completed')
                    require(checkpoint['serial'] < new['next_serial'], 'retired serial beyond saved allocation')
                    archived.append(checkpoint); payloads[namespace(checkpoint)] = [bytes.fromhex(v) for v in body['payloads_hex']]
                    links.append({'head':head,'parent':row[4],'ordinal':ordinal,'operation':row[5],
                        'checkpoint_sha256':sha(cp),'checkpoint':checkpoint,'independent_preimage_sha256':sha(preimage)})
                    head, ordinal = row[4], ordinal-1
        require(head == old['archive_head'], 'new archive chain does not descend from baseline')
        current = [s for s in new['slots'] if s['status']]
        if current:
            require(self.programs is not None, 'program DB required to verify saved effect identities')
            with sqlite3.connect('file:'+str(self.programs.resolve())+'?mode=ro',uri=True) as db:
                for slot in current:
                    rows = []
                    for table in ('qualification_payloads','qualification_versions'):
                        rows.extend(db.execute('SELECT payload,checksum FROM '+table+' WHERE store_id=? AND serial=? AND package=?',
                            (new['store_id'],slot['serial'],slot['package_sha256'])).fetchall())
                    require(rows and all(sha(raw) == checksum for raw,checksum in rows), 'retained current program missing/corrupt')
                    payloads[namespace(slot)] = list({raw for raw,_ in rows})
        occupied_serials = [s['serial'] for s in current]
        require(len({s['serial'] for s in archived}) == len(archived) and not set(occupied_serials)&{s['serial'] for s in archived}, 'retired effect namespace reused')
        effects = {11:0,12:0}; packages = {}
        for checkpoint in archived+current:
            variants = payloads[namespace(checkpoint)]
            require(1 <= len(variants) <= 2, 'unexpected locale payload count')
            metadata=consistent_payloads(variants,capabilities=self.build['helix_dynamic_capabilities'])
            for meta in metadata:
                require((meta['package_sha256'],meta['serial'],meta['instance_id'],meta['revision'],meta['segment_ordinal']) ==
                    (checkpoint['package_sha256'],checkpoint['serial'],checkpoint['instance_id'],checkpoint['revision'],checkpoint['segment_ordinal']), 'retained payload does not match saved checkpoint')
            raw = variants[0]; mask = checkpoint['committed_effects']
            require(checkpoint['checkpoint'] < raw[8] and (checkpoint['status'] != 2
                or raw[80+checkpoint['checkpoint']*16] == 5), 'completed checkpoint is not a final END')
            actions = {i:raw[81+i*16] for i in range(raw[8]) if raw[80+i*16] == 3}
            require(mask & ~sum(1<<i for i in actions) == 0, 'saved effects include a nonaction or unsupported index')
            for i,cap in actions.items():
                if cap in effects and mask&(1<<i): effects[cap] += 1
            packages[':'.join(map(str,namespace(checkpoint)))] = {'checkpoint':checkpoint,'action_capabilities':actions,
                'payload_sha256s':[sha(v) for v in variants]}
        for retained in old['slots']:
            if retained['status']:
                require(retained in current+archived, 'previous native quest receipt changed or disappeared')
        return {'links':links,'packages':packages,'committed_research_effects':effects}


def expected_expedition(baseline, plan):
    raw = bytearray.fromhex(baseline["expedition"]["raw"])
    require(raw[2] == 1 and not any(raw[52:60]), "baseline must precede its first field-research collection")
    phase = int(bool(raw[3]&64)) + int(bool(raw[3]&8)) + int(bool(raw[3]&16))
    target, method = plan["lab_phase"], plan["method"]
    collected, processed, uses = (plan[k] for k in ("collections", "processings", "uses"))
    require(all(type(v) is int and 0 <= v <= 65535 for v in (collected, processed, uses))
        and phase <= target <= 3 and method in (1,2) and 0 <= collected-processed <= 1 and uses <= processed,
        "invalid declared research history")
    require(not raw[3]&8 or raw[5] == method, "declared method rewrites completed preparation")
    if phase < 1 <= target:
        raw[3] |= 64; raw[51] = 50
    if phase < 2 <= target:
        raw[3] |= 8; raw[5] = method; raw[50] = 0
        struct.pack_into("<HH", raw, 46, 10, 3 if method == 1 else 8)
    if phase < 3 <= target:
        raw[3] |= 16
    if collected:
        require(target == 3, "research collection requires completed installation")
        raw[2] = 2
        struct.pack_into("<BBHHH", raw, 52, collected-processed, method if collected>processed else 0, collected, processed, 0)
    revision = struct.unpack_from("<H", raw, 6)[0] + target-phase+collected+processed
    require(revision <= 65535, "declared expedition revision exhausted")
    struct.pack_into("<H", raw, 6, revision); struct.pack_into("<I", raw, 60, zlib.crc32(raw[:60]))
    return bytes(raw)


def compare(auditor, before, after, blocks_a, blocks_b, plan):
    expected = expected_expedition(before, plan)
    require(after["expedition"]["raw"] == expected.hex(), "expedition differs from explicitly declared exact effects")
    sb3 = bytearray.fromhex(before["block3_hex"]); sb3[1484:1548] = expected
    require(sb3.hex() == after["block3_hex"], "unrelated SaveBlock3 receipt/genome/identity changed")
    require(before["full_pc_storage_sha256"] == after["full_pc_storage_sha256"], "full PC storage changed")
    normalized = deepcopy(after)
    wanted = deepcopy(before["inventory"])
    amount = wanted["pockets"]["berries"].get(str(ORAN_BERRY), 0) + plan["processings"] - plan["uses"]
    require(0 <= amount <= 1, "declared reward exceeds native one-unused-berry bound")
    if amount:
        wanted["pockets"]["berries"][str(ORAN_BERRY)] = amount
    else:
        wanted["pockets"]["berries"].pop(str(ORAN_BERRY), None)
    require(after["inventory"] == wanted, "inventory differs beyond the declared Oran reward/use")
    normalized["inventory"] = before["inventory"]
    require(before["founder"] == after["founder"] and before["founder"].startswith("party:"), "same founder must remain in party")
    old, new = before["mons"][before["founder"]], after["mons"][after["founder"]]
    require(new["hp"] == min(old["max_hp"], old["hp"]+10*plan["uses"]), "HP does not equal declared bag healing")
    require(new["pp"] == [old["pp"][0]-2*plan["collections"], *old["pp"][1:]], "PP does not equal exact collection cost")
    if plan["uses"]:
        require(new["hp"] > old["hp"], "bag use produced no useful healing")
    mon = normalized["mons"][before["founder"]]
    raw = bytearray.fromhex(mon["canonical_hex"])
    struct.pack_into("<H", raw, old["hp_offset"], old["hp"])
    lost = struct.unpack_from("<H", raw, 30)[0]
    struct.pack_into("<H", raw, 30, (lost & 0xc000) | (old["max_hp"]-old["hp"]))
    for i, pp in enumerate(old["pp"]):
        raw[old["pp_offset"]+i] = (raw[old["pp_offset"]+i]&0x80) | pp
    mon.update(canonical_hex=raw.hex(), hp=old["hp"], pp=old["pp"], hp_lost=old["hp_lost"])
    normalized["expedition"] = before["expedition"]; normalized["block3_hex"] = before["block3_hex"]
    steps = after["game_stats"][5]-before["game_stats"][5]
    semantic = auditor.decoder.compare(before, normalized, "walking" if steps else "migration")
    expected_stats = {0: after["counter"]-before["counter"], 5: steps}
    actual_stats = {i: q-p for i,(p,q) in enumerate(zip(before["game_stats"],after["game_stats"],strict=True)) if p!=q}
    require(0 <= steps <= 512 and actual_stats == {i:v for i,v in expected_stats.items() if v}, "unexpected battle/progression/engine stat")
    require(after["rtc"]["unix_seconds"] >= before["rtc"]["unix_seconds"] and after["play_time"] >= before["play_time"], "clock moved backwards")
    require(Path(before["file"]["path"]).read_bytes()[28*4096:0x20000] == Path(after["file"]["path"]).read_bytes()[28*4096:0x20000], "unused flash sectors changed")
    storage = after["native_storage"]; wanted_storage = plan["storage"]
    require(storage["version"] == 5 and len(wanted_storage["slots"]) == 2
        and {"archive_count", "next_serial", "slots"} <= wanted_storage.keys(), "explicit HCS5 expectations required")
    for key,value in wanted_storage.items():
        if key == "slots":
            for actual,wanted_slot in zip(storage["slots"],value,strict=True):
                require("status" in wanted_slot and (not actual["status"] or {"serial","instance_id","package_sha256","revision","checkpoint","committed_effects","segment_ordinal"} <= wanted_slot.keys()), "incomplete expected native pin")
                require(all(actual[k] == v for k,v in wanted_slot.items()), "native slot differs from expected execution")
                require(not actual["status"] or (actual["pending_effect"],actual["pending_binding"],actual["pending_token"]) == (255,0,0), "saved pending effect")
        else:
            require(storage[key] == value, "native storage differs: " + key)
    receipts = auditor.receipts(before,after)
    require(receipts['committed_research_effects'] == {11:plan['collections'],12:plan['processings']}, 'resource counts differ from unique native effect receipts')
    a1,a2 = blocks_a; b1,b2 = blocks_b
    maps = auditor.map_state(after,b1,continued_maps=plan.get('continued_maps',()))
    require(a2[152:168] == b2[152:168], "saved clock offsets changed")
    old_day,new_day = (struct.unpack_from("<I",b,12620)[0] for b in (a1,b1))
    require(any((old_day+n)%128 == new_day for n in range(steps+1)), "daycare counter exceeds walking")
    require(a1[10188+5*36] == b1[10188+5*36] == 26, "unexpected TV record changed")
    allowed_cache = {(struct.unpack_from('<H',a1,10378)[0],a1[10375])}
    for name in [after['map_name'],*plan.get('continued_maps',[])]:
        require(name in auditor.decoder.WALK_MAPS, 'unreviewed declared Continue map')
        layout_id = json.loads((auditor.source/'data/maps'/name/'map.json').read_text())['layout']
        layout_number=next(i+1 for i,value in enumerate(auditor.layouts) if value['id']==layout_id)
        header=auditor.native.read(name,21)
        require(struct.unpack_from('<H',header,18)[0]==layout_number,'compiled TV map layout differs')
        allowed_cache.add((layout_number,header[20]))
    require((struct.unpack_from("<H",b1,10378)[0],b1[10375]) in allowed_cache,
        "TV cache not tied to a declared saved Continue map")
    # Canonical Pokémon comparison above validates every decoded occupied byte.
    # Empty party slots, and padding outside occupied records, remain exact.
    occupied = {int(key.rsplit(':',1)[1]) for key in before['mons'] if key.startswith('party:')}
    require(all(a1[auditor.native.party_offset+i*100:auditor.native.party_offset+(i+1)*100] == b1[auditor.native.party_offset+i*100:auditor.native.party_offset+(i+1)*100]
        for i in range(6) if i not in occupied), "empty party slot changed")
    allowed1 = set(range(0,12)) | {46} | set(range(50,472)) | set(range(2608,4720)) | set(range(4720,4724))
    allowed1 |= set(range(5020,5052)) | set(range(5104,5108)) | {10375} | set(range(10378,10380)) | set(range(12620,12624)) | set(range(15568,15824))
    for i in (0,5):
        allowed1.update(range(auditor.native.stats_offset+i*4,auditor.native.stats_offset+i*4+4))
    for i in occupied:
        allowed1.update(range(auditor.native.party_offset+i*100,auditor.native.party_offset+(i+1)*100))
    start = auditor.native.inventory_layout['berries_offset']
    allowed1.update(range(start,start+auditor.native.inventory_layout['berries_size']))
    differences = {"sb1": ranges(a1,b1), "sb2": ranges(a2,b2), "sb3": ranges(bytes.fromhex(before['block3_hex']),bytes.fromhex(after['block3_hex']))}
    unknown = {name: sorted({i for row in differences[name] for i in range(row['offset'],row['offset']+row['size'])}-allowed)
        for name,allowed in (("sb1",allowed1),("sb2",set(range(14,19))))}
    require(not any(unknown.values()), "unclassified saved bytes: " + json.dumps(unknown))
    return {"declared": plan, "semantic_preservation": semantic, "byte_differences": differences,
        "classified_map_state": maps, "game_stat_deltas": actual_stats, "full_PC_preserved": True,
        "exact_SB3_effects": True, "previous_native_receipts_preserved": True, "archive_and_effect_receipts":receipts,
        "limitations": ["Local files establish save facts, not controller causality or provider quality.",
            "Only explicit HCO5 completed-instance retirement is supported here; suspend/restore/segment seals require their own scope."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "build", "source", "expect", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument('--history',type=Path)
    parser.add_argument('--programs',type=Path)
    parser.add_argument('--toolchain',type=Path)
    args = parser.parse_args()
    report = {"schema":"helix-field-research-save-audit-v1", "status":"failed", "checkpoints":{}}
    try:
        auditor = Auditor(args.build,args.source,history=args.history,programs=args.programs,toolchain=args.toolchain)
        before,blocks = auditor.read(args.baseline.resolve(),baseline=True)
        expected = json.loads(args.expect.read_text())
        require(expected['checkpoints'], "no expected checkpoints")
        report.update(build={k:auditor.build[k] for k in ('rom_sha256','elf_sha256','source_identity_sha256','game_revision')},
            source_checkout=str(auditor.source),baseline=before,
            retained_engine_sources=auditor.engine_sources)
        for plan in expected['checkpoints']:
            path = (args.expect.parent / plan['path']).resolve()
            current,current_blocks = auditor.read(path)
            review = compare(auditor,before,current,blocks,current_blocks,plan)
            report['checkpoints'][str(path)] = {"state":current,"review":review}
        states = [before,*[x['state'] for x in report['checkpoints'].values()]]
        require(all(sha(Path(s['file']['path']).read_bytes()) == s['file']['sha256'] for s in states), "input changed during audit")
        report.update(status='passed', inputs_unchanged=True)
    except (ValueError, KeyError, OSError, struct.error, subprocess.CalledProcessError) as error:
        report['error'] = str(error)
    sources = [Path(__file__), ROOT/'scripts/audit-content-expansion-saves.py', ROOT/'companion/quest_program_service.py',
        ROOT/'companion/field_research.py',ROOT/'genetics/universal_native.py',ROOT/'genetics/genesis_snapshot.py',
        ROOT/'scripts/adopt-personalized-build.py',ROOT/'scripts/verify-helix-coral-evidence.py']
    report['audit_sources'] = {str(p):sha(p.read_bytes()) for p in sources}
    report['expectations'] = {"path":str(args.expect.resolve()),"sha256":sha(args.expect.read_bytes())}
    write_immutable(args.output,report)
    print(json.dumps({"status":report['status'],"output":str(args.output),"error":report.get('error')},sort_keys=True))
    return int(report['status']!='passed')


if __name__ == '__main__':
    raise SystemExit(main())
