"""Public completed-project history selected by an observed native archive head.

Generation counters do not prove ancestry. A retirement links the exact completed
checkpoint to the previous native head; ordinary saves persist that head. This
module never retires a slot, infers a save, or treats a queued archive as current.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import struct

from game_agents.trainer_context import canonical, require

EMPTY_HEAD = "00" * 16
PROJECT_CONTEXT_LIMIT = 32


def project_instance_id(slot):
    return f"instance:{slot.instance_id}:serial:{slot.serial}"


def completed_checkpoint(slot):
    require(slot.status == 2 and slot.serial > 0 and slot.revision > 0
            and 0 <= slot.checkpoint < 32 and slot.receipt_revision > 0,
            "archive_checkpoint_not_complete")
    return struct.pack("<16s32sIIHBBIIIIII12x", bytes.fromhex(slot.instance_id),
        bytes.fromhex(slot.package_sha256), slot.serial, slot.revision,
        slot.checkpoint, 2, 255, slot.committed_effects, 0, 0, 0,
        slot.receipt_revision, slot.outcome)


def archive_commitment(storage, slot):
    require(storage.version == 3 and 0 <= storage.archive_count < 0xffffffff,
            "archive_chain_storage_version")
    require((storage.archive_count == 0) == (storage.archive_head == EMPTY_HEAD),
            "archive_chain_head_count")
    wire = (b"HCA3" + bytes.fromhex(storage.store_id)
            + bytes.fromhex(storage.archive_head)
            + struct.pack("<I", storage.archive_count + 1)
            + completed_checkpoint(slot))
    require(len(wire) == 136, "archive_chain_wire_size")
    return sha256(wire).digest()[:16].hex()


@dataclass(frozen=True)
class ArchiveProjection:
    completed_instances: tuple[str, ...] = ()
    unavailable: tuple[str, ...] = ("progress.archived_projects",)
    inactive_instances: tuple[str, ...] = ()
    sealed_segments: tuple[str, ...] = ()


def install_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_archive_links(
        branch TEXT, store_id TEXT, head TEXT, ordinal INTEGER,
        parent TEXT, identity TEXT, body_sha TEXT,
        PRIMARY KEY(branch,store_id,head))""")
    from companion.archive_operations import install_schema as operations_schema
    operations_schema(db)


def retain_link(db, *, storage, slot, branch, identity):
    """Called inside the archive transaction, before the retirement ACK exists."""
    if storage.version in (4,5):
        from companion.archive_operations import retain_operation, RETIRE, operation_for
        return retain_operation(db, storage=storage, slot=slot, operation=operation_for(storage,RETIRE), branch=branch, identity=identity)
    if storage.version != 3:
        return
    head = archive_commitment(storage, slot)
    values = (branch, storage.store_id, head, storage.archive_count + 1,
              storage.archive_head, identity)
    checksum = sha256(canonical(values).encode()).hexdigest()
    db.execute("INSERT OR IGNORE INTO native_archive_links VALUES(?,?,?,?,?,?,?)",
               (*values, checksum))
    actual = db.execute("SELECT branch,store_id,head,ordinal,parent,identity,body_sha "
        "FROM native_archive_links WHERE branch=? AND store_id=? AND head=?",
        values[:3]).fetchone()
    require(actual == (*values, checksum), "native_archive_link_changed")


def project_archives(db, *, storage, branch, build_sha256, limit=PROJECT_CONTEXT_LIMIT):
    """Read a bounded suffix proven by the exact current native head.

    Old or alternate saves select their own heads. Missing/corrupt links fail
    closed; neither a larger serial nor a newer generation can fill a gap.
    Earlier version-2 retirements remain explicitly unavailable after migration.
    """
    from companion.quest_program_service import decode_storage
    require(type(limit) is int and 1 <= limit <= 256, "archive_projection_limit")
    if storage.version in (4,5):
        from companion.archive_operations import project_operations
        return project_operations(db, storage=storage, branch=branch, build_sha256=build_sha256, limit=limit)
    if storage.version != 3:
        return ArchiveProjection()
    head, ordinal = storage.archive_head, storage.archive_count
    completed, unavailable = [], []
    while ordinal and len(completed) < limit:
        row = db.execute("SELECT branch,store_id,head,ordinal,parent,identity,body_sha "
            "FROM native_archive_links WHERE branch=? AND store_id=? AND head=?",
            (branch, storage.store_id, head)).fetchone()
        if row is None:
            return ArchiveProjection(unavailable=("progress.archived_projects",))
        require(row[3] == ordinal and row[6] == sha256(canonical(row[:6]).encode()).hexdigest(),
                "native_archive_link_corrupt")
        archived = db.execute("SELECT body,sha FROM native_archives WHERE identity=?",
                              (row[5],)).fetchone()
        require(archived is not None and len(archived[0]) <= 32768
                and sha256(archived[0].encode()).hexdigest() == archived[1],
                "native_archive_corrupt")
        body = json.loads(archived[0])
        source = decode_storage(bytes.fromhex(body["storage_wire_hex"]))
        require(body["build_sha256"] == build_sha256 and body["branch"] == branch and source.store_id == storage.store_id
                and source.archive_count + 1 == ordinal and source.archive_head == row[4]
                and type(body["slot"]) is int and body["slot"] in (0, 1),
                "native_archive_ancestry_mismatch")
        slot = source.slots[body["slot"]]
        require(archive_commitment(source, slot) == head
                and slot.serial < storage.next_serial
                and all(s.status == 0 or s.serial != slot.serial for s in storage.slots),
                "native_archive_checkpoint_mismatch")
        completed.append(project_instance_id(slot))
        head, ordinal = row[4], ordinal - 1
    if ordinal:
        unavailable.append("progress.older_archived_projects_omitted")
    else:
        require(head == EMPTY_HEAD, "native_archive_chain_root")
    # The HCS2 migration cannot recreate already retired checkpoint identities.
    allocated = storage.next_serial - 1
    occupied = sum(s.status != 0 for s in storage.slots)
    require(storage.archive_count + occupied <= allocated, "native_archive_count_inconsistent")
    if storage.archive_count + occupied < allocated:
        unavailable.append("progress.archived_projects_before_migration")
    require(len(completed) == len(set(completed)), "native_archive_duplicate_instance")
    return ArchiveProjection(tuple(reversed(completed)), tuple(unavailable))
