"""Deterministic host proposals from a verified installed catalog.

This opt-in adapter is separate from the synthetic WorldDirector draft planner.
It neither schedules work nor observes native consent, completion or rewards.
"""
from __future__ import annotations

from pydantic import TypeAdapter

from game_agents.expansion_pipeline import Id, InstalledCatalog, require
from genetics.primers import canonical, identifier

POLICY = "installed-unoffered-then-oldest-v1"
_OFFER_KEYS = {"schema_version", "world_id", "request_id", "history_id", "content_id",
               "definition_sha256", "catalog", "offered_at", "cooldown_until",
               "authority", "runtime_action"}
_PIN_KEYS = {"adventure_id", "consent_mode", "native_acceptance_observed", "native_effect_observed"}


def _checked_offer(store, row):
    value = store._checked(row)
    require(isinstance(value, dict) and set(value) == _OFFER_KEYS,
            "Installed offer schema mismatch")
    require(type(value["schema_version"]) is int and value["schema_version"] == 1
            and value["world_id"] == store.world_id
            and value["authority"] == "host_proposal_only" and value["runtime_action"] == "none",
            "Installed offer authority mismatch")
    for name in ("request_id", "history_id"):
        identifier(value[name], "offer scope")
    TypeAdapter(Id).validate_python(value["content_id"], strict=True)
    start, end = value["offered_at"], value["cooldown_until"]
    require(type(start) is int and type(end) is int and start >= 0 and 1 <= end-start <= 604800,
            "Installed offer time mismatch")
    for column, key in (("request_id", "request_id"), ("history", "history_id"),
                        ("content_id", "content_id"), ("offered_at", "offered_at"),
                        ("cooldown_until", "cooldown_until")):
        require(row[column] == value[key], "Installed offer index mismatch")
    historical = InstalledCatalog.model_validate_json(canonical(value["catalog"]))
    require(historical.definition(value["content_id"]) == value["definition_sha256"],
            "Installed offer definition mismatch")
    return value


def _ledger_snapshot(store):
    """Audit bounded rows, including indexes used by the frozen store's gates."""
    worlds = store.db.execute("SELECT world FROM installed_world LIMIT 2").fetchall()
    require(len(worlds) == 1 and worlds[0][0] == store.world_id, "Installed ledger world mismatch")
    rows = store.db.execute("SELECT * FROM installed_offers LIMIT 257").fetchall()
    require(len(rows) <= 256, "Installed opportunity ledger exceeds bound")
    offers = {row["request_id"]: _checked_offer(store, row) for row in rows}
    rows = store.db.execute("SELECT * FROM installed_adventures LIMIT 129").fetchall()
    require(len(rows) <= 128, "Installed adventure ledger exceeds bound")
    pins = []
    for row in rows:
        value = store._checked(row)
        require(isinstance(value, dict) and set(value) == _OFFER_KEYS | _PIN_KEYS,
                "Installed adventure schema mismatch")
        identifier(value["adventure_id"], "adventure")
        require(value["consent_mode"] == "explicit_host_reference"
                and value["native_acceptance_observed"] is False
                and value["native_effect_observed"] is False, "Installed adventure authority mismatch")
        for column, key in (("adventure_id", "adventure_id"), ("request_id", "request_id"),
                            ("history", "history_id"), ("content_id", "content_id")):
            require(row[column] == value[key], "Installed adventure index mismatch")
        require(value["request_id"] in offers
                and {key: value[key] for key in _OFFER_KEYS} == offers[value["request_id"]],
                "Installed adventure lost its original offer")
        pins.append(value)
    return offers, pins


def select_installed_opportunity(store, catalog, *, request_id, history_id, now,
                                 cooldown_seconds=86400):
    """Offer one installed definition, or return none without changing the ledger.

    Policy: exclude active host pins and unexpired cooldowns for this history;
    prefer never offered definitions, then oldest offer, then lexical content ID.
    The caller supplies logical host time. Clock rollback is refused. An existing
    request replays its exact offer; a changed catalog cannot rebind that request.
    A none result is not a durable claim and may become eligible on a later call.

    A read transaction verifies the entire bounded ledger. Store.offer then
    rechecks native bytes and commits its own write transaction. A concurrent
    offer can cause a refusal, which propagates; no error is treated as a reason
    to silently try another content ID. Use one connection per calling thread.
    """
    catalog = InstalledCatalog.model_validate(catalog)
    catalog.recheck()
    identifier(request_id, "request"); identifier(history_id, "history")
    require(type(now) is int and now >= 0 and type(cooldown_seconds) is int
            and 1 <= cooldown_seconds <= 604800, "Offer time/cooldown outside bounds")
    definitions = {pin.expansion_id: pin.manifest_sha256 for pin in catalog.definitions}
    require(len(definitions) == len(catalog.definitions), "Duplicate installed definition")
    require(not store.db.in_transaction, "Director requires an idle ledger connection")
    store.db.execute("BEGIN")
    try:
        offers, pins = _ledger_snapshot(store)
        store.db.commit()
    except BaseException:
        store.db.rollback()
        raise
    relevant = [offer for offer in offers.values() if offer["history_id"] == history_id]
    require(all(offer["offered_at"] <= now for offer in relevant), "Host logical clock moved backwards")
    for old in offers.values():
        require(old["content_id"] not in definitions
                or definitions[old["content_id"]] == old["definition_sha256"],
                "Installed definition changed under an immutable content ID")
    result = {"schema_version": 1, "policy": POLICY, "world_id": store.world_id,
              "history_id": history_id, "authority": "host_proposal_only", "runtime_action": "none"}
    if request_id in offers:
        offer = store.offer(catalog, request_id=request_id, history_id=history_id,
                            content_id=offers[request_id]["content_id"], now=now,
                            cooldown_seconds=cooldown_seconds)
        return {**result, "status": "replayed", "offer": offer}
    active = {pin["content_id"] for pin in pins if pin["history_id"] == history_id}
    candidates, excluded = [], []
    for content_id in sorted(definitions):
        previous = [offer for offer in relevant if offer["content_id"] == content_id]
        latest = max(previous, key=lambda offer: offer["offered_at"]) if previous else None
        reason = ("resume_existing_host_pin" if content_id in active else
                  "cooldown" if latest and now < latest["cooldown_until"] else None)
        if reason:
            excluded.append({"content_id": content_id, "reason": reason})
        else:
            candidates.append((-1 if latest is None else latest["offered_at"], content_id))
    if not candidates:
        return {**result, "status": "none", "offer": None, "excluded": excluded}
    content_id = min(candidates)[1]
    offer = store.offer(catalog, request_id=request_id, history_id=history_id,
                        content_id=content_id, now=now, cooldown_seconds=cooldown_seconds)
    return {**result, "status": "offered", "offer": offer, "excluded": excluded}
