"""HNS1 proposals: immutable old pin, native consent, no host activation."""
import asyncio
from dataclasses import asdict
from hashlib import sha256
import struct

from companion.quest_program_service import QualificationCandidate, validate_payload, wrap_records
from game_agents.quest_program import _compile, canonical, digest, require


def decode_control(raw, snapshot):
    require(type(raw) is bytes and len(raw) == 128, "successor_control_size")
    values = struct.unpack_from("<12I", raw)
    magic, version, size, state, sequence, slot, goal, checkpoint, mutation, receipt, saved, revision = values
    require((magic,size,state)==(0x31534e48,128,1) and version in (1,2)
            and sequence == snapshot.sequence and slot in {0, 1} and goal in ({0,1,2,3,4} if version==2 else {0,1,2,3})
            and not any(raw[112:124]) and (version==2 or not any(raw[124:])), "successor_control_invalid")
    active = snapshot.storage.slots[slot]
    require((version==2 and snapshot.storage.version==5 and struct.unpack_from("<I",raw,124)[0]==active.segment_ordinal)
            or (version==1 and active.segment_ordinal==0), "successor_segment_binding")
    require(active.status == 1 and checkpoint == active.checkpoint and mutation == snapshot.storage.mutation_revision
            and receipt == active.receipt_revision and saved == snapshot.storage.saved_generation and revision == active.revision
            and raw[48:64].hex() == snapshot.storage.store_id and raw[64:96].hex() == active.package_sha256
            and raw[96:112].hex() == active.instance_id, "successor_control_stale")
    return {"sequence": sequence, "slot": slot, "goal": goal, "checkpoint": checkpoint,
            "package_sha256": active.package_sha256, "serial": active.serial,
            "instance_id": active.instance_id, "revision": revision, "committed_effect_mask": active.committed_effects,"segment_ordinal":active.segment_ordinal,"format_version":version}


async def prepare_successor(service, snapshot, control_raw, old_payload, *, language, session_id=None, ring=None, supplement=None,
                            _prepared_context=None):
    control = decode_control(control_raw, snapshot)
    if control["format_version"]==2 and validate_payload(old_payload,capabilities=service.capability_mask)["format_version"]==2 and hasattr(service,"segment_service"):
        if control['goal']==4:
            if callable(getattr(service.backend,'admission_context',None)):
                service.latest_context=service.context_adapter.observe(snapshot,session_id=session_id,ring=ring,supplement=supplement)
            return service.segment_service.prepare(snapshot,control_raw,old_payload,language=language,session_id=session_id,ring=ring)
        require(service.context_adapter is not None,'segment_context_adapter_required')
        context=service.context_adapter.observe(snapshot,session_id=session_id,ring=ring,supplement=supplement)
        service.latest_context=context
        return await service.segment_service.prepare_async(snapshot,control_raw,old_payload,language=language,
            session_id=session_id,ring=ring,trainer_context=context)
    require(control["goal"]!=4,"segment_service_unavailable")
    require(callable(getattr(service.backend, "successor", None)) and service.context_adapter is not None,
            "successor_backend_unavailable")
    retained = service.resolve(snapshot, slot=control["slot"], language=language, session_id=session_id, ring=ring, supplement=supplement)
    require(retained == old_payload, "successor_old_payload_mismatch")
    context = _prepared_context
    if context is None:
        context = service.context_adapter.observe(snapshot, session_id=session_id, ring=ring, supplement=supplement)
        service.latest_context = context
    require(context.provenance.build_sha256 == snapshot.build_sha256 and context.provenance.revision == snapshot.sequence,
            "successor_context_binding")
    parent, _ = service.backend.archive.lookup(control["package_sha256"])
    require(wrap_records(_compile(parent, language), serial=control["serial"], instance_id=control["instance_id"],
                         program_revision=control["revision"]) == old_payload, "successor_parent_archive_mismatch")
    options = {}
    if service.project_broker is not None:
        native_job = digest(["HNS1", service.build_sha256, snapshot.branch_id, snapshot.storage.store_id,
            control["serial"], control["package_sha256"], control["checkpoint"], control["committed_effect_mask"], control["goal"]])
        options["project_request"] = service.project_broker.claim(context, native_job=native_job)
    try:
        candidate = await asyncio.to_thread(service.backend.successor, snapshot, slot=control["slot"], language=language,
            trainer_context=context, package_sha256=control["package_sha256"],
            checkpoint=control["checkpoint"], committed_effect_mask=control["committed_effect_mask"], goal=control["goal"], **options)
    except BaseException as error:
        if options.get("project_request") is not None:
            service.project_broker.finish(options["project_request"], state="unavailable"
                if str(error) in {"project_constraints_unavailable", "no_feasible_candidate", "sample_constraint_unavailable"} else "unknown")
        raise
    require(isinstance(candidate, QualificationCandidate) and candidate.build_sha256 == service.build_sha256
            and candidate.records.language == language and candidate.revision == control["revision"] + 1,
            "successor_candidate_binding")
    variants = tuple(service.backend.localizations(snapshot, candidate))
    require({c.records.language for c in variants} == {"en", "pt-BR"}, "successor_locales_required")
    rows, selected_payload = [], None
    for variant in variants:
        require(variant.records.program_sha256 == candidate.records.program_sha256 and variant.revision == candidate.revision
                and variant.build_sha256 == candidate.build_sha256, "successor_locale_binding")
        raw = wrap_records(variant.records, serial=control["serial"], instance_id=control["instance_id"],
                           program_revision=variant.revision)
        validate_payload(raw, capabilities=service.capability_mask)
        rows.append((snapshot.branch_id, snapshot.storage.store_id, control["serial"], variant.records.language,
            control["instance_id"], variant.records.program_sha256, raw, sha256(raw).hexdigest(), canonical(asdict(variant.eligibility))))
        if variant.records.language == language:
            selected_payload = raw
    service.db.execute("BEGIN IMMEDIATE")
    try:
        for row in rows:
            old = service.db.execute("SELECT payload FROM qualification_versions WHERE branch=? AND store_id=? AND serial=? AND locale=? AND package=?",
                                     (row[0], row[1], row[2], row[3], row[5])).fetchone()
            require(old is None or old[0] == row[6], "immutable_successor_conflict")
            service.db.execute("INSERT OR IGNORE INTO qualification_versions VALUES(?,?,?,?,?,?,?,?,?)", row)
        service.db.commit()
    except BaseException:
        service.db.rollback()
        raise
    service.backend.published(control["instance_id"], candidate.records.program_sha256)
    if options.get("project_request") is not None:
        service.project_broker.publish(options["project_request"], instance_id=control["instance_id"],
                                       serial=control["serial"], package=candidate.records.program_sha256)
    return selected_payload
