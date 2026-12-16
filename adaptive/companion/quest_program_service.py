"""Explicit local qualification service for HDY1 snapshots and QPG1 programs.

Native effects and save writes remain outside this service. A trusted candidate
backend supplies records; explicit external qualification runs bounded background
jobs. Existing active instances rehydrate their exact immutable payload.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
import sqlite3
import struct
import zlib

from companion.protocol import CHARMAP
from game_agents.quest_program import CompiledRecords, ProgramError, canonical, digest, require, validate_text
from game_agents.public_lore import validate_public_encoded

SNAPSHOT_BYTES = 2912
PROGRAM_BYTES = 2384
MAX_LINE = 24576
HEADER = struct.Struct("<IHHBBBBHHII16s32sII")


def _hash(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value), "invalid_digest")
    return value


def _id(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}", value), "invalid_branch")
    return value


def _crc(raw, offset):
    return zlib.crc32(raw[:offset] + b"\0" * 4 + raw[offset + 4:]) & 0xFFFFFFFF


@dataclass(frozen=True)
class SavedSlot:
    status: int
    instance_id: str
    package_sha256: str
    serial: int
    revision: int
    checkpoint: int
    committed_effects: int
    receipt_revision: int
    outcome: int
    segment_ordinal: int = 0
    pending_effect: int = 255
    pending_binding: int = 0
    pending_token: int = 0


@dataclass(frozen=True)
class StorageSnapshot:
    store_id: str
    saved_generation: int
    mutation_revision: int
    saved_mutation_revision: int
    next_serial: int
    slots: tuple[SavedSlot, ...]
    version: int = 2
    archive_head: str = "00" * 16
    archive_count: int = 0


@dataclass(frozen=True)
class NativePartyMember:
    slot: int
    personality: int
    trainer_id: int
    species_id: int
    experience: int
    level: int
    hp: int
    max_hp: int
    status: int
    held_item: int
    ability: int
    moves: tuple[tuple[int, int, int], ...]
    is_egg: bool
    bad_egg: bool
    individual_id: str | None


@dataclass(frozen=True)
class NativeSnapshot:
    build_sha256: str
    branch_id: str
    snapshot_sha256: str
    sequence: int
    save_counter: int
    trainer_id: int
    language: str
    map_group: int
    map_number: int
    x: int
    y: int
    money: int
    founder_status: int
    founder_slot: int | None
    expedition_flags: int | None
    condition: int | None
    sample_available: int | None
    expansion_state: int
    station_state: int
    party: tuple[NativePartyMember, ...]
    # Empty slots are retained so capacity is known, not guessed from items.
    inventory: tuple[tuple[int, int, int, int], ...]
    storage: StorageSnapshot
    field_culture: int | None = None
    field_collections: int | None = None
    field_processed: int | None = None
    field_research_flags: int | None = None

    def quantity(self, item):
        require(type(item) is int and 1 <= item <= 65535, "invalid_item")
        return sum(quantity for _, _, identifier, quantity in self.inventory if identifier == item)


def decode_storage(raw):
    require(isinstance(raw, bytes) and len(raw) == 256, "storage_size")
    magic, version, size, generation, mutation, serial = struct.unpack_from("<IHHIII", raw)
    stored_crc, saved_mutation = struct.unpack_from("<II", raw, 36)
    head, count = raw[44:60].hex(), struct.unpack_from("<I", raw, 60)[0]
    require(magic == 0x32534348 and version in (2, 3, 4, 5) and size == 256 and mutation > 0 and serial > 0
            and saved_mutation <= mutation and any(raw[20:36])
            and (not any(raw[44:64]) if version == 2 else
                 ((count == 0) == (not any(raw[44:60]))
                  and count < (serial if version == 3 else mutation)))
            and stored_crc == _crc(raw, 36), "invalid_storage_snapshot")
    slots, serials, instances = [], set(), set()
    for index in range(2):
        slot = raw[64 + index * 96:160 + index * 96]
        instance, package, number, revision, checkpoint, status, pending, mask, mask2, binding, token, receipt, outcome = struct.unpack_from(
            "<16s32sIIHBBIIIIII", slot)
        require(status in {0, 1, 2}, "invalid_storage_status")
        if status == 0:
            require(not any(slot), "nonempty_free_slot")
        else:
            require(0 < number < serial and revision > 0 and checkpoint < 32 and any(instance) and any(package)
                    and 0 < receipt <= mutation and mask2 == 0
                    and (not any(slot[84:]) if version < 5 else not any(slot[88:]))
                    and (version < 5 or struct.unpack_from("<I",slot,84)[0] < revision)
                    and (status != 1 or outcome == 0), "invalid_storage_slot")
            require(number not in serials and instance not in instances, "duplicate_storage_slot")
            serials.add(number)
            instances.add(instance)
            require((pending == 255 and binding == token == 0)
                    or (pending < 32 and status == 1 and binding > 0 and token > 0 and not mask & (1 << pending)),
                    "invalid_pending_effect")
        slots.append(SavedSlot(status, instance.hex(), package.hex(), number, revision, checkpoint, mask, receipt, outcome,
                               struct.unpack_from("<I",slot,84)[0] if version == 5 else 0,pending,binding,token))
    require(version != 3 or count + sum(s.status != 0 for s in slots) < serial,
            "invalid_storage_archive_count")
    return StorageSnapshot(raw[20:36].hex(), generation, mutation, saved_mutation, serial,
                           tuple(slots), version, head, count)


def decode_snapshot(raw, build_sha256, branch):
    """Decode the exact native capture ABI, without reading live emulator memory.

    Boxed roster, nicknames, badges and action history are unavailable in
    this ABI. They are not synthesized from the retained integers.
    """
    _hash(build_sha256)
    _id(branch)
    require(isinstance(raw, bytes) and len(raw) == SNAPSHOT_BYTES, "snapshot_size")
    h = struct.unpack_from("<32I", raw)
    require(h[0] == 0x31584754 and h[1] in (1, 2) and h[2] == SNAPSHOT_BYTES and h[3] > 0 and h[6] in {0, 1}
            and h[7] <= 127 and h[8] <= 127 and h[12] <= 6 and 5 <= h[13] <= 256
            and h[14] <= 5 and h[22] <= h[12]
            and (h[23] == 0 and not any(h[26:]) if h[1] == 1 else h[23] == 0x31524648)
            and ((h[14] in {1, 3}) == (h[22] > 0)), "invalid_snapshot_header")
    storage = decode_storage(raw[-256:])
    require((h[20], h[21]) == (storage.next_serial, storage.mutation_revision), "torn_storage_snapshot")
    party = []
    for index in range(6):
        p = struct.unpack_from("<20I", raw, 128 + index * 80)
        if index >= h[12]:
            require(not any(p), "nonzero_unused_party")
            continue
        require(1 <= p[2] <= 65535 and 1 <= p[4] <= 100 and p[5] <= p[6] <= 65535 and p[6] > 0
                and p[8] <= 65535 and p[9] <= 65535 and p[14] <= 3, "invalid_party_snapshot")
        moves = tuple((word & 65535, word >> 16, (p[19] >> (8 * index)) & 255) for index, word in enumerate(p[10:14]))
        require(all(pp <= max_pp and (move != 0 or pp == max_pp == 0) for move, pp, max_pp in moves), "invalid_move_snapshot")
        namespace = struct.pack("<III", *p[15:18])
        require((p[18] == 0) == (not any(namespace)), "invalid_individual_identity")
        individual = namespace.hex() + ":" + str(p[18]) if p[18] else None
        party.append(NativePartyMember(index, *p[:10], moves, bool(p[14] & 1), bool(p[14] & 2), individual))
    inventory = []
    pockets = {index: [] for index in range(5)}
    for index in range(256):
        values = struct.unpack_from("<4H", raw, 608 + index * 8)
        if index >= h[13]:
            require(not any(values), "nonzero_unused_inventory")
            continue
        pocket, slot, item, quantity = values
        require(pocket in pockets and quantity <= 999 and (item == 0) == (quantity == 0), "invalid_inventory_snapshot")
        pockets[pocket].append(slot)
        inventory.append(values)
    require(all(slots == list(range(len(slots))) and slots for slots in pockets.values()), "incomplete_inventory_snapshot")
    def signed(value):
        result = value if value < 0x80000000 else value - 0x100000000
        require(-32768 <= result <= 32767, "invalid_map_position")
        return result
    unknown = h[15] == 0xFFFFFFFF
    if not unknown:
        flags = h[15]
        require(flags <= 127 and h[16] <= 2 and h[17] <= 1
                and (flags == 0 and h[16] == h[17] == 0 or flags & 1)
                and (not flags & 64 or flags & 6 == 6)
                and (not flags & 8 or flags & 64)
                and (not flags & 16 or flags & 8)
                and (not flags & 32 or flags & 16)
                and (not flags or ((h[16] in {1, 2} and h[17] == 0) if flags & 8 else h[16] == 0 and h[17] == 1)),
                "invalid_expedition_snapshot")
    if h[1] == 2:
        from companion.field_research import validate_capture
        validate_capture(h, party)
    return NativeSnapshot(build_sha256, branch, sha256(raw).hexdigest(), h[3], h[4], h[5],
        "en" if h[6] == 0 else "pt-BR", h[7], h[8], signed(h[9]), signed(h[10]), h[11], h[14],
        None if h[22] == 0 else h[22] - 1,
        None if unknown else h[15], None if unknown else h[16], None if unknown else h[17], h[18], h[19],
        tuple(party), tuple(inventory), storage,
        *(h[26:30] if h[1] == 2 else (None, None, None, None)))


def wrap_records(records, *, serial, instance_id, program_revision=1):
    require(isinstance(records, CompiledRecords), "compiled_records_required")
    require(type(serial) is int and 1 <= serial <= 0xFFFFFFFF and type(program_revision) is int
            and 1 <= program_revision <= 0xFFFFFFFF, "program_instance_bounds")
    if isinstance(instance_id, str):
        require(re.fullmatch(r"[a-f0-9]{32}", instance_id), "invalid_instance_id")
        instance_id = bytes.fromhex(instance_id)
    require(isinstance(instance_id, bytes) and len(instance_id) == 16 and any(instance_id), "invalid_instance_id")
    _hash(records.program_sha256)
    require(records.language in {"en", "pt-BR"} and len(records.node_bytes) % 16 == 0
            and len(records.choice_bytes) % 8 == 0 and 1 <= len(records.node_bytes) // 16 <= 32
            and len(records.choice_bytes) // 8 <= 32 and 0 < len(records.text_bytes) <= 1536, "record_geometry")
    format_version = getattr(records, "format_version", 1)
    segment = getattr(records, "segment_ordinal", 0)
    require(format_version in (1, 2) and type(segment) is int and 0 <= segment <= 0xffffffff
            and (format_version == 2 or segment == 0), "program_segment_format")
    header = HEADER.pack(0x31475051, format_version, PROGRAM_BYTES, len(records.node_bytes) // 16,
        len(records.choice_bytes) // 8, 0, int(records.language == "pt-BR"), len(records.text_bytes), 0,
        serial, program_revision, instance_id, bytes.fromhex(records.program_sha256), 0, segment)
    raw = bytearray(header + records.node_bytes.ljust(512, b"\0")
                    + records.choice_bytes.ljust(256, b"\0") + records.text_bytes.ljust(1536, b"\0"))
    struct.pack_into("<I", raw, 72, _crc(raw, 72))
    validate_payload(bytes(raw))
    return bytes(raw)


def validate_payload(raw, *, capabilities=0x1FFE):
    """Host mirror of the structural C validator; native validates independently."""
    require(isinstance(raw, bytes) and len(raw) == PROGRAM_BYTES, "program_size")
    magic, version, size, count, choices, entry, locale, text_size, zero, serial, revision, instance, package, crc, zero2 = HEADER.unpack_from(raw)
    require((magic, version) in ((0x31475051, 1), (0x31475051, 2)) and size == PROGRAM_BYTES and 1 <= count <= 32 and choices <= 32
            and entry == 0 and locale <= 1 and 0 < text_size <= 1536 and zero == 0 and (version == 2 or zero2 == 0)
            and serial > 0 and revision > 0 and zero2 < revision and any(instance) and any(package) and crc == _crc(raw, 72)
            and not any(raw[80 + count * 16:592]) and not any(raw[592 + choices * 8:848])
            and not any(raw[848 + text_size:]), "invalid_program_header")
    used, reached, choice_index = set(), {0}, 0
    glyphs = set(CHARMAP.values())
    def text(offset, length, label=False):
        require(length >= 2 and offset + length <= text_size, "invalid_text_range")
        value = raw[848 + offset:848 + offset + length]
        require(value[-1] == 255 and all(c in glyphs or c == 254 for c in value[:-1]), "invalid_native_text")
        validate_public_encoded(value[:-1])
        reverse = {code: char for char, code in CHARMAP.items()}
        validate_text("".join("\n" if code == 254 else reverse[code] for code in value[:-1]), label=label)
        lines = value[:-1].split(b"\xfe")
        require(len(lines) <= (1 if label else 2) and all(0 < len(line) <= (20 if label else 30) for line in lines), "invalid_native_lines")
        used.update(range(offset, offset + length))
    for index in range(count):
        op, cap, nxt, alt, offset, length, arg, condition, start, amount, reserved = struct.unpack_from("<BBBBHHHHHBB", raw, 80 + index * 16)
        require(index in reached and 1 <= op <= (6 if version == 2 else 5) and reserved == 0, "invalid_program_node")
        text(offset, length)
        require((op in {2, 3} and 1 <= cap <= 12 and capabilities & (1 << cap))
                or (op not in {2, 3} and cap == arg == condition == 0), "unsupported_program_capability")
        if op == 1:
            require(1 <= amount <= (32 if version == 2 else 4) and start == choice_index and start + amount <= choices
                    and nxt == alt == 255, "invalid_choice_node")
            for at in range(start, start + amount):
                target, c0, off, size, c1 = struct.unpack_from("<BBHHH", raw, 592 + at * 8)
                require(index < target < count and c0 == c1 == 0, "invalid_choice_target")
                reached.add(target)
                text(off, size, True)
            choice_index += amount
        else:
            require(start == amount == 0, "unexpected_choice_data")
            if op in (5, 6):
                require(nxt == alt == 255, "invalid_end")
            else:
                require(index < nxt < count, "invalid_forward_target")
                reached.add(nxt)
                if alt != 255:
                    require(op in {2, 3} and index < alt < count, "invalid_alternate")
                    reached.add(alt)
    require(choice_index == choices and len(used) == text_size, "unreferenced_program_data")
    return {"package_sha256": package.hex(), "instance_id": instance.hex(), "serial": serial,
            "revision": revision, "language": "en" if locale == 0 else "pt-BR", "node_count": count, "format_version": version, "segment_ordinal": zero2 if version == 2 else 0}


@dataclass(frozen=True)
class Eligibility:
    founder_status: int = 1
    flags_all: int = 0
    flags_none: int = 0
    condition: int | None = None
    station_states: tuple[int, ...] = ()
    items: tuple[tuple[int, int], ...] = ()
    map_id: tuple[int, int] | None = None
    sample_available: int | None = None
    needs_hp: bool = False
    needs_pp: bool = False
    needs_training: bool = False
    field_research_required: int = 0
    field_culture: int | None = None

    def __post_init__(self):
        require(type(self.founder_status) is int and 0 <= self.founder_status <= 5
                and type(self.flags_all) is int and 0 <= self.flags_all <= 65535
                and type(self.flags_none) is int and 0 <= self.flags_none <= 65535
                and not self.flags_all & self.flags_none
                and (self.condition is None or type(self.condition) is int and 0 <= self.condition <= 2)
                and type(self.station_states) is tuple and len(self.station_states) <= 16
                and all(type(v) is int and 0 <= v <= 65535 for v in self.station_states)
                and type(self.items) is tuple and len(self.items) <= 16
                and (self.map_id is None or type(self.map_id) is tuple and len(self.map_id) == 2
                     and all(type(v) is int and 0 <= v <= 127 for v in self.map_id))
                and (self.sample_available is None or type(self.sample_available) is int and self.sample_available in {0, 1})
                and type(self.needs_hp) is bool and type(self.needs_pp) is bool
                and type(self.needs_training) is bool
                and type(self.field_research_required) is int and 0 <= self.field_research_required <= 127
                and (self.field_culture is None or type(self.field_culture) is int and self.field_culture in (0, 1)),
                "invalid_eligibility_rule")
        require(all(type(pair) is tuple and len(pair) == 2 and all(type(v) is int for v in pair)
                    and 1 <= pair[0] <= 65535 and 1 <= pair[1] <= 999 for pair in self.items)
                and len({pair[0] for pair in self.items}) == len(self.items), "invalid_item_requirement")

    def available(self, snapshot, trainer_context=None):
        founder = next((p for p in snapshot.party if p.slot == snapshot.founder_slot), None)
        return (snapshot.founder_status == self.founder_status
                and (not (self.flags_all or self.flags_none) or snapshot.expedition_flags is not None
                     and snapshot.expedition_flags & self.flags_all == self.flags_all
                     and not snapshot.expedition_flags & self.flags_none)
                and (self.condition is None or snapshot.condition == self.condition)
                and (not self.station_states or snapshot.station_state in self.station_states)
                and (self.map_id is None or self.map_id == (snapshot.map_group, snapshot.map_number))
                and (self.sample_available is None or snapshot.sample_available == self.sample_available)
                and (not self.needs_hp or founder is not None and founder.hp < founder.max_hp)
                and (not self.needs_pp or founder is not None and any(pp < maximum for _, pp, maximum in founder.moves))
                and (not self.needs_training or trainer_context is not None and trainer_context.progress is not None
                     and "training_available" in trainer_context.progress.equipment)
                and (not self.field_research_required or snapshot.field_research_flags is not None
                     and not snapshot.field_research_flags & 128
                     and snapshot.field_research_flags & self.field_research_required == self.field_research_required)
                and (self.field_culture is None or snapshot.field_culture == self.field_culture)
                and all(snapshot.quantity(item) >= quantity for item, quantity in self.items))


@dataclass(frozen=True)
class QualificationCandidate:
    records: CompiledRecords
    build_sha256: str
    revision: int
    eligibility: Eligibility = Eligibility()


class _CandidateNeeded(Exception):
    def __init__(self,arguments,trainer_context):
        self.arguments,self.trainer_context=arguments,trainer_context


class QualificationService:
    """Explicit candidate backend; never confers release/native_verified status."""
    def __init__(self, path, *, build_sha256, backend, context_adapter=None, history_store=None, capability_mask=0x01FE,
                 project_broker=None):
        self.build_sha256, self.backend = _hash(build_sha256), backend
        require(type(capability_mask) is int and capability_mask in {0x01FE, 0x03FE, 0x1BFE}, "candidate_capability_mask")
        self.capability_mask = capability_mask
        self.context_adapter,self.history_store=context_adapter,history_store
        if context_adapter is not None and history_store is not None and getattr(context_adapter, "archive_reader", None) is None:
            context_adapter.archive_reader = history_store.project
        self.project_broker = project_broker
        require(project_broker is None or context_adapter is not None
                and getattr(backend, "accepts_project_requests", False), "project_broker_backend_required")
        if project_broker is not None and callable(getattr(backend, "bind_preference_journal", None)):
            backend.bind_preference_journal(project_broker.preferences)
        if getattr(backend,"segmented",False):
            require(history_store is not None and context_adapter is not None,"segmented_adapters_required")
            from companion.quest_segment_service import SegmentService
            from companion.quest_segment_backend import native_admission
            if callable(getattr(backend,'admission_context',None)):
                context_factory=lambda snapshot,ring:backend.admission_context(snapshot,ring,
                    trainer_context=self.latest_context if self.latest_context is not None
                    and self.latest_context.provenance.revision==snapshot.sequence
                    and self.latest_context.provenance.branch_id==snapshot.branch_id
                    and self.latest_context.provenance.save_history_id=='native-'+snapshot.storage.store_id else None)
            else:context_factory=lambda snapshot,ring:native_admission(snapshot,ring,registry=backend.registry)
            self.segment_service=SegmentService(history_store,context_factory=context_factory,max_successor_attempts=8,
                successor_producer=getattr(backend,'segment_successor',None))
        self.latest_context=None
        self.background_tasks = {}
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS qualification_config(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS qualification_payloads(
              branch TEXT NOT NULL,store_id TEXT NOT NULL,serial INTEGER NOT NULL,locale TEXT NOT NULL,
              instance TEXT NOT NULL,package TEXT NOT NULL,payload BLOB NOT NULL,checksum TEXT NOT NULL,
              rule TEXT NOT NULL,PRIMARY KEY(branch,store_id,serial,locale));
            CREATE TABLE IF NOT EXISTS qualification_versions(
              branch TEXT NOT NULL,store_id TEXT NOT NULL,serial INTEGER NOT NULL,locale TEXT NOT NULL,
              instance TEXT NOT NULL,package TEXT NOT NULL,payload BLOB NOT NULL,checksum TEXT NOT NULL,
              rule TEXT NOT NULL,PRIMARY KEY(branch,store_id,serial,package,locale));
            CREATE TABLE IF NOT EXISTS qualification_jobs(
              id TEXT PRIMARY KEY,state TEXT NOT NULL,payload BLOB);
        """)
        old = self.db.execute("SELECT value FROM qualification_config WHERE key='build'").fetchone()
        require(old is None or old[0] == build_sha256, "qualification_build_changed")
        self.db.execute("INSERT OR IGNORE INTO qualification_config VALUES('build',?)", (build_sha256,))
        old_mask = self.db.execute("SELECT value FROM qualification_config WHERE key='capabilities'").fetchone()
        require(old_mask is None or old_mask[0] == str(capability_mask), "qualification_capabilities_changed")
        self.db.execute("INSERT OR IGNORE INTO qualification_config VALUES('capabilities',?)", (str(capability_mask),))
        if context_adapter is not None and getattr(context_adapter, "project_reader", None) is None:
            from companion.project_context import PublicProjectReader
            history_path = None if history_store is None else history_store.db.execute("PRAGMA database_list").fetchone()[2]
            context_adapter.project_reader = PublicProjectReader(path, build_sha256=build_sha256, history=history_path)
        self.semaphore = asyncio.Semaphore(1)

    def close(self):
        self.db.close()

    def resolve(self, snapshot, *, slot, language, session_id=None, ring=None,
                supplement=None,_candidate=None, _prepared_context=None, _defer_backend=False):
        require(isinstance(snapshot, NativeSnapshot) and snapshot.build_sha256 == self.build_sha256
                and type(slot) is int and slot in {0, 1} and language == snapshot.language, "request_binding_mismatch")
        selected = snapshot.storage.slots[slot]
        require(selected.status != 2, "completed_slot_requires_archive")
        if selected.status and hasattr(self,"segment_service"):
            scope=self.segment_service.scope(snapshot.branch_id,snapshot.storage.store_id,selected.serial,selected.instance_id)
            exists=self.segment_service.db.execute('SELECT 1 FROM segment_programs WHERE scope=? AND package=? AND locale=?',
                (scope,selected.package_sha256,language)).fetchone()
            if exists:
                raw,segment,_=self.segment_service.payload(scope,selected.package_sha256,language)
                require((segment.segment_ordinal,segment.revision)==(selected.segment_ordinal,selected.revision),"active_segment_mismatch")
                return raw
        serial = selected.serial if selected.status else snapshot.storage.next_serial
        key = (snapshot.branch_id, snapshot.storage.store_id, serial, language)
        old = self.db.execute("SELECT * FROM qualification_payloads WHERE branch=? AND store_id=? AND serial=? AND locale=?", key).fetchone()
        initial = old
        if selected.status:
            version = self.db.execute("SELECT * FROM qualification_versions WHERE branch=? AND store_id=? AND serial=? AND locale=? AND package=?",
                                      (*key, selected.package_sha256)).fetchone()
            if version is not None:
                old = version
            if self.history_store is not None and (old is None or old['package'] != selected.package_sha256):
                from companion.inactive_projects import archived_active_payload
                archived = archived_active_payload(self.history_store, storage=snapshot.storage,
                    branch=snapshot.branch_id, slot=slot, language=language)
                if archived is not None:
                    return archived  # Exact archived bytes; no planning or new acceptance.
        if old:
            require(sha256(old["payload"]).hexdigest() == old["checksum"], "retained_payload_corrupt")
            meta = validate_payload(old["payload"], capabilities=self.capability_mask)
            require(meta["segment_ordinal"] == snapshot.storage.slots[slot].segment_ordinal, "retained_segment_mismatch")
            require(meta["serial"] == serial and meta["language"] == language and meta["instance_id"] == old["instance"]
                    and meta["package_sha256"] == old["package"], "retained_payload_binding")
            if selected.status:
                require((selected.instance_id, selected.package_sha256, selected.revision)
                        == (meta["instance_id"], meta["package_sha256"], meta["revision"]), "active_package_mismatch")
            else:
                rule = json.loads(old["rule"])
                rule["station_states"] = tuple(rule["station_states"])
                rule["items"] = tuple(tuple(item) for item in rule["items"])
                if rule.get("map_id") is not None:
                    rule["map_id"] = tuple(rule["map_id"])
                eligibility = Eligibility(**rule)
                training_context = None
                if eligibility.needs_training and self.context_adapter is not None:
                    training_context = self.context_adapter.observe(snapshot, session_id=session_id, ring=ring, supplement=supplement)
                require(eligibility.available(snapshot, training_context), "offer_no_longer_feasible")
            if self.project_broker is not None and initial is not None:
                require(sha256(initial["payload"]).hexdigest() == initial["checksum"], "retained_payload_corrupt")
                published = validate_payload(initial["payload"], capabilities=self.capability_mask)
                require((published["serial"],published["language"],published["instance_id"],published["package_sha256"])
                        == (serial,language,initial["instance"],initial["package"]), "retained_payload_binding")
                self.project_broker.reconcile_publication(native_job=digest(["HDY1",self.build_sha256,
                    snapshot.branch_id,snapshot.storage.store_id,serial]),instance_id=published["instance_id"],
                    serial=serial,package=published["package_sha256"],language=language)
            return old["payload"]
        require(not selected.status, "active_package_missing")
        require(serial < 0xFFFFFFFF, "serial_exhausted")
        if _prepared_context is not None:
            self.latest_context=_prepared_context
        elif self.context_adapter is not None:
            self.latest_context=self.context_adapter.observe(snapshot,session_id=session_id,ring=ring,supplement=supplement)
        arguments={"slot":slot,"language":language}
        if getattr(self.backend,"accepts_trainer_context",False):
            require(self.latest_context is not None,"trainer_context_adapter_required")
            arguments["trainer_context"]=self.latest_context
        if self.project_broker is not None:
            native_job = digest(["HDY1", self.build_sha256, snapshot.branch_id, snapshot.storage.store_id, serial])
            arguments["project_request"] = self.project_broker.claim(self.latest_context, native_job=native_job)
        if _candidate is None and _defer_backend:
            raise _CandidateNeeded(arguments,self.latest_context)
        candidate = self.backend(snapshot, **arguments) if _candidate is None else _candidate
        require(isinstance(candidate, QualificationCandidate) and candidate.build_sha256 == self.build_sha256
                and candidate.records.language == language and candidate.eligibility.available(snapshot, self.latest_context), "no_feasible_candidate")
        instance = sha256(canonical([snapshot.branch_id, snapshot.storage.store_id, serial,
                                    candidate.records.program_sha256]).encode()).digest()[:16]
        from dataclasses import asdict
        variants = self.backend.localizations(snapshot, candidate) if hasattr(self.backend, "localizations") else (candidate,)
        variants = tuple(variants)
        require(1 <= len(variants) <= 2 and len({v.records.language for v in variants}) == len(variants), "invalid_package_localizations")
        rows, selected_payload = [], None
        for variant in variants:
            require(isinstance(variant, QualificationCandidate) and variant.build_sha256 == candidate.build_sha256
                    and variant.revision == candidate.revision and variant.eligibility == candidate.eligibility
                    and variant.records.program_sha256 == candidate.records.program_sha256, "localized_package_mismatch")
            raw = wrap_records(variant.records, serial=serial, instance_id=instance, program_revision=variant.revision)
            validate_payload(raw, capabilities=self.capability_mask)
            rows.append((snapshot.branch_id, snapshot.storage.store_id, serial, variant.records.language,
                         instance.hex(), variant.records.program_sha256, raw, sha256(raw).hexdigest(),
                         canonical(asdict(variant.eligibility))))
            if variant.records.language == language:
                selected_payload = raw
        require(selected_payload is not None, "requested_package_locale_missing")
        from companion.quest_segment_backend import EpisodeCandidate
        is_episode=isinstance(candidate,EpisodeCandidate)
        if is_episode:
            require(hasattr(self,"segment_service"),"segment_service_unavailable")
            self.segment_service.retain_admitted_episode(snapshot,serial=serial,instance=instance,candidate=candidate)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.executemany("INSERT INTO qualification_payloads VALUES(?,?,?,?,?,?,?,?,?)", rows)
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        if hasattr(self.backend, "published") and not is_episode:
            self.backend.published(instance.hex(), candidate.records.program_sha256)
        if arguments.get("project_request") is not None:
            self.project_broker.publish(arguments["project_request"], instance_id=instance.hex(), serial=serial,
                                        package=candidate.records.program_sha256)
        return selected_payload

    async def resolve_for_transport(self,snapshot,**arguments):
        if not getattr(self.backend,"requires_worker_thread",False):
            return self.resolve(snapshot,**arguments)
        try:
            return self.resolve(snapshot,**arguments,_defer_backend=True)
        except _CandidateNeeded as needed:
            # The SDK producer opens/closes each SQLite transaction on its caller
            # thread; only the graph runs here. Service SQLite stays on this loop.
            candidate_arguments, candidate_context = needed.arguments, needed.trainer_context
            async def work():
                try:
                    candidate=await asyncio.to_thread(self.backend,snapshot,**candidate_arguments)
                except BaseException as error:
                    if candidate_arguments.get("project_request") is not None:
                        self.project_broker.finish(candidate_arguments["project_request"], state="unavailable"
                            if str(error) in {"project_constraints_unavailable", "no_feasible_candidate", "sample_constraint_unavailable"}
                            else "unknown")
                    raise
                latest = self.latest_context
                try:
                    return self.resolve(snapshot,**arguments,_candidate=candidate,_prepared_context=candidate_context)
                finally:
                    # An older background proposal cannot replace a newer observed
                    # context; publication retains its own captured eligibility.
                    self.latest_context = latest
            if getattr(self.backend, "background_candidates", False):
                key = digest(["HDY1", self.build_sha256, snapshot.branch_id, snapshot.storage.store_id,
                              snapshot.storage.next_serial])
                if candidate_arguments.get("project_request") is not None:
                    key = digest([key, candidate_arguments["project_request"].job_id])
                ready = await self.background_result(key, work)
                if ready is None:
                    return None
                # Job bytes alone lack the retained eligibility/locale binding.
                # A missing cache row cannot bypass normal reentry admission.
                try:
                    return self.resolve(snapshot, **arguments, _defer_backend=True)
                except _CandidateNeeded:
                    raise ValueError("completed_planning_payload_missing") from None
            return await work()

    async def background_result(self, identity, work):
        """One durable attempt per native job identity; no inference retry on reentry."""
        row = self.db.execute("SELECT state,payload FROM qualification_jobs WHERE id=?", (identity,)).fetchone()
        if row:
            if row["state"] == "complete":
                validate_payload(row["payload"], capabilities=self.capability_mask)
                return row["payload"]
            require(identity in self.background_tasks and not self.background_tasks[identity].done(),
                    "planning_outcome_unknown")
            return None
        require(sum(not task.done() for task in self.background_tasks.values()) < 2, "planning_capacity")
        self.db.execute("INSERT INTO qualification_jobs VALUES(?,'running',NULL)", (identity,))
        async def dispatch():
            try:
                raw = await work()
                validate_payload(raw, capabilities=self.capability_mask)
                self.db.execute("UPDATE qualification_jobs SET state='complete',payload=? WHERE id=?", (raw, identity))
            except BaseException as error:
                self.db.execute("UPDATE qualification_jobs SET state='unknown' WHERE id=?", (identity,))
                if isinstance(error, asyncio.CancelledError):
                    raise
        self.background_tasks = {key: task for key, task in self.background_tasks.items() if not task.done()}
        self.background_tasks[identity] = asyncio.create_task(dispatch())
        return None

    async def successor_for_transport(self, snapshot, control_raw, old_payload, **arguments):
        from companion.quest_successor_service import decode_control, prepare_successor
        if struct.unpack_from("<I",control_raw,4)[0]==2 and validate_payload(old_payload,capabilities=self.capability_mask)["format_version"]==2:
            control=decode_control(control_raw,snapshot)
            if control['goal']==4 or not getattr(self.backend,'background_candidates',False):
                return await prepare_successor(self,snapshot,control_raw,old_payload,**arguments)
            context=self.segment_service._context(snapshot,arguments.get('ring'))
            identity=digest(['HNS2',self.build_sha256,snapshot.branch_id,snapshot.storage.store_id,
                control['serial'],control['package_sha256'],control['checkpoint'],control['committed_effect_mask'],
                control['goal'],context.facts,context.resources])
            raw=await self.background_result(identity,lambda:prepare_successor(self,snapshot,control_raw,old_payload,**arguments))
            if raw is None:return None
            return self.segment_service.validate_successor_response(snapshot,control_raw,old_payload,raw,
                **{key:arguments[key] for key in ('language','session_id','ring')})
        if not getattr(self.backend, "background_candidates", False):
            return await prepare_successor(self, snapshot, control_raw, old_payload, **arguments)
        control = decode_control(control_raw, snapshot)
        require(self.resolve(snapshot, slot=control["slot"], **arguments) == old_payload, "successor_old_payload_mismatch")
        native_job = identity = digest(["HNS1", self.build_sha256, snapshot.branch_id, snapshot.storage.store_id,
                           control["serial"], control["package_sha256"], control["checkpoint"],
                           control["committed_effect_mask"], control["goal"]])
        context = self.context_adapter.observe(snapshot, session_id=arguments.get("session_id"),
            ring=arguments.get("ring"), supplement=arguments.get("supplement"))
        self.latest_context = context
        if self.project_broker is not None:
            project_request = self.project_broker.claim(context, native_job=identity)
            if project_request is not None:
                identity = digest([identity, project_request.job_id])
        raw = await self.background_result(identity, lambda: prepare_successor(self, snapshot, control_raw, old_payload,
                                                                             **arguments, _prepared_context=context))
        if raw is None:
            return None
        package = validate_payload(raw, capabilities=self.capability_mask)["package_sha256"]
        row = self.db.execute("SELECT payload,rule FROM qualification_versions WHERE branch=? AND store_id=? AND serial=? AND package=? AND locale=?",
            (snapshot.branch_id, snapshot.storage.store_id, control["serial"], package, arguments["language"])).fetchone()
        require(row is not None, "retained_successor_locale_missing")
        rule = json.loads(row["rule"])
        for field in ("station_states", "items"):
            rule[field] = tuple(tuple(v) if isinstance(v, list) else v for v in rule[field])
        if rule["map_id"] is not None:
            rule["map_id"] = tuple(rule["map_id"])
        require(Eligibility(**rule).available(snapshot, context), "successor_no_longer_feasible")
        if self.project_broker is not None:
            metadata = validate_payload(row["payload"],capabilities=self.capability_mask)
            self.project_broker.reconcile_publication(native_job=native_job,instance_id=metadata["instance_id"],
                serial=metadata["serial"],package=metadata["package_sha256"],language=metadata["language"])
        return row["payload"]

    async def handle(self, reader, writer):
        seq = 0
        transport = "HDY1"
        try:
            while True:
                # An explicit emulator connection may wait through long menus.
                # Native request leases start only after publication, not connect.
                line = await reader.readline()
                if not line:
                    return
                seq = 0
                require(len(line) <= MAX_LINE and line.endswith(b"\n"), "invalid_request_frame")
                fields = line[:-1].decode("ascii").split("|")
                transport = fields[0] if fields[0] in ("HNS1","HNS2") else "HDY1"
                if transport in ("HNS1","HNS2"):
                    require(len(fields) in (9, 11, 12) and fields[:2] == [transport, "REQ"]
                            and re.fullmatch(r"[1-9][0-9]{0,9}", fields[2]) and fields[3] in {"en", "pt-BR"}
                            and fields[5] in {"0", "1"} and re.fullmatch(r"[a-f0-9]{5824}", fields[6])
                            and re.fullmatch(r"[a-f0-9]{256}", fields[7]) and re.fullmatch(r"[a-f0-9]{4768}", fields[8]),
                            "invalid_successor_frame")
                    seq = int(fields[2])
                    require(seq <= 0xFFFFFFFF, "sequence_bounds")
                    snapshot = decode_snapshot(bytes.fromhex(fields[6]), self.build_sha256, fields[4])
                    session_id, ring, supplement = None, None, None
                    if len(fields) >= 11:
                        require(self.history_store is not None and re.fullmatch(r"[a-f0-9]{2176}", fields[10]), "native_history_unavailable")
                        session_id = _id(fields[9])
                        ring = self.history_store.observe(bytes.fromhex(fields[10]), branch=fields[4], session=session_id)
                    if len(fields) == 12:
                        from companion.trainer_supplement import decode_supplement
                        require(re.fullmatch(r"[a-f0-9]{4488}", fields[11]), "invalid_context_supplement")
                        supplement = decode_supplement(bytes.fromhex(fields[11]), snapshot, native_epoch=ring.epoch)
                    from companion.quest_successor_service import decode_control
                    control = decode_control(bytes.fromhex(fields[7]), snapshot)
                    require(control["sequence"] == seq and control["slot"] == int(fields[5])
                            and control["format_version"]==int(transport[-1]), "successor_wire_binding")
                    async with self.semaphore:
                        raw = await self.successor_for_transport(snapshot, bytes.fromhex(fields[7]), bytes.fromhex(fields[8]),
                                                      language=fields[3], session_id=session_id, ring=ring, supplement=supplement)
                    if raw is None:
                        writer.write(f"{transport}|UNAVAILABLE|{seq}|planning_pending\n".encode())
                        await writer.drain()
                        continue
                    package = validate_payload(raw, capabilities=self.capability_mask)["package_sha256"]
                    ack=""
                    if transport=="HNS2":
                        if control["goal"]==4:
                            require(hasattr(self,"segment_service"),"segment_service_unavailable")
                            ack="|"+str(self.segment_service.response_ack(snapshot,bytes.fromhex(fields[7]),raw))
                        else:
                            meta=validate_payload(raw,capabilities=self.capability_mask)
                            require((meta["serial"],meta["instance_id"],meta["revision"],meta["segment_ordinal"],meta["language"])
                                == (control["serial"],control["instance_id"],control["revision"]+1,control["segment_ordinal"],fields[3]),
                                "successor_insegment_ack_binding")
                            ack="|0"
                    writer.write(f"{transport}|PROGRAM|{seq}|{package}|{raw.hex()}{ack}\n".encode())
                    await writer.drain()
                    continue
                if fields[0] in ("HHR1", "HHR2", "HHR3"):
                    require(self.history_store is not None, "native_history_unavailable")
                    writer.write(self.handle_history(fields).encode())
                    await writer.drain()
                    continue
                require(len(fields) in (7, 9, 10) and fields[:2] == ["HDY1", "REQ"]
                        and re.fullmatch(r"[1-9][0-9]{0,9}", fields[2]) and fields[3] in {"en", "pt-BR"}
                        and fields[5] in {"0", "1"} and re.fullmatch(r"[a-f0-9]{5824}", fields[6]), "invalid_request_frame")
                seq = int(fields[2])
                require(seq <= 0xFFFFFFFF, "sequence_bounds")
                snapshot = decode_snapshot(bytes.fromhex(fields[6]), self.build_sha256, fields[4])
                require(snapshot.sequence == seq, "snapshot_sequence_mismatch")
                session_id, ring, supplement = None, None, None
                if len(fields) >= 9:
                    require(self.history_store is not None and re.fullmatch(r"[a-f0-9]{2176}", fields[8]), "native_history_unavailable")
                    session_id = _id(fields[7])
                    ring = self.history_store.observe(bytes.fromhex(fields[8]), branch=fields[4], session=session_id)
                if len(fields)==10:
                    from companion.trainer_supplement import decode_supplement
                    require(re.fullmatch(r"[a-f0-9]{4488}",fields[9]),"invalid_context_supplement")
                    supplement=decode_supplement(bytes.fromhex(fields[9]),snapshot,native_epoch=ring.epoch)
                async with self.semaphore:
                    raw = await self.resolve_for_transport(snapshot, slot=int(fields[5]), language=fields[3], session_id=session_id, ring=ring,supplement=supplement)
                if raw is None:
                    writer.write(f"HDY1|UNAVAILABLE|{seq}|planning_pending\n".encode())
                    await writer.drain()
                    continue
                package = validate_payload(raw, capabilities=self.capability_mask)["package_sha256"]
                writer.write(f"HDY1|PROGRAM|{seq}|{package}|{raw.hex()}\n".encode())
                await writer.drain()
        except (ValueError, TypeError, UnicodeError, TimeoutError, ConnectionError, sqlite3.Error) as error:
            code=str(error)
            if not re.fullmatch(r"[a-z_]{1,100}",code):
                code=type(error).__name__
            logging.getLogger(__name__).warning("Qualification request %s unavailable: %s",seq,code)
            if not writer.is_closing():
                try:
                    writer.write(f"{transport}|UNAVAILABLE|{seq}|candidate_unavailable\n".encode())
                    await writer.drain()
                except ConnectionError:
                    pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    def handle_history(self,fields):
        require(len(fields) in (5,6,7) and fields[0] in ("HHR1","HHR2","HHR3"),"native_history_frame")
        protocol=fields[0]
        session,branch=_id(fields[2]),_id(fields[3])
        if fields[1]=="RESULT":
            require(len(fields)==5 and re.fullmatch(r"[a-f0-9]{512}",fields[4]),"native_history_frame")
            result=self.history_store.record_response(bytes.fromhex(fields[4]),branch=branch,session=session)
            return protocol+"|ACK|"+str(result["result"])+"\n"
        require((fields[1]=="OBS" and len(fields)==6 or protocol in ("HHR2","HHR3") and fields[1]=="CONTROL" and len(fields)==7)
                and re.fullmatch(r"[a-f0-9]{2176}",fields[4])
                and re.fullmatch(r"[a-f0-9]{512}",fields[5]),"native_history_frame")
        ring=self.history_store.observe(bytes.fromhex(fields[4]),branch=branch,session=session)
        storage=decode_storage(bytes.fromhex(fields[5]))
        require(protocol==("HHR3" if storage.version==5 else "HHR2" if storage.version==4 else "HHR1"),"native_history_version")
        if hasattr(self.backend, "record_history"):
            self.backend.record_history(storage, ring, branch, session_id=session)
        def payloads(branch,store,serial,package):
            retained = [row[0] for row in self.db.execute(
                "SELECT payload FROM qualification_payloads WHERE branch=? AND store_id=? AND serial=? AND package=? "
                "UNION SELECT payload FROM qualification_versions WHERE branch=? AND store_id=? AND serial=? AND package=?",
                (branch,store,serial,package,branch,store,serial,package))]
            if retained:
                return retained
            if hasattr(self,"segment_service"):
                for selected in storage.slots:
                    if selected.status and (selected.serial,selected.package_sha256)==(serial,package):
                        scope=self.segment_service.scope(branch,store,serial,selected.instance_id)
                        try:return tuple(self.segment_service.payload(scope,package,l)[0] for l in ("en","pt-BR"))
                        except ValueError:pass
            # A restored project can outlive its original qualification cache.
            # Recover only the exact occupied native pin from its authenticated
            # archive suffix; never generate or overwrite a missing package.
            if branch == fields[3] and store == storage.store_id:
                from companion.inactive_projects import archived_current_payloads
                for index, selected in enumerate(storage.slots):
                    if selected.status in (1, 2) and (selected.serial, selected.package_sha256) == (serial, package):
                        return archived_current_payloads(self.history_store, storage=storage,
                            branch=branch, slot=index)
            return ()
        if fields[1]=="CONTROL":
            from companion.inactive_projects import prepare_control
            require(re.fullmatch(r"[a-f0-9]{512}",fields[6]),"native_history_control_frame")
            raw=bytes.fromhex(fields[6])
            command=prepare_control(self.history_store,raw,bytes.fromhex(fields[5]),ring=ring,
                branch=branch,session=session,payload_lookup=payloads)
            return (protocol+"|UNAVAILABLE|"+str(struct.unpack_from('<I',raw,16)[0])+"\n" if command is None
                    else protocol+"|CONTROL|"+command.hex()+"\n")
        command=self.history_store.archive_completed(bytes.fromhex(fields[5]),ring=ring,branch=branch,session=session,payload_lookup=payloads)
        return protocol+"|ACK|"+str(ring.last_sequence)+"\n" if command is None else protocol+"|RETIRE|"+command.hex()+"\n"

    async def serve(self, *, port):
        require(type(port) is int and 1024 <= port <= 65535, "invalid_port")
        server = await asyncio.start_server(self.handle, "127.0.0.1", port, limit=MAX_LINE)
        async with server:
            await server.serve_forever()


