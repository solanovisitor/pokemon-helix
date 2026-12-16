"""Durable host preparation for explicit native suspend/restore controls.

Preparation is not acceptance. Every restore includes all predecessor links from
its captured native head; C verifies the latest operation and waits for real input.
"""
from hashlib import sha256
import json
import struct
import zlib

from game_agents.trainer_context import canonical, digest, require
from companion.archive_operations import (RETIRE, SUSPEND, RESTORE, checkpoint_bytes, decode_checkpoint,
    operation_commitment, read_link, retain_operation, suspended_candidate, links, operation_kind, operation_for)


def install_schema(db):
    db.executescript('''
      CREATE TABLE IF NOT EXISTS native_inactive_controls(
        scope TEXT,sequence INTEGER,baseline TEXT,target INTEGER,slot INTEGER,operation INTEGER,
        PRIMARY KEY(scope,sequence));
      CREATE TABLE IF NOT EXISTS native_inactive_steps(
        scope TEXT,sequence INTEGER,request_sha TEXT,request BLOB,response BLOB,result TEXT,
        PRIMARY KEY(scope,sequence,request_sha));
    ''')


def request_crc(raw):
    value = bytearray(raw)
    struct.pack_into('<I', value, 12, 1)
    value[112:128] = bytes(16)
    return zlib.crc32(value)


def request_for(*, sequence, storage, slot, checkpoint, command, proof, target_serial=None):
    raw = bytearray(256)
    struct.pack_into('<12I', raw, 0, 0x31524848, 3 if storage.version==5 else 2, 256, 1, sequence, command,
        storage.mutation_revision, storage.saved_generation, slot,
        checkpoint.serial if target_serial is None else target_serial,
        checkpoint.receipt_revision, 1)
    raw[48:64] = bytes.fromhex(storage.store_id)
    raw[64:80] = bytes.fromhex(checkpoint.instance_id)
    raw[80:112] = bytes.fromhex(checkpoint.package_sha256)
    require(type(proof) is bytes and len(proof) == 128, 'inactive_proof_size')
    raw[128:] = proof
    struct.pack_into('<I', raw, 112, request_crc(raw))
    return bytes(raw)


def operation_proof(storage, checkpoint, operation):
    operation=operation_for(storage,operation) if operation in (1,2,3,4) else operation
    return (bytes.fromhex(storage.archive_head) + checkpoint_bytes(checkpoint)
            + struct.pack('<II', operation, storage.archive_count + 1) + bytes(8))


def control_scope(history, *, branch, session, store_id, epoch):
    # Native load clears control sequence authority but advances the event epoch.
    # The Lua socket may survive that load, so session alone is insufficient.
    return digest([history.scope_key(branch=branch, session=session, store_id=store_id), epoch])


def checked_payloads(payloads, *, checkpoint, capabilities):
    from companion.quest_program_service import validate_payload
    payloads = tuple(payloads)
    require(1 <= len(payloads) <= 2, 'inactive_package_missing')
    locales = set()
    for raw in payloads:
        meta = validate_payload(raw, capabilities=capabilities)
        require((meta['instance_id'], meta['package_sha256'], meta['serial'], meta['revision'],meta['segment_ordinal']) ==
                (checkpoint.instance_id, checkpoint.package_sha256, checkpoint.serial, checkpoint.revision,checkpoint.segment_ordinal),
                'inactive_package_mismatch')
        require(meta['language'] not in locales, 'inactive_duplicate_locale')
        locales.add(meta['language'])
    return payloads


def archive_operation(history, *, raw_storage, storage, slot, checkpoint, operation, branch, session, ring, payloads):
    """Persist exact packages and a proposed link in one SQLite transaction."""
    operation=operation_for(storage,operation) if operation in (1,2,3,4) else operation
    payloads = checked_payloads(payloads, checkpoint=checkpoint, capabilities=history.capability_mask)
    head = operation_commitment(storage, checkpoint, operation)
    identity = digest([history.build_sha256, branch, storage.store_id, head, operation])
    body = canonical({'build_sha256': history.build_sha256, 'branch': branch, 'session': session,
        'storage_wire_hex': raw_storage.hex(), 'slot': slot, 'checkpoint_wire_hex': checkpoint_bytes(checkpoint).hex(),
        'operation': operation, 'payloads_hex': [raw.hex() for raw in payloads],
        'native_ring_sha256': ring.observation_sha256, 'native_save_observation': True,
        'independent_flash_verified': False})
    history.db.execute('INSERT OR IGNORE INTO native_archives VALUES(?,?,?)', (identity, body, sha256(body.encode()).hexdigest()))
    old = history.db.execute('SELECT body,sha FROM native_archives WHERE identity=?', (identity,)).fetchone()
    require(old is not None and sha256(old[0].encode()).hexdigest() == old[1], 'native_archive_corrupt')
    # Reopening a cancelled review may change its session/ring, but the same
    # native transition must retain the same original payload and checkpoint.
    prior = json.loads(old[0])
    from companion.quest_program_service import decode_storage
    prior_storage = decode_storage(bytes.fromhex(prior['storage_wire_hex']))
    require((prior_storage.store_id, prior_storage.archive_head, prior_storage.archive_count) ==
            (storage.store_id, storage.archive_head, storage.archive_count)
            and prior['operation'] == operation and prior['branch'] == branch
            and prior['build_sha256'] == history.build_sha256
            and (prior['slot'] == slot or operation_kind(operation) == RESTORE)
            and prior['checkpoint_wire_hex'] == checkpoint_bytes(checkpoint).hex()
            and prior['payloads_hex'] == [raw.hex() for raw in payloads], 'inactive_archive_rebinding')
    retain_operation(history.db, storage=storage, slot=checkpoint, operation=operation, branch=branch, identity=identity)
    return identity


