"""HCS4 authenticated inactive-project lifecycle; native state is authority.

The immutable operation journal may contain proposals never accepted by the player.
Only walking from the actual native head can make one current. A restore searches
newest first and can use only the target serial's latest SUSPEND operation.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import struct

from game_agents.trainer_context import canonical, require
from companion.archive_chain import EMPTY_HEAD, ArchiveProjection, archive_commitment, project_instance_id

RETIRE, SUSPEND, RESTORE, SEGMENT_SEAL = 1, 2, 3, 4
V5_RETIRE, V5_SUSPEND, V5_RESTORE, V5_SEGMENT_SEAL = 0x501, 0x502, 0x503, 0x504

def operation_kind(operation):
    return operation - 0x500 if operation in (0x501,0x502,0x503,0x504) else operation

def operation_for(storage, operation):
    require(operation in (1,2,3,4) and (storage.version==5 or storage.version==4 and operation!=4), "archive_operation_version")
    return operation+0x500 if storage.version==5 else operation



def checkpoint_bytes(slot):
    require(slot.status in (1, 2) and 0 < slot.serial < 0xffffffff and slot.revision > 0
            and 0 <= slot.checkpoint < 32 and slot.receipt_revision > 0
            and slot.pending_effect==255 and slot.pending_binding==slot.pending_token==0
            and (slot.outcome == 0 if slot.status == 1 else slot.outcome > 0),
            'archive_operation_checkpoint')
    return struct.pack('<16s32sIIHBBIIIIIII8x', bytes.fromhex(slot.instance_id),
        bytes.fromhex(slot.package_sha256), slot.serial, slot.revision, slot.checkpoint,
        slot.status, 255, slot.committed_effects, 0, 0, 0, slot.receipt_revision, slot.outcome, slot.segment_ordinal)


def decode_checkpoint(raw, *, source_version=4):
    from companion.quest_program_service import decode_storage
    import zlib
    require(type(raw) is bytes and len(raw) == 96 and source_version in (2,3,4,5), 'archive_operation_checkpoint_size')
    require(not any(raw[84:] if source_version<5 else raw[88:]), 'archive_checkpoint_reserved')
    serial, = struct.unpack_from('<I', raw, 48)
    receipt, = struct.unpack_from('<I', raw, 76)
    require(0 < serial < 0xffffffff and receipt > 0, 'archive_operation_checkpoint_identity')
    wrapper = bytearray(256)
    struct.pack_into('<IHHIII', wrapper, 0, 0x32534348, source_version, 256, 1, receipt, serial + 1)
    wrapper[20:36] = b'\x01' * 16
    struct.pack_into('<I', wrapper, 40, receipt)
    wrapper[64:160] = raw
    struct.pack_into('<I', wrapper, 36, zlib.crc32(wrapper))
    slot = decode_storage(bytes(wrapper)).slots[0]
    require(checkpoint_bytes(slot) == raw, 'archive_operation_pending_or_noncanonical')
    return slot


def operation_commitment(storage, slot, operation):
    require((storage.version == 4 and operation in (RETIRE, SUSPEND, RESTORE)
             or storage.version == 5 and operation in (V5_RETIRE,V5_SUSPEND,V5_RESTORE,V5_SEGMENT_SEAL))
            and 0 <= storage.archive_count < 0xffffffff
            and (storage.archive_count == 0) == (storage.archive_head == EMPTY_HEAD),
            'archive_operation_storage')
    require(slot.status == (2 if operation_kind(operation) == RETIRE else 1), 'archive_operation_status')
    wire = ((b'HCO5' if storage.version==5 else b'HCO4') + bytes.fromhex(storage.store_id) + bytes.fromhex(storage.archive_head)
            + struct.pack('<II', storage.archive_count + 1, operation) + checkpoint_bytes(slot))
    require(len(wire) == 140, 'archive_operation_wire_size')
    return sha256(wire).digest()[:16].hex()


def install_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_archive_operations(
        branch TEXT,store_id TEXT,head TEXT,ordinal INTEGER,parent TEXT,
        operation INTEGER,identity TEXT,checkpoint TEXT,body_sha TEXT,
        PRIMARY KEY(branch,store_id,head))''')


def retain_operation(db, *, storage, slot, operation, branch, identity):
    values = (branch, storage.store_id, operation_commitment(storage, slot, operation),
              storage.archive_count + 1, storage.archive_head, operation, identity, checkpoint_bytes(slot).hex())
    checksum = sha256(canonical(values).encode()).hexdigest()
    db.execute('INSERT OR IGNORE INTO native_archive_operations VALUES(?,?,?,?,?,?,?,?,?)', (*values, checksum))
    actual = db.execute('SELECT branch,store_id,head,ordinal,parent,operation,identity,checkpoint,body_sha '
        'FROM native_archive_operations WHERE branch=? AND store_id=? AND head=?', values[:3]).fetchone()
    require(actual == (*values, checksum), 'native_archive_operation_changed')
    return values[2]


@dataclass(frozen=True)
class ArchiveLink:
    head: str
    parent: str
    ordinal: int
    operation: int  # zero is the retained HCA3 completed-only prefix
    checkpoint: object
    raw_checkpoint: bytes
    source: object
    body: dict
    identity: str

    def proof_bytes(self):
        return bytes.fromhex(self.parent) + self.raw_checkpoint + struct.pack('<II', self.operation, self.ordinal) + bytes(8)


def read_link(db, *, storage, branch, build_sha256, head, ordinal):
    """Validate one exact successor or legacy link; no head/counter guessing."""
    from companion.quest_program_service import decode_storage
    require(0 < ordinal <= storage.archive_count and type(head) is str and len(head) == 32,
            'native_archive_operation_cursor')
    row = db.execute('SELECT branch,store_id,head,ordinal,parent,operation,identity,checkpoint,body_sha '
        'FROM native_archive_operations WHERE branch=? AND store_id=? AND head=?',
        (branch, storage.store_id, head)).fetchone()
    if row is None:
        old = db.execute('SELECT branch,store_id,head,ordinal,parent,identity,body_sha '
            'FROM native_archive_links WHERE branch=? AND store_id=? AND head=?',
            (branch, storage.store_id, head)).fetchone()
        require(old is not None and old[3] == ordinal
                and old[6] == sha256(canonical(old[:6]).encode()).hexdigest(), 'native_archive_link_missing_or_corrupt')
        parent, operation, identity, raw_checkpoint = old[4], 0, old[5], None
    else:
        require(row[3] == ordinal and row[5] in (RETIRE,SUSPEND,RESTORE,V5_RETIRE,V5_SUSPEND,V5_RESTORE,V5_SEGMENT_SEAL)
                and row[8] == sha256(canonical(row[:8]).encode()).hexdigest(), 'native_archive_operation_corrupt')
        parent, operation, identity = row[4:7]
        raw_checkpoint = bytes.fromhex(row[7])
    archived = db.execute('SELECT body,sha FROM native_archives WHERE identity=?', (identity,)).fetchone()
    require(archived is not None and len(archived[0]) <= 32768
            and sha256(archived[0].encode()).hexdigest() == archived[1], 'native_archive_corrupt')
    body = json.loads(archived[0])
    source = decode_storage(bytes.fromhex(body['storage_wire_hex']))
    require(body['build_sha256'] == build_sha256 and body['branch'] == branch
            and source.store_id == storage.store_id and source.archive_head == parent
            and source.archive_count + 1 == ordinal and type(body['slot']) is int and body['slot'] in (0, 1),
            'native_archive_ancestry_mismatch')
    if operation == 0:
        slot = source.slots[body['slot']]
        require(source.version == 3 and archive_commitment(source, slot) == head, 'native_archive_checkpoint_mismatch')
        raw_checkpoint = checkpoint_bytes(slot)
    else:
        slot = decode_checkpoint(raw_checkpoint,source_version=source.version)
        require(source.version in (4,5) and operation_commitment(source, slot, operation) == head,
                'native_archive_checkpoint_mismatch')
        if operation_kind(operation) in (RETIRE,SUSPEND,SEGMENT_SEAL):
            require(checkpoint_bytes(source.slots[body['slot']]) == raw_checkpoint,
                    'native_archive_source_checkpoint_mismatch')
        else:
            require(body.get('checkpoint_wire_hex') == raw_checkpoint.hex()
                    and source.slots[body['slot']].status == 0
                    and all(s.status == 0 or s.serial != slot.serial and s.instance_id != slot.instance_id for s in source.slots),
                    'native_archive_restore_source_mismatch')
    require(slot.serial < storage.next_serial, 'native_archive_future_serial')
    return ArchiveLink(head, parent, ordinal, operation, slot, raw_checkpoint, source, body, identity)


def links(db, *, storage, branch, build_sha256):
    head, ordinal = storage.archive_head, storage.archive_count
    while ordinal:
        link = read_link(db, storage=storage, branch=branch, build_sha256=build_sha256, head=head, ordinal=ordinal)
        yield link
        head, ordinal = link.parent, ordinal - 1
    require(head == EMPTY_HEAD, 'native_archive_chain_root')


def verified_prefix(db, *, storage, branch, build_sha256):
    """Keep provable recent operations when an older package is unavailable.

    A native restore needs every link from its head through the selected latest
    suspension. An unavailable predecessor cannot invalidate that proved suffix,
    and cannot supply any facts about older projects either.
    """
    iterator = links(db, storage=storage, branch=branch, build_sha256=build_sha256)
    scanned = 0
    while True:
        try:
            link = next(iterator)
        except StopIteration:
            return
        except (ValueError, TypeError, KeyError, IndexError, struct.error):
            if not scanned:
                raise
            return
        scanned += 1
        yield link


def project_operations(db, *, storage, branch, build_sha256, limit):
    seen, completed, inactive, sealed = set(), [], [], []
    occupied = {s.serial for s in storage.slots if s.status}
    scanned = 0
    for link in verified_prefix(db, storage=storage, branch=branch, build_sha256=build_sha256):
        serial = link.checkpoint.serial
        if operation_kind(link.operation)==SEGMENT_SEAL:
            sealed.append(project_instance_id(link.checkpoint)+":segment:"+str(link.checkpoint.segment_ordinal))
        if serial not in seen:
            seen.add(serial)
            if operation_kind(link.operation) in (0,RETIRE,SUSPEND):
                require(serial not in occupied, 'native_archive_inactive_slot_conflict')
                (inactive if operation_kind(link.operation) == SUSPEND else completed).append(project_instance_id(link.checkpoint))
            else:
                require(serial in occupied, 'native_archive_restored_slot_missing')
        scanned += 1
        if scanned == limit:
            break
    unavailable = []
    if scanned < storage.archive_count:
        unavailable.append('progress.older_archived_projects_omitted')
    elif len(seen | occupied) < storage.next_serial - 1:
        unavailable.append('progress.archived_projects_before_migration')
    return ArchiveProjection(tuple(reversed(completed)), tuple(unavailable), tuple(reversed(inactive)),tuple(reversed(sealed)))


def suspended_candidate(db, *, storage, branch, build_sha256, after_serial=0):
    """Use the latest operation for every serial in this exact branch head.

    The history is streamed with O(allocated projects) identity retention on disk
    by SQLite; no whole payload list or event transcript enters a model packet.
    """
    require(type(after_serial) is int and 0 <= after_serial < storage.next_serial, 'restore_cursor')
    # Iteration is local read-only preparation; the native verifier independently
    # walks each predecessor and can be cancelled before any state transition.
    selected = None
    db.execute('CREATE TEMP TABLE IF NOT EXISTS inactive_selection_seen(serial INTEGER PRIMARY KEY)')
    db.execute('DELETE FROM inactive_selection_seen')
    occupied = {s.serial for s in storage.slots if s.status}
    occupied_ids = {s.instance_id for s in storage.slots if s.status}
    for link in verified_prefix(db, storage=storage, branch=branch, build_sha256=build_sha256):
        serial = link.checkpoint.serial
        if db.execute('INSERT OR IGNORE INTO inactive_selection_seen VALUES(?)', (serial,)).rowcount == 0:
            continue
        if (operation_kind(link.operation) == SUSPEND and serial not in occupied
                and link.checkpoint.instance_id not in occupied_ids and (not after_serial or serial < after_serial)):
            if selected is None or serial > selected.checkpoint.serial:
                selected = link
    return selected