def catalog_backend(path, *, build_sha256, capability_mask=0x01FE):
    """Read an explicitly selected qualification catalog, never generate effects."""
    path = Path(path)
    require(path.stat().st_size <= 1024 * 1024, "catalog_budget")
    data = json.loads(path.read_bytes())
    require(set(data) == {"schema_version", "mode", "build_sha256", "candidates"}
            and type(data["schema_version"]) is int and data["schema_version"] == 1
            and data["mode"] == "instrumented_qualification" and data["build_sha256"] == build_sha256
            and isinstance(data["candidates"], list) and 1 <= len(data["candidates"]) <= 32, "qualification_catalog_required")
    candidates = []
    for row in data["candidates"]:
        require(set(row) == {"language", "program_sha256", "revision", "nodes_hex", "choices_hex", "text_hex", "eligibility"}, "catalog_candidate_shape")
        rules = dict(row["eligibility"])
        require(set(rules) <= {"founder_status", "flags_all", "flags_none", "condition", "station_states", "items",
                              "map_id", "sample_available", "needs_hp", "needs_pp", "needs_training"}, "catalog_rules")
        if "station_states" in rules:
            rules["station_states"] = tuple(rules["station_states"])
        if "items" in rules:
            rules["items"] = tuple(tuple(item) for item in rules["items"])
        if rules.get("map_id") is not None:
            rules["map_id"] = tuple(rules["map_id"])
        records = CompiledRecords(bytes.fromhex(row["nodes_hex"]), bytes.fromhex(row["choices_hex"]),
                                  bytes.fromhex(row["text_hex"]), _hash(row["program_sha256"]), row["language"])
        candidate = QualificationCandidate(records, build_sha256, row["revision"], Eligibility(**rules))
        validate_payload(wrap_records(records, serial=1, instance_id=b"q" * 16, program_revision=row["revision"]), capabilities=capability_mask)
        candidates.append(candidate)
    def select(snapshot, *, slot, language):
        for candidate in candidates:
            if candidate.records.language == language and candidate.eligibility.available(snapshot):
                return candidate
        raise ProgramError("no_feasible_candidate")
    select.localizations = lambda snapshot, candidate: tuple(c for c in candidates
        if c.records.program_sha256 == candidate.records.program_sha256)
    return select