def prepare_control(history, raw, raw_storage, *, ring, branch, session, payload_lookup):
    from companion.quest_program_service import decode_storage
    require(type(raw) is bytes and len(raw) == 256, 'inactive_control_size')
    fields = struct.unpack_from('<12I', raw)
    magic, version, size, state, sequence, command, mutation, generation, slot, serial, receipt, ack = fields
    storage = decode_storage(raw_storage)
    require((magic,size,state)==(0x31524848,256,3) and version==(3 if storage.version==5 else 2) and sequence > 0
            and command in (SUSPEND, RESTORE) and slot in (0, 1) and ack in (0, 1)
            and storage.version in (4,5) and raw[48:64].hex() == storage.store_id
            and mutation == storage.mutation_revision == storage.saved_mutation_revision
            and generation == storage.saved_generation == ring.saved_generation and generation > 0
            and ring.store_id == storage.store_id and not any(raw[248:]), 'inactive_control_binding')
    require(all(e.mutation_revision <= mutation for e in ring.events), 'inactive_ring_future')
    require(struct.unpack_from('<4I', raw, 112) == (0, 8, 0, 0), 'inactive_control_publication')
    scope = control_scope(history, branch=branch, session=session, store_id=storage.store_id, epoch=ring.epoch)
    baseline = sha256(raw_storage).hexdigest()
    request_sha = sha256(raw).hexdigest()
    parent, ordinal = raw[128:144].hex(), struct.unpack_from('<I', raw, 244)[0]
    with history.db:
        history.db.execute('BEGIN IMMEDIATE')
        prior = history.db.execute('SELECT request,response FROM native_inactive_steps WHERE scope=? AND sequence=? AND request_sha=?',
                                  (scope, sequence, request_sha)).fetchone()
        if prior is not None:
            require(prior[0] == raw, 'inactive_step_rebinding')
            return prior[1]
        existing = history.db.execute('SELECT baseline,target,slot,operation FROM native_inactive_controls WHERE scope=? AND sequence=?',
                                      (scope, sequence)).fetchone()
        if command == SUSPEND:
            selected = storage.slots[slot]
            require(existing is None and ack == 0 and selected.status == 1 and serial == selected.serial
                    and receipt == selected.receipt_revision and parent == storage.archive_head
                    and ordinal == storage.archive_count + 1
                    and raw[144:240] == checkpoint_bytes(selected)
                    and raw[64:80].hex() == selected.instance_id and raw[80:112].hex() == selected.package_sha256
                    and struct.unpack_from('<I', raw, 240)[0] == operation_for(storage,SUSPEND), 'inactive_suspend_request')
            payloads = payload_lookup(branch, storage.store_id, serial, selected.package_sha256)
            archive_operation(history, raw_storage=raw_storage, storage=storage, slot=slot, checkpoint=selected,
                operation=SUSPEND, branch=branch, session=session, ring=ring, payloads=payloads)
            proof = operation_proof(storage, selected, SUSPEND)
            target = selected.serial
        else:
            require(storage.slots[slot].status == 0 and ordinal > 0, 'inactive_restore_capacity')
            if ack == 0:
                require(existing is None and parent == storage.archive_head and ordinal == storage.archive_count
                        and not any(raw[64:112]) and receipt == 0 and not any(raw[144:240]), 'inactive_restore_start')
                candidate = suspended_candidate(history.db, storage=storage, branch=branch,
                    build_sha256=history.build_sha256, after_serial=serial)
                if candidate is None:
                    return None
                selected = candidate.checkpoint
            else:
                require(existing is not None and existing == (baseline, serial, slot, RESTORE), 'inactive_restore_continuation')
                # A continuation must be the predecessor of the response just
                # issued for this same native cursor; a guessed link is refused.
                previous = history.db.execute('SELECT response FROM native_inactive_steps WHERE scope=? AND sequence=? ORDER BY rowid DESC LIMIT 1',
                                              (scope, sequence)).fetchone()
                require(previous is not None and previous[0] is not None, 'inactive_restore_previous_step')
                previous = previous[0]
                require(parent == previous[128:144].hex()
                        and ordinal + 1 == struct.unpack_from('<I', previous, 244)[0], 'inactive_restore_skipped_link')
                # Target identity was pinned by the first response; only its
                # authenticated newest occurrence can authorize restoration.
                selected = None
            link = read_link(history.db, storage=storage, branch=branch, build_sha256=history.build_sha256,
                             head=parent, ordinal=ordinal)
            target = selected.serial if selected is not None else serial
            if selected is None:
                # Header metadata is advisory during intermediate steps. The C
                # verifier reads the exact checkpoint when the serial matches.
                selected = link.checkpoint
            if link.checkpoint.serial == target:
                require(operation_kind(link.operation) == SUSPEND, 'inactive_restore_latest_operation')
                selected = link.checkpoint
                payloads = [bytes.fromhex(value) for value in link.body['payloads_hex']]
                archive_operation(history, raw_storage=raw_storage, storage=storage, slot=slot, checkpoint=selected,
                    operation=RESTORE, branch=branch, session=session, ring=ring, payloads=payloads)
            proof = link.proof_bytes()
            # Intermediate links belong to other projects, but the header serial
            # remains the native selected target throughout the proof.
        response = request_for(sequence=sequence, storage=storage, slot=slot, checkpoint=selected,
                               command=command, proof=proof, target_serial=target)
        history.db.execute('INSERT OR IGNORE INTO native_inactive_controls VALUES(?,?,?,?,?,?)',
            (scope, sequence, baseline, target, slot, command))
        history.db.execute('INSERT INTO native_inactive_steps VALUES(?,?,?,?,?,NULL)',
            (scope, sequence, request_sha, raw, response))
    return response


