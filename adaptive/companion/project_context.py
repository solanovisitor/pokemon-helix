"""Read-only public instructions for exact current native project pins.

No broker/job data is read. Native slots select the package, checkpoint and
committed effects; generated copy is retained as instruction, never evidence.
"""
from collections import Counter
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import struct

from companion.archive_chain import project_instance_id
from game_agents.quest_program import CAPABILITIES
from game_agents.trainer_context import PublicProjectAction, PublicProjectStep, PublicProjectSummary, digest, require


def _read(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=.1)
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    return db


def summarize_payload(snapshot, slot_index, payload, *, capabilities):
    """Join validated QPG1/QPG2 to one decoded current slot, including revision."""
    from companion.protocol import CHARMAP
    from companion.quest_program_service import validate_payload
    meta = validate_payload(payload, capabilities=capabilities)
    slot = snapshot.storage.slots[slot_index]
    require(slot.status in (1, 2) and
        (meta["instance_id"], meta["serial"], meta["package_sha256"], meta["revision"],
         meta.get("segment_ordinal", 0), meta["language"]) ==
        (slot.instance_id, slot.serial, slot.package_sha256, slot.revision, slot.segment_ordinal, snapshot.language),
        "public_project_pin_mismatch")
    nodes = [struct.unpack_from("<BBBBHHHHHBB", payload, 80 + i * 16) for i in range(meta["node_count"])]
    require(slot.checkpoint < len(nodes) and slot.committed_effects >> len(nodes) == 0,
            "public_project_checkpoint_mismatch")
    reverse = {value: char for char, value in CHARMAP.items()}

    def copy(offset, length):
        return "".join("\n" if byte == 254 else reverse[byte] for byte in payload[848 + offset:848 + offset + length - 1])

    def choices(node):
        return [struct.unpack_from("<BBHHH", payload, 592 + i * 8)
                for i in range(node[8], node[8] + node[9])]

    for node in nodes:
        op, cap, _, _, _, _, arg, condition, _, _, _ = node
        if op in (2, 3):
            # Exact existing native cost/argument contracts; reserved travel and
            # future semantics stay unavailable rather than receiving free costs.
            require(cap in {*range(1, 10), 11, 12} and condition == 0 and (arg in (1, 2) if cap == 4 else arg == 0),
                    "public_project_capability_unknown")
    committed = [i for i in range(len(nodes)) if slot.committed_effects & (1 << i)]
    require(all(nodes[i][0] == 3 and i <= slot.checkpoint for i in committed), "public_project_effect_mismatch")
    require(slot.status != 2 or nodes[slot.checkpoint][0] == 5, "public_project_completion_mismatch")
    reached = set()

    def visit(index):
        if index == 255 or index in reached:
            return
        reached.add(index)
        node = nodes[index]
        for target in ([c[0] for c in choices(node)] if node[0] == 1 else (node[2], node[3])):
            visit(target)

    visit(slot.checkpoint)

    @lru_cache(maxsize=33)
    def cost(index):
        if index == 255:
            return 0
        node = nodes[index]
        if node[0] == 1:
            return max(cost(c[0]) for c in choices(node))
        charge = int(node[0] == 3 and node[1] == 4 and index not in committed)
        # Match the conservative bound displayed by native HqsFutureInfo,
        # including a possible preparation before either reachable suffix.
        return charge + max(cost(node[2]), cost(node[3]))

    def actions(indices):
        counts = Counter((nodes[i][1], nodes[i][6]) for i in indices if nodes[i][0] == 3)
        return tuple(PublicProjectAction(capability=CAPABILITIES[cap], argument=arg, occurrences=amount)
                     for (cap, arg), amount in sorted(counts.items()))

    node = nodes[slot.checkpoint]
    menu = choices(node) if node[0] == 1 else []
    return PublicProjectSummary(instance_id=project_instance_id(slot), package_sha256=slot.package_sha256,
        revision=slot.revision, segment_ordinal=slot.segment_ordinal, slot=slot_index,
        state="completed" if slot.status == 2 else "active", accepted_prompt=copy(nodes[0][4], nodes[0][5]),
        reachable_methods=actions(sorted(reached - set(committed))),
        next_step=PublicProjectStep(node=slot.checkpoint,
            kind=("choice", "observe", "action", "checkpoint", "end", "next_segment")[node[0]-1],
            proposal_copy=copy(node[4], node[5]), capability=CAPABILITIES[node[1]] if node[0] in (2, 3) else None,
            argument=node[6] if node[0] in (2, 3) else None,
            prepared_sample_cost=int(node[1] == 4 and slot.checkpoint not in committed) if node[0] == 3 else None,
            companion_first_move_pp_cost=2 if node[0] == 3 and node[1] == 11 and slot.checkpoint not in committed else None,
            field_culture_cost=1 if node[0] == 3 and node[1] == 12 and slot.checkpoint not in committed else None,
            choices_preview=tuple(copy(c[2], c[3]) for c in menu[:4]), omitted_choices=max(0, len(menu)-4)),
        maximum_remaining_sample_cost=cost(slot.checkpoint), committed_actions=actions(committed),
        native_effect_mask=slot.committed_effects, native_receipt_revision=slot.receipt_revision, native_outcome=slot.outcome,
        native_action_pending=slot.pending_effect != 255)