def fixture_qualification_backend(*, build_sha256):
    """Provisional native-semantic fixtures, admitted only as synthetic evidence.

    These data programs call existing handlers and preserve their guards. They
    remain qualification inputs until exact-ROM/controller/save acceptance; this
    factory never labels capabilities native_verified or chooses a live model.
    """
    from game_agents.quest_program import (
        AdmissionContext, CapabilityDefinition, CapabilityRegistry, CapabilityVariant,
        Choice, LocalizedText, Node, QuestProgram, compile_records,
    )
    _hash(build_sha256)
    def copy(en, pt):
        return LocalizedText(en=en, pt=pt)
    checkpoint = {"op": "checkpoint", "text": copy("Save your progress.", "Salve seu progresso.")}
    def finish(outcome):
        return {"op": "end", "outcome": outcome,
                "text": copy("Your project is complete.", "Seu projeto foi concluído.")}
    def action(capability, text, *, argument=0):
        return {"op": "action", "capability": capability, "arguments": (argument,), "text": text}
    def definition(identifier, op, kind, variants):
        from game_agents.quest_program import CAPABILITIES
        return CapabilityDefinition(id=identifier, name=CAPABILITIES[identifier], op=op, kind=kind,
                                    proof="synthetic_fixture", variants=tuple(variants))
    def variant(*, argument=0, requires=(), provides=(), costs=None, outcome="none"):
        return CapabilityVariant(arguments=(argument,), requires=requires, provides=provides,
                                 costs={} if costs is None else costs, outcome=outcome)
    def plan(snapshot, *, slot=0, language=None):
        language=snapshot.language if language is None else language
        require(isinstance(snapshot, NativeSnapshot) and snapshot.build_sha256 == build_sha256
                and snapshot.language == language and snapshot.founder_status == 1, "no_feasible_candidate")
        founder = next((p for p in snapshot.party if p.slot == snapshot.founder_slot), None)
        require(founder is not None and not founder.is_egg and not founder.bad_egg and founder.hp > 0,
                "companion_unavailable")
        facts, resources = {"companion_ready"}, {}
        place = (snapshot.map_group, snapshot.map_number)
        if place == (75, 2) and snapshot.station_state in {0xB3, 0xB5} and founder.hp < founder.max_hp:
            family, capability = "hp-care", 7
            rule = Eligibility(map_id=place, station_states=(0xB3, 0xB5), needs_hp=True)
            facts.add("hp_station_needed")
            label, prompt = copy("Restore HP", "Recuperar HP"), copy("Care before the next trip.", "Cuide antes da viagem.")
        elif place == (75, 2) and snapshot.station_state in {0xB4, 0xB6} and any(pp < maximum for _, pp, maximum in founder.moves):
            family, capability = "pp-care", 8
            rule = Eligibility(map_id=place, station_states=(0xB4, 0xB6), needs_pp=True)
            facts.add("pp_station_needed")
            label, prompt = copy("Restore PP", "Recuperar PP"), copy("Prepare your next moves.", "Prepare seus próximos golpes.")
        else:
            family, capability = "lab", 0
        if capability:
            registry = CapabilityRegistry(build_sha256=build_sha256, release_id="qualification-care-v1",
                capabilities=(definition(capability, "action", "care", [variant(
                    requires=("companion_ready", "hp_station_needed" if capability == 7 else "pp_station_needed"), outcome="care")]),))
            raw = [{"op": "choice", "text": prompt, "choices": (Choice(id=0, label=label, next=1),)},
                   action(capability, label), checkpoint, finish("care")]
        else:
            flags = snapshot.expedition_flags
            require(place == (2, 5) and flags is not None and flags & 7 == 7 and not flags & 16,
                    "no_feasible_candidate")
            facts.add("at_lab")
            facts.add("field_observations")
            if flags & 64:
                facts.add("inconclusive")
            controlled = bool(flags & 8)
            if controlled:
                require(snapshot.condition in {1, 2} and snapshot.sample_available == 0, "invalid_controlled_evidence")
                facts.add("controlled_stable" if snapshot.condition == 1 else "controlled_sensitive")
            else:
                require(snapshot.sample_available == 1, "prepared_sample_unavailable")
            resources["prepared_sample"] = snapshot.sample_available
            compare_op = "observe" if flags & 64 else "action"
            registry = CapabilityRegistry(build_sha256=build_sha256, release_id="qualification-lab-v1",
                capabilities=(
                    definition(3, compare_op, "comparison", [variant(
                        requires=("at_lab", "companion_ready", "inconclusive" if flags & 64 else "field_observations"),
                        provides=("inconclusive",))]),
                    definition(4, "action", "preparation", [variant(argument=condition,
                        requires=("at_lab", "companion_ready", "inconclusive"),
                        provides=("controlled_stable" if condition == 1 else "controlled_sensitive",),
                        costs={"prepared_sample": 1}) for condition in (1, 2)]),
                    definition(5, "action", "installation", [variant(
                        requires=("at_lab", "companion_ready", "controlled_stable"), outcome="installation")]),
                    definition(6, "action", "installation", [variant(
                        requires=("at_lab", "companion_ready", "controlled_sensitive"), outcome="installation")]),
                ))
            comparison = {"op": compare_op, "capability": 3, "arguments": (0,),
                          "text": copy("Keep the comparison in mind.", "Lembre da comparação.")}
            stable = copy("Stable marker", "Marcador estável")
            sensitive = copy("Change sensor", "Sensor de mudança")
            if controlled:
                family = "install-stable" if snapshot.condition == 1 else "install-sensor"
                label = stable if snapshot.condition == 1 else sensitive
                raw = [comparison, {"op": "choice", "text": copy("Apply your verified result.", "Aplique o resultado do teste."),
                        "choices": (Choice(id=0, label=label, next=2),)},
                        action(4 + snapshot.condition, label), checkpoint, finish("installation")]
            else:
                family = "compare-applications" if flags & 64 else "first-comparison"
                raw = [comparison, {"op": "choice", "text": copy("Choose a useful application.", "Escolha uma aplicação útil."),
                    "choices": (Choice(id=0, label=stable, next=2), Choice(id=1, label=sensitive, next=6))},
                    action(4, copy("Test a stable response.", "Teste a resposta estável."), argument=1),
                    action(5, stable), checkpoint, finish("installation"),
                    action(4, copy("Test a changing response.", "Teste a resposta variável."), argument=2),
                    action(6, sensitive), checkpoint, finish("installation")]
            rule = Eligibility(map_id=place, flags_all=7 | (64 if flags & 64 else 0) | (8 if controlled else 0),
                flags_none=16 | (0 if controlled else 8) | (0 if flags & 64 else 64),
                condition=snapshot.condition if controlled else None,
                sample_available=0 if controlled else 1)
        nodes = tuple(Node(id=index, **node, **({"next": index + 1} if node["op"] not in {"choice", "end"} else {}))
                      for index, node in enumerate(raw))
        program = QuestProgram(program_id="qualification:" + family, origin="synthetic_fixture",
            build_sha256=build_sha256, capability_pack_sha256=registry.sha256, nodes=nodes)
        context = AdmissionContext(context_sha256=snapshot.snapshot_sha256, build_sha256=build_sha256,
                                   facts=tuple(sorted(facts)), resources=resources)
        return program,registry,context,rule
    def select(snapshot, *, slot, language):
        program,registry,context,rule=plan(snapshot,slot=slot,language=language)
        compiled = compile_records(program, registry, context, language=language, mode="synthetic_fixture")
        return QualificationCandidate(compiled, build_sha256, 1, rule)
    def localizations(snapshot, candidate):
        from dataclasses import replace
        return tuple(select(replace(snapshot, language=language), slot=0, language=language)
                     for language in ("en", "pt-BR"))
    select.localizations = localizations
    select.plan = plan
    return select