def record_response(history, raw, *, branch, session):
    from companion.dynamic_history import decode_retirement_response
    ring = history.current_ring(branch=branch, session=session, store_id=raw[48:64].hex())
    require(ring is not None, 'inactive_result_epoch_unobserved')
    scope = control_scope(history, branch=branch, session=session, store_id=ring.store_id, epoch=ring.epoch)
    sequence, = struct.unpack_from('<I', raw, 16)
    row = history.db.execute('SELECT request_sha,response,result FROM native_inactive_steps WHERE scope=? AND sequence=? ORDER BY rowid DESC LIMIT 1',
                            (scope, sequence)).fetchone()
    require(row is not None and row[1] is not None, 'inactive_result_unknown')
    result = canonical(decode_retirement_response(raw, row[1]))
    require(row[2] is None or row[2] == result, 'inactive_result_changed')
    with history.db:
        history.db.execute('UPDATE native_inactive_steps SET result=? WHERE scope=? AND sequence=? AND request_sha=?',
                           (result, scope, sequence, row[0]))
    return json.loads(result)


def archived_current_payloads(history, *, storage, branch, slot):
    """Recover exact locales for a currently restored pin, without publishing it.

    The native slot may have progressed to completion since restoration. Its
    instance, serial, package and revision must still match the authenticated
    restore link; a later successor requires its own retained package.
    """
    if storage.version not in (4,5):
        return ()
    require(type(slot) is int and slot in (0, 1), 'inactive_payload_slot')
    selected = storage.slots[slot]
    require(selected.status in (1, 2), 'inactive_payload_requires_occupied')
    for link in links(history.db, storage=storage, branch=branch, build_sha256=history.build_sha256):
        if link.checkpoint.serial != selected.serial:
            continue
        require(operation_kind(link.operation) == RESTORE and (link.checkpoint.instance_id, link.checkpoint.package_sha256,
                link.checkpoint.revision,link.checkpoint.segment_ordinal) == (selected.instance_id, selected.package_sha256, selected.revision,selected.segment_ordinal),
                'inactive_payload_current_binding')
        return checked_payloads((bytes.fromhex(v) for v in link.body['payloads_hex']),
                                checkpoint=selected, capabilities=history.capability_mask)
    return ()


def archived_active_payload(history, *, storage, branch, slot, language):
    from companion.quest_program_service import validate_payload
    if storage.version not in (4,5):
        return None
    require(storage.slots[slot].status == 1, 'inactive_payload_requires_active')
    payloads = archived_current_payloads(history, storage=storage, branch=branch, slot=slot)
    return next((p for p in payloads if validate_payload(p, capabilities=history.capability_mask)['language'] == language), None)