class PublicProjectReader:
    """Connections are opened/closed on the calling NPC or context-owner thread."""
    def __init__(self, programs, *, build_sha256, history=None):
        self.programs, self.history = Path(programs), None if history is None else Path(history)
        self.build = build_sha256

    def _payload(self, snapshot, slot):
        key = (snapshot.branch_id, snapshot.storage.store_id, slot.serial, snapshot.language,
               slot.instance_id, slot.package_sha256)
        try:
            with closing(_read(self.programs)) as db:
                require(db.execute("SELECT value FROM qualification_config WHERE key='build'").fetchone() == (self.build,),
                        "public_project_build_mismatch")
                mask = db.execute("SELECT value FROM qualification_config WHERE key='capabilities'").fetchone()
                require(mask is not None and mask[0] in ("510", "1022", "7166"), "public_project_capabilities_unknown")
                found = []
                for table in ("qualification_versions", "qualification_payloads"):
                    found += db.execute(f"SELECT payload,checksum FROM {table} WHERE branch=? AND store_id=? AND serial=? "
                        "AND locale=? AND instance=? AND package=? LIMIT 2", key).fetchall()
                if found:
                    require(len(found) <= 2 and all(type(raw) is bytes and len(raw) == 2384
                        and sha256(raw).hexdigest() == expected and raw == found[0][0] for raw, expected in found),
                        "public_project_payload_corrupt")
                    return found[0][0], int(mask[0])
        except sqlite3.OperationalError:
            pass
        if self.history is not None:
            with closing(_read(self.history)) as db:
                config = db.execute("SELECT body FROM segment_config WHERE id=1").fetchone()
                require(config is not None and len(config[0]) <= 4096 and json.loads(config[0])["build"] == self.build,
                        "public_segment_build_mismatch")
                # Old segment stores predate HFR1. New stores bind the released
                # mask separately, without rewriting immutable legacy config.
                has_mask = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='segment_capability_config'").fetchone()
                mask = db.execute("SELECT mask FROM segment_capability_config WHERE id=1").fetchone() if has_mask else (1022,)
                require(mask is not None and type(mask[0]) is int and mask[0] in (510, 1022, 7166),
                        "public_segment_capabilities_unknown")
                scope = digest([self.build, snapshot.branch_id, snapshot.storage.store_id, slot.serial, slot.instance_id])
                row = db.execute("SELECT payload,checksum FROM segment_programs WHERE scope=? AND package=? AND locale=?",
                                 (scope, slot.package_sha256, snapshot.language)).fetchone()
                if row is not None:
                    require(type(row[0]) is bytes and len(row[0]) == 2384 and sha256(row[0]).hexdigest() == row[1],
                            "public_segment_payload_corrupt")
                    return row[0], mask[0]
        return None

    def __call__(self, snapshot):
        require(snapshot.build_sha256 == self.build, "public_project_observation_build")
        result = []
        for index, slot in enumerate(snapshot.storage.slots):
            if slot.status == 0:
                continue
            try:
                found = self._payload(snapshot, slot)
                if found is not None:
                    result.append(summarize_payload(snapshot, index, found[0], capabilities=found[1]))
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError, struct.error):
                # An unavailable package cannot suppress actual party/resources,
                # nor be replaced with the newest job or a different saved pin.
                continue
        return tuple(result)