def main():
    parser = argparse.ArgumentParser(description="Local instrumented qualification; external inference requires explicit mode/model/budget.")
    parser.add_argument("--candidate-build", required=True, type=Path, help="Exact candidate build.json manifest")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--catalog", type=Path, help="Explicit instrumented_qualification catalog")
    source.add_argument("--fixture-qualification", action="store_true", help="Provisional native-semantic fixture factory; never release acceptance")
    source.add_argument("--sdk-fixture-qualification", action="store_true", help="Actual shared SDK with deterministic offline model and native-semantic admission")
    source.add_argument("--director-qualification", action="store_true", help="Offline SDK multi-offer menus and explicitly reviewed native successors")
    source.add_argument("--live-director-qualification", action="store_true", help="Explicit bounded external SDK; provisional capabilities, not release acceptance")
    parser.add_argument("--segmented-projects",action="store_true",help="Explicit QPG2 multi-segment qualification; exact version2 native transport required")
    parser.add_argument("--model", help="Explicit OpenRouter model ID, live qualification only")
    parser.add_argument("--max-external-attempts", type=int, help="Durable total request budget 1..1024; at most four model calls per request")
    parser.add_argument("--live-config", type=Path, help="Explicit immutable planner provider, rate and total USD envelope")
    parser.add_argument("--settings", type=Path, help="Explicit preferences with live connectivity permission")
    parser.add_argument("--store", required=True, type=Path, help="Isolated immutable candidate payload store")
    parser.add_argument("--npc-project-store", type=Path, help="Explicit shared NPC proposal/status broker")
    parser.add_argument("--npc-project-branch", help="Exact save branch bound to the shared proposal broker")
    parser.add_argument("--port", type=int, default=8770)
    args = parser.parse_args()
    require(args.live_director_qualification or args.model is None and args.max_external_attempts is None
            and args.live_config is None and args.settings is None,
            "project_live_options_require_explicit_mode")
    require(bool(args.npc_project_store) == bool(args.npc_project_branch)
            and (not args.npc_project_store or args.director_qualification or args.live_director_qualification),
            "project_broker_requires_director_and_branch")
    manifest = json.loads(args.candidate_build.read_bytes())
    if args.segmented_projects:
        from companion.project_launch import project_config
        project_config(manifest,port=args.port,branch="0"*32,session="0"*32,segmented=True)
    build = _hash(manifest["rom_sha256"])
    capability_mask = manifest.get("helix_dynamic_capabilities", 0x01FE)
    require(type(capability_mask) is int and capability_mask in {0x01FE, 0x03FE, 0x1BFE}, "candidate_capability_mask")
    args.store.parent.mkdir(parents=True, exist_ok=True)
    from companion.native_trainer_context import NativeContextAdapter
    from companion.dynamic_history import NativeHistoryStore
    context_adapter=NativeContextAdapter(args.store.with_suffix(".contexts.sqlite"))
    history_store=NativeHistoryStore(args.store.with_suffix(".history.sqlite"),build_sha256=build, capability_mask=capability_mask)
    require(not args.segmented_projects or not args.catalog,"segmented_catalog_not_supported")
    if args.live_director_qualification:
        from companion.quest_program_live import live_director_backend
        from companion.planner_live import configured_permission
        from companion.settings import SettingsStore
        from companion.credentials import resolve_runtime_key
        require(args.settings is not None and args.live_config is not None,
                "explicit_project_currency_and_consent_required")
        settings = SettingsStore(args.settings)
        settings.require_runtime(mode="openrouter")
        key = resolve_runtime_key(settings, "openrouter")
        live_config, permission = configured_permission(settings_path=args.settings,
            config_path=args.live_config, api_key=key, model=args.model)
        backend = live_director_backend(manifest_path=args.candidate_build,
            state_dir=args.store.with_suffix(".live-director"), world_id=context_adapter.scope.world_id,
            model=args.model, max_external_attempts=args.max_external_attempts, api_key=key, segmented=args.segmented_projects, live_config=live_config, permission_gate=permission)
    elif args.segmented_projects:
        from companion.quest_segment_backend import segmented_qualification_backend
        backend=segmented_qualification_backend(build_sha256=build,state_dir=args.store.with_suffix(".episodes"),
            world_id=context_adapter.scope.world_id,capability_mask=capability_mask)
    elif args.director_qualification:
        from companion.quest_program_director_backend import director_qualification_backend
        backend=director_qualification_backend(build_sha256=build,
            state_dir=args.store.with_suffix(".director"),world_id=context_adapter.scope.world_id, capability_mask=capability_mask)
    elif args.sdk_fixture_qualification:
        from companion.quest_program_sdk_backend import sdk_fixture_qualification_backend
        backend=sdk_fixture_qualification_backend(build_sha256=build,
            state_dir=args.store.with_suffix(".sdk"),world_id=context_adapter.scope.world_id)
    else:
        backend = fixture_qualification_backend(build_sha256=build) if args.fixture_qualification else catalog_backend(args.catalog, build_sha256=build, capability_mask=capability_mask)
    broker = None
    if args.npc_project_store:
        from companion.npc_project_jobs import ProjectRequestBroker
        broker = ProjectRequestBroker(args.npc_project_store, build_sha256=build, branch=args.npc_project_branch)
        backend.background_candidates = True
    service = QualificationService(args.store, build_sha256=build, backend=backend,
        context_adapter=context_adapter,history_store=history_store,capability_mask=capability_mask,project_broker=broker)
    try:
        asyncio.run(service.serve(port=args.port))
    except KeyboardInterrupt:
        pass
    finally:
        service.close()
        context_adapter.close()
        history_store.close()
        if hasattr(backend,"close"):
            backend.close()


if __name__ == "__main__":
    # Keep dataclass identity canonical: adapters import this module by name.
    # Running its local __main__ definitions would create a second NativeSnapshot.
    from companion.quest_program_service import main as canonical_main
    canonical_main()
