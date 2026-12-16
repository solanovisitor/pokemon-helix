"""Coherent, read-only trainer observations and save-bound local history.

An adapter supplies observations from its pinned native decoder. Validation is
not proof of a capture. This module never reads emulator memory or issues effects.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from game_agents.public_lore import validate_public_value

ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")]
Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
U16 = Annotated[int, Field(ge=0, le=65535)]
U32 = Annotated[int, Field(ge=0, le=0xffffffff)]
Revision = Annotated[int, Field(ge=0, le=0x7fffffffffffffff)]
Domain = Literal["location", "party", "inventory", "progress", "events", "preferences", "jev"]
MAX_TEXT_BYTES = 16384


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def require(condition, code):
    if not condition:
        raise ValueError(code)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True,
                              revalidate_instances="always", hide_input_in_errors=True)


class Provenance(Strict):
    build_sha256: Hash
    capability_manifest_sha256: Hash | None
    package_sha256: Hash | None
    world_id: ID
    player_id: ID
    save_history_id: ID
    branch_id: ID
    session_id: ID
    native_epoch: U32
    revision: Revision
    observed_at: Revision
    source: Literal["native_live", "ordinary_save", "synthetic_fixture"]
    save_head_sha256: Hash | None
    save_generation: U32
    persistence: Literal["saved", "unsaved"]

    @property
    def history_scope(self):
        return (self.world_id, self.player_id, self.save_history_id, self.branch_id)


class NpcTimeContext(Strict):
    """Host contact intervals; never elapsed game time or proof of offline events."""
    source: Literal["host_observed_native_contact"] = "host_observed_native_contact"
    npc_id: ID
    status: Literal["first_contact", "elapsed", "clock_rollback"]
    observed_at: Revision
    previous_npc_contact_at: Revision | None
    previous_world_contact_at: Revision | None
    seconds_since_npc_contact: Revision | None
    seconds_since_world_contact: Revision | None
    receipt_sha256: Hash
    native_epoch_changed: bool = False
    clock_authority: Literal["local_adjustable_wall_clock"] = "local_adjustable_wall_clock"
    unavailable: tuple[Literal["native_rtc", "played_time", "offline_activity", "dialogue_delivery"], ...] = (
        "native_rtc", "played_time", "offline_activity", "dialogue_delivery")

    @model_validator(mode="after")
    def consistent(self):
        require(self.unavailable == ("native_rtc", "played_time", "offline_activity", "dialogue_delivery"),
                "contact_time_authority")
        for previous, seconds in ((self.previous_npc_contact_at, self.seconds_since_npc_contact),
                                  (self.previous_world_contact_at, self.seconds_since_world_contact)):
            if self.status == "clock_rollback":
                require(seconds is None, "contact_clock_rollback")
            else:
                require(seconds == (None if previous is None else self.observed_at - previous),
                        "contact_interval_mismatch")
        require(self.status != "first_contact" or self.previous_npc_contact_at is None, "contact_first_seen")
        require(self.status != "elapsed" or self.previous_npc_contact_at is not None, "contact_previous_required")
        require(self.status != "clock_rollback" or any(t is not None and t > self.observed_at
            for t in (self.previous_npc_contact_at, self.previous_world_contact_at)), "contact_rollback_required")
        return self


class Location(Strict):
    map_id: ID
    group: Annotated[int, Field(ge=0, le=127)]
    number: Annotated[int, Field(ge=0, le=127)]
    x: Annotated[int, Field(ge=-32768, le=32767)]
    y: Annotated[int, Field(ge=-32768, le=32767)]
    mode: Literal["field", "battle", "menu"]


class Move(Strict):
    move_id: U16
    pp: Annotated[int, Field(ge=0, le=255)]
    max_pp: Annotated[int, Field(ge=0, le=255)]

    @model_validator(mode="after")
    def consistent(self):
        require(self.pp <= self.max_pp and (self.move_id != 0 or self.pp == self.max_pp == 0), "invalid_move_pp")
        return self


class PartyMember(Strict):
    slot: Annotated[int, Field(ge=0, le=5)]
    individual_id: ID
    species_id: Annotated[int, Field(ge=1, le=65535)]
    level: Annotated[int, Field(ge=1, le=100)]
    # Older retained captures did not project this getter. Missing is unknown,
    # never zero or a level-derived estimate.
    experience: U32 | None = None
    hp: U16
    max_hp: Annotated[int, Field(ge=1, le=65535)]
    status: U32
    ability_id: U16
    held_item_id: U16
    moves: tuple[Move, ...] = Field(min_length=4, max_length=4)
    is_egg: bool
    bad_egg: bool = False
    identity_source: Literal["accepted_individual", "native_identity"]
    evidence_sha256: Hash

    @model_validator(mode="after")
    def consistent(self):
        require(self.hp <= self.max_hp, "invalid_party_hp")
        return self


class SelectedCompanion(Strict):
    individual_id: ID | None
    location: Literal["party", "boxed", "absent", "unknown"]

    @model_validator(mode="after")
    def identified(self):
        require(self.location != "party" or self.individual_id is not None, "companion_identity_required")
        return self


class InventoryEntry(Strict):
    slot: U16
    item_id: Annotated[int, Field(ge=1, le=65535)]
    quantity: Annotated[int, Field(ge=1, le=999)]


class Pocket(Strict):
    pocket: Literal["items", "keyItems", "pokeBalls", "TMsHMs", "berries", "pc"]
    capacity: Annotated[int, Field(ge=1, le=1024)]
    entries: tuple[InventoryEntry, ...] = Field(max_length=1024)

    @model_validator(mode="after")
    def consistent(self):
        require(len(self.entries) <= self.capacity and len({e.slot for e in self.entries}) == len(self.entries)
                and all(e.slot < self.capacity for e in self.entries), "invalid_inventory_slots")
        return self


class Inventory(Strict):
    money: U32
    coins: U16 | None
    pockets: tuple[Pocket, ...] = Field(min_length=5, max_length=6)
    prepared_samples: tuple[ID, ...] = Field(default=(), max_length=64)
    tools: tuple[ID, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def consistent(self):
        names = [p.pocket for p in self.pockets]
        require(len(set(names)) == len(names) and
                {"items", "keyItems", "pokeBalls", "TMsHMs", "berries"} <= set(names), "incomplete_inventory")
        return self

    def quantity(self, item_id: int, *, include_pc: bool = False) -> int:
        """Typed local read; no model tool can mutate this frozen inventory."""
        require(type(item_id) is int and 1 <= item_id <= 65535 and type(include_pc) is bool, "invalid_inventory_query")
        return sum(e.quantity for p in self.pockets if include_pc or p.pocket != "pc"
                   for e in p.entries if e.item_id == item_id)


class Progress(Strict):
    active_quests: tuple[ID, ...] = Field(default=(), max_length=64)
    archived_segments: tuple[ID, ...] = Field(default=(), max_length=64)
    inactive_quests: tuple[ID, ...] = Field(default=(), max_length=256)
    completed_quests: tuple[ID, ...] = Field(default=(), max_length=256)
    commitments: tuple[ID, ...] = Field(default=(), max_length=64)
    equipment: tuple[ID, ...] = Field(default=(), max_length=64)
    discovered_facts: tuple[ID, ...] = Field(default=(), max_length=256)
    hypotheses: tuple[ID, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def distinct(self):
        active, inactive, complete = map(set, (self.active_quests, self.inactive_quests, self.completed_quests))
        require(not (active & complete or inactive & complete or active & inactive), "quest_state_conflict")
        for field in type(self).model_fields:
            values = getattr(self, field)
            require(len(set(values)) == len(values), "duplicate_progress")
        return self


class PublicProjectAction(Strict):
    capability: ID
    argument: U16
    occurrences: Annotated[int, Field(ge=1, le=32)]


class PublicProjectStep(Strict):
    node: Annotated[int, Field(ge=0, le=31)]
    kind: Literal["choice", "observe", "action", "checkpoint", "end", "next_segment"]
    proposal_copy: Annotated[str, Field(min_length=1, max_length=120)]
    capability: ID | None = None
    argument: U16 | None = None
    prepared_sample_cost: U16 | None = None
    companion_first_move_pp_cost: U16 | None = None
    field_culture_cost: U16 | None = None
    choices_preview: tuple[Annotated[str, Field(min_length=1, max_length=20)], ...] = Field(default=(), max_length=4)
    omitted_choices: Annotated[int, Field(ge=0, le=28)] = 0


class PublicProjectSummary(Strict):
    """Public package instructions joined to one current native checkpoint.

    Copy remains proposed instruction; only the observed native effect mask and
    completion state establish execution. This is not a job or save receipt.
    """
    instance_id: ID
    package_sha256: Hash
    revision: Annotated[int, Field(ge=1, le=0xffffffff)]
    segment_ordinal: U32
    slot: Annotated[int, Field(ge=0, le=1)]
    state: Literal["active", "completed"]
    accepted_prompt: Annotated[str, Field(min_length=1, max_length=120)]
    reachable_methods: tuple[PublicProjectAction, ...] = Field(max_length=12)
    next_step: PublicProjectStep
    maximum_remaining_sample_cost: Annotated[int, Field(ge=0, le=32)]
    committed_actions: tuple[PublicProjectAction, ...] = Field(max_length=12)
    native_effect_mask: U32
    native_receipt_revision: U32
    native_outcome: U32
    native_action_pending: bool = False
    source: Literal["current_native_pin"] = "current_native_pin"
    feasibility: Literal["native_recheck_required"] = "native_recheck_required"
    save_status: Literal["unknown"] = "unknown"
    effect_scope: Literal["current_segment_only"] = "current_segment_only"


class Delta(Strict):
    domain: Literal["resource", "party", "progress", "location"]
    subject_id: ID
    before: int | str | None
    after: int | str | None

    @model_validator(mode="after")
    def bounded(self):
        require(all(v is None or type(v) is int and -0x7fffffff <= v <= 0xffffffff
                    or type(v) is str and len(v) <= 96 for v in (self.before, self.after)), "delta_bounds")
        return self


class ObservedEvent(Strict):
    schema_version: Literal["helix-observed-event-v1"] = "helix-observed-event-v1"
    event_id: ID
    provenance: Provenance
    native_sequence: Revision
    kind: Literal["choice", "inspection", "travel", "item_change", "party_change", "preparation",
                  "installation", "battle", "cancellation", "save", "state_delta", "gap",
                  "action", "acceptance", "retirement", "presentation", "load", "suspension", "restoration", "segment_sealed", "segment_accepted"]
    phase: Literal["attempted", "cancelled", "completed", "observed"]
    subject_id: ID
    action_id: ID | None = None
    quest_instance_id: ID | None = None
    occurred_at_frame: U32 | None = None
    native_receipt_id: ID | None = None
    before_state_sha256: Hash | None
    after_state_sha256: Hash | None
    observation_sha256: Hash | None = None
    result_code: U32 | None = None
    choice_index: U32 | None = None
    node_index: U32 | None = None
    effect_index: U32 | None = None
    segment_ordinal: U32 | None = None
    native_save_acknowledged: bool = False
    native_save_generation: U32 | None = None
    deltas: tuple[Delta, ...] = Field(default=(), max_length=32)
    knowledge_scope: Literal["public_player", "npc_local"] = "public_player"
    npc_id: ID | None = None
    source: Literal["native_handler", "save_reconciliation", "synthetic_fixture"]

    @model_validator(mode="after")
    def authority(self):
        require(self.native_save_acknowledged == (self.native_save_generation is not None), "native_save_ack_binding")
        require(self.kind != "cancellation" or self.phase == "cancelled", "cancellation_not_completion")
        require(self.kind not in ("state_delta", "gap") or self.phase == "observed", "delta_not_action")
        require(self.source != "save_reconciliation" or self.kind in ("state_delta", "save", "gap"), "save_not_choice")
        require(self.source != "synthetic_fixture" or self.provenance.source == "synthetic_fixture", "fixture_source_mismatch")
        require((self.knowledge_scope == "npc_local") == (self.npc_id is not None), "npc_knowledge_scope")
        return self


class Preference(Strict):
    key: Literal["exploration", "combat", "care", "research", "novelty", "challenge"]
    weight: Annotated[int, Field(ge=-2, le=2)]
    source: Literal["explicit", "inferred"]
    evidence_event_ids: tuple[ID, ...] = Field(default=(), max_length=16)
    knowledge_scope: Literal["public_player", "npc_local"] = "public_player"
    npc_id: ID | None = None

    @model_validator(mode="after")
    def evidence(self):
        require(self.source != "inferred" or bool(self.evidence_event_ids), "inferred_preference_needs_evidence")
        require((self.knowledge_scope=="npc_local")==(self.npc_id is not None),"preference_knowledge_scope")
        return self


class DeclaredPlaystyle(Strict):
    value: Literal["curious", "caring", "unhurried"]
    source: Literal["native_soul"] = "native_soul"
    observation_sha256: Hash
    is_genetic_inference: Literal[False] = False


class JevContext(Strict):
    snapshot_sha256: Hash | None
    decoder: Literal["jev-v1", "jev-r5"]
    snapshot_wire_hex: str | None = Field(pattern=r"^[a-f0-9]{392}$", exclude=True)
    replay_ring_hex: str | None = Field(default=None, pattern=r"^[a-f0-9]{3432}$", exclude=True)
    build_sha256: Hash
    current_state_available: bool = True
    forecast_available: bool = False
    forecast_report_sha256: Hash | None = None

    @model_validator(mode="after")
    def checked(self):
        require((self.snapshot_wire_hex is None) == (self.snapshot_sha256 is None), "jev_hash_mismatch")
        require(self.snapshot_wire_hex is not None or self.replay_ring_hex is not None,"jev_evidence_required")
        if self.snapshot_wire_hex is not None:
            require(sha256(bytes.fromhex(self.snapshot_wire_hex)).hexdigest() == self.snapshot_sha256, "jev_hash_mismatch")
        require(self.forecast_available == (self.forecast_report_sha256 is not None), "forecast_evidence_required")
        require(not self.forecast_available or self.snapshot_wire_hex is not None and self.current_state_available,
                "forecast_current_state_required")
        self.public()
        return self

    def public(self):
        from companion import jev_snapshot, jev_r5_snapshot
        from companion.jev_replay import decode_ring
        adapter = jev_r5_snapshot if self.decoder == "jev-r5" else jev_snapshot
        snapshot = None if self.snapshot_wire_hex is None else adapter.decode_snapshot(bytes.fromhex(self.snapshot_wire_hex))
        ready=self.current_state_available and snapshot is not None and snapshot["status"]==1
        replay = []
        if self.replay_ring_hex is not None:
            if self.decoder=="jev-r5":
                from companion.jev_replay_context import public_committed_events
                replay=[event.model_dump(mode="json") for event in public_committed_events(bytes.fromhex(self.replay_ring_hex),self.build_sha256)]
            else:
                ring = decode_ring(bytes.fromhex(self.replay_ring_hex), self.build_sha256)
                replay = [r["event"].model_dump(mode="json") for r in ring["events"]]
        return {"snapshot_sha256": self.snapshot_sha256,
                "state": adapter.public_projection(snapshot) if ready else None,
                "state_availability":"ready" if ready else "unavailable",
                "legal_mask": snapshot["legal_mask"] if ready else 0,
                "committed_replay": replay, "forecast_available": self.forecast_available,
                "forecast_report_sha256": self.forecast_report_sha256}


class TrainerGameContext(Strict):
    schema_version: Literal["helix-trainer-context-v1"] = "helix-trainer-context-v1"
    provenance: Provenance
    language: Literal["en", "pt-BR"]
    location: Location | None = None
    party: tuple[PartyMember, ...] | None = Field(default=None, max_length=6)
    selected_companion: SelectedCompanion
    inventory: Inventory | None = None
    progress: Progress | None = None
    public_projects: tuple[PublicProjectSummary, ...] = Field(default=(), max_length=2)
    recent_events: tuple[ObservedEvent, ...] = Field(default=(), max_length=16)
    preferences: tuple[Preference, ...] = Field(default=(), max_length=12)
    declared_playstyle: DeclaredPlaystyle | None = None
    npc_time: NpcTimeContext | None = Field(default=None, exclude_if=lambda value: value is None)
    jev: JevContext | None = None
    unavailable_domains: tuple[Domain, ...] = Field(default=(), max_length=7)
    unavailable_fields: tuple[ID, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def coherent(self):
        require(len(set(self.unavailable_domains)) == len(self.unavailable_domains), "duplicate_unavailable_domain")
        for name in ("location", "party", "inventory", "progress", "jev"):
            require((getattr(self, name) is None) == (name in self.unavailable_domains), "domain_availability_mismatch")
        require("events" not in self.unavailable_domains or not self.recent_events, "events_unavailable")
        require("preferences" not in self.unavailable_domains or not self.preferences, "preferences_unavailable")
        require(len({p.instance_id for p in self.public_projects}) == len(self.public_projects)
                and len({p.slot for p in self.public_projects}) == len(self.public_projects), "duplicate_public_project")
        for project in self.public_projects:
            require(self.progress is not None and project.instance_id in
                    (self.progress.active_quests if project.state == "active" else self.progress.completed_quests),
                    "public_project_not_current")
        if self.party is not None:
            require(len({p.slot for p in self.party}) == len(self.party)
                    and len({p.individual_id for p in self.party}) == len(self.party), "duplicate_party_identity")
            selected = [p for p in self.party if p.individual_id == self.selected_companion.individual_id]
            require(bool(selected) == (self.selected_companion.location == "party"), "companion_location_mismatch")
        require(self.selected_companion.location != "party" or self.party is not None, "party_unavailable")
        require(self.jev is None or self.jev.build_sha256 == self.provenance.build_sha256, "jev_build_mismatch")
        require(len({e.event_id for e in self.recent_events}) == len(self.recent_events), "duplicate_event")
        for event in self.recent_events:
            require(event.provenance.history_scope == self.provenance.history_scope
                    and event.provenance.build_sha256 == self.provenance.build_sha256
                    and event.provenance.observed_at <= self.provenance.observed_at, "event_scope_mismatch")
            if event.provenance.persistence == "unsaved":
                require(event.provenance.session_id == self.provenance.session_id
                        and event.provenance.native_epoch == self.provenance.native_epoch
                        and event.provenance.save_head_sha256 == self.provenance.save_head_sha256
                        and event.provenance.revision <= self.provenance.revision, "unsaved_event_mismatch")
        require(len({(p.key, p.source) for p in self.preferences}) == len(self.preferences), "duplicate_preference")
        return self

    def local_record(self):
        """Round-trippable trusted local capture; never send this to a model."""
        value=self.model_dump(mode="json")
        if self.jev is not None:
            value["jev"]={name:getattr(self.jev,name) for name in type(self.jev).model_fields}
        return value

    def visible_preferences(self,npc_id=None):
        evidence={event.event_id for event in self.recent_events
            if event.knowledge_scope=="public_player" or event.npc_id==npc_id}
        return tuple(p for p in self.preferences if (p.knowledge_scope=="public_player" or p.npc_id==npc_id)
            and (p.source=="explicit" or set(p.evidence_event_ids)<=evidence))

    def project(self, *, required_items: tuple[int, ...] = (), prior_dialogue: tuple[str, ...] = (), npc_id: str | None = None,
                max_text_bytes: int = MAX_TEXT_BYTES) -> dict:
        """Budgeted NPC view; requested absent dependencies are preserved as zero."""
        TrainerGameContext.model_validate(self)
        require(type(max_text_bytes) is int and 4096 <= max_text_bytes <= MAX_TEXT_BYTES, "context_text_budget")
        require(type(required_items) is tuple and len(required_items) <= 64
                and len(set(required_items)) == len(required_items), "inventory_query_bounds")
        require(type(prior_dialogue) is tuple and len(prior_dialogue) <= 6
                and all(type(t) is str and len(t) <= 123 for t in prior_dialogue), "dialogue_bounds")
        value = self.model_dump(mode="json", exclude={"inventory", "jev"})
        # Personal encounter history belongs only to the NPC who observed it.
        if self.npc_time is not None and self.npc_time.npc_id != npc_id:
            value["npc_time"] = None
        value["preferences"]=[p.model_dump(mode="json") for p in self.visible_preferences(npc_id)]
        value["recent_events"] = []
        for event in self.recent_events:
            if event.knowledge_scope != "public_player" and event.npc_id != npc_id:
                continue
            item=event.model_dump(mode="json",exclude_none=True)
            # Build and history scope were checked above and are shared with the
            # enclosing observation; keep only the event's distinct boundary.
            item["provenance"]={key:item["provenance"][key] for key in
                ("session_id","native_epoch","revision","observed_at","save_generation","persistence")}
            if event.provenance.save_head_sha256 is not None:
                item["provenance"]["save_head_sha256"]=event.provenance.save_head_sha256
            value["recent_events"].append(item)
        value["inventory"] = None if self.inventory is None else {
            "money": self.inventory.money, "coins": self.inventory.coins,
            "dependencies": [{"item_id": i, "quantity": self.inventory.quantity(i)} for i in required_items],
            "tools": list(self.inventory.tools), "prepared_samples": list(self.inventory.prepared_samples),
            "capacity": [{"pocket": p.pocket, "free_slots": p.capacity-len(p.entries)} for p in self.inventory.pockets]}
        value["jev"] = None if self.jev is None else self.jev.public()
        value["prior_dialogue"] = list(prior_dialogue)
        value["gameplay_authority"] = "none"
        value["projection_omissions"]={"older_dialogue_turns":0,"older_replay_events":0,"older_native_events":0}
        # Old dialogue never displaces observations or an inventory dependency.
        # Only after prose is gone may older observed tails shrink explicitly.
        while len(canonical(value).encode())>max_text_bytes:
            replay=[] if value["jev"] is None else value["jev"]["committed_replay"]
            if value["prior_dialogue"]:
                value["prior_dialogue"].pop(0);value["projection_omissions"]["older_dialogue_turns"]+=1
            elif len(replay)>1:
                replay.pop(0);value["projection_omissions"]["older_replay_events"]+=1
            elif value["recent_events"]:
                value["recent_events"].pop(0);value["projection_omissions"]["older_native_events"]+=1
            else:
                break
        validate_public_value(value)
        require(len(canonical(value).encode()) <= max_text_bytes, "context_text_budget")
        return value

    def human_message(self, *, required_items: tuple[int, ...] = (), prior_dialogue: tuple[str, ...] = (),
                      npc_id: str | None = None):
        """Actual model-bound data message; the caller owns prompt and dispatch."""
        from langchain_core.messages import HumanMessage
        payload = self.project(required_items=required_items, prior_dialogue=prior_dialogue, npc_id=npc_id)
        return HumanMessage(content=[{"type": "text", "text": canonical(payload)}],
                            id="trainer-context:" + digest(payload))


class ObservationPart(Strict):
    """Adapter-produced domain at one exact snapshot boundary."""
    provenance: Provenance
    domain: Domain
    value: Location | Inventory | Progress | JevContext | tuple[PartyMember, ...] | tuple[ObservedEvent, ...] | tuple[Preference, ...]


def assemble_context(*, provenance: Provenance, language: str, selected_companion: SelectedCompanion,
                     parts: tuple[ObservationPart, ...], unavailable_domains: tuple[Domain, ...] = ()) -> TrainerGameContext:
    """Publish complete coherent domains only; incomplete/torn captures fail closed."""
    provenance = Provenance.model_validate(provenance)
    require(type(parts) is tuple and len(parts) <= 7, "context_parts_bounds")
    names = [p.domain for p in parts]
    require(len(set(names)) == len(names), "duplicate_context_part")
    expected = {"location", "party", "inventory", "progress", "events", "preferences", "jev"}
    require(set(names).isdisjoint(unavailable_domains) and set(names) | set(unavailable_domains) == expected,
            "incomplete_context_capture")
    values = {}
    for part in parts:
        part = ObservationPart.model_validate(part)
        require(part.provenance == provenance, "torn_context_capture")
        values["recent_events" if part.domain == "events" else part.domain] = part.value
    return TrainerGameContext(provenance=provenance, language=language, selected_companion=selected_companion,
                              unavailable_domains=unavailable_domains, **values)


class ItemRequirement(Strict):
    item_id: Annotated[int, Field(ge=1, le=65535)]
    quantity: Annotated[int, Field(ge=1, le=999)]


class Approach(Strict):
    """Capability planner input, never an authorization to execute its effects."""
    approach_id: ID
    style: Literal["exploration", "combat", "care", "research", "novelty", "challenge"]
    items: tuple[ItemRequirement, ...] = Field(default=(), max_length=16)
    money: U32 = 0
    companion_in_party: bool = False
    minimum_hp: U16 = 0
    minimum_pp: U16 = 0
    equipment: tuple[ID, ...] = Field(default=(), max_length=16)
    facts: tuple[ID, ...] = Field(default=(), max_length=16)
    commitments: tuple[ID, ...] = Field(default=(), max_length=16)
    completed_action: ID | None = None
    requires_replay: bool = False
    requires_forecast: bool = False

    @model_validator(mode="after")
    def distinct(self):
        require(len({i.item_id for i in self.items}) == len(self.items), "duplicate_item_requirement")
        return self


def feasible_approaches(context: TrainerGameContext, approaches: tuple[Approach, ...], *, npc_id=None) -> tuple[str, ...]:
    context = TrainerGameContext.model_validate(context)
    require(type(approaches) is tuple and len(approaches) <= 64, "approach_bounds")
    result = []
    for approach in approaches:
        a = Approach.model_validate(approach)
        if (a.items or a.money) and (context.inventory is None or context.inventory.money < a.money
                or any(context.inventory.quantity(i.item_id) < i.quantity for i in a.items)):
            continue
        if a.companion_in_party or a.minimum_hp or a.minimum_pp:
            companion = next((p for p in context.party or () if p.individual_id == context.selected_companion.individual_id), None)
            if (companion is None or companion.is_egg or companion.bad_egg or companion.hp == 0
                    or companion.hp < a.minimum_hp or sum(m.pp for m in companion.moves) < a.minimum_pp):
                continue
        if a.equipment or a.facts or a.commitments:
            p = context.progress
            if p is None or not (set(a.equipment) <= set(p.equipment)
                    and set(a.facts) <= set(p.discovered_facts) and set(a.commitments) <= set(p.commitments)):
                continue
        if a.completed_action and not any(e.action_id == a.completed_action and e.phase == "completed"
                and (e.knowledge_scope=="public_player" or e.npc_id==npc_id) for e in context.recent_events):
            continue
        if a.requires_replay and (context.jev is None or not context.jev.public()["committed_replay"]):
            continue
        if a.requires_forecast and (context.jev is None or not context.jev.forecast_available):
            continue
        preferences = [p for p in context.visible_preferences(npc_id) if p.key == a.style]
        explicit = next((p.weight for p in preferences if p.source == "explicit"), None)
        weight = explicit if explicit is not None else next((p.weight for p in preferences), 0)
        result.append((-weight, a.approach_id))
    # Preferences rank feasible options; a decline never permanently excludes one.
    return tuple(identifier for _, identifier in sorted(result))


class TrainerHistory:
    """Bounded current events plus immutable saved history on local disk.

    Archive growth is deliberate and measured separately from resident/projection
    bounds. Copies use distinct branch stores. No writer can turn prose into an
    observation by calling this private host API.
    """
    def __init__(self, path: str | Path, *, scope: tuple[str, str, str, str]):
        require(type(scope) is tuple and len(scope) == 4, "history_scope_required")
        self.scope = scope
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS context_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS context_events(id TEXT PRIMARY KEY,body TEXT NOT NULL,sha TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS context_recent(serial INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS context_checkpoints(head TEXT PRIMARY KEY,parent TEXT);
            CREATE TABLE IF NOT EXISTS context_saved(head TEXT,id TEXT,PRIMARY KEY(head,id));
            CREATE TABLE IF NOT EXISTS context_durable(id TEXT PRIMARY KEY,kind TEXT,subject TEXT,event_id TEXT);
        """)
        existing = self.db.execute("SELECT value FROM context_settings WHERE key='scope'").fetchone()
        if existing is not None and existing[0] != canonical(scope):
            self.db.close()
            raise ValueError("separate_branch_store_required")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO context_settings VALUES('scope',?)", (canonical(scope),))
        active = self.db.execute("SELECT value FROM context_settings WHERE key='head'").fetchone()
        if active is not None:
            # Rebuild only the temporary visible saved set. Preserve any recent
            # unsaved rows until the caller explicitly observes a load boundary.
            recent_ids = [r[0] for r in self.db.execute("SELECT id FROM context_recent ORDER BY serial")]
            self.restore(active[0])
            with self.db:
                self.db.execute("DELETE FROM context_recent")
                self.db.executemany("INSERT INTO context_recent(id) VALUES(?)", [(i,) for i in recent_ids])

    def close(self):
        self.db.close()

    def observe(self, event: ObservedEvent, *, durable_kind: Literal["milestone", "commitment", "accepted_quest"] | None = None):
        event = ObservedEvent.model_validate(event)
        require(event.provenance.history_scope == self.scope, "event_history_mismatch")
        require(durable_kind is None or durable_kind in ("milestone", "commitment", "accepted_quest"), "invalid_durable_kind")
        require(durable_kind is None or event.phase == "completed", "uncompleted_durable_event")
        raw = event.model_dump_json()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            prior = self.db.execute("SELECT body FROM context_events WHERE id=?", (event.event_id,)).fetchone()
            require(prior is None or prior[0] == raw, "event_identity_conflict")
            self.db.execute("INSERT OR IGNORE INTO context_events VALUES(?,?,?)", (event.event_id, raw, sha256(raw.encode()).hexdigest()))
            self.db.execute("INSERT OR IGNORE INTO context_recent(id) VALUES(?)", (event.event_id,))
            self.db.execute("DELETE FROM context_recent WHERE serial NOT IN (SELECT serial FROM context_recent ORDER BY serial DESC LIMIT 16)")
            if durable_kind:
                self.db.execute("INSERT OR IGNORE INTO context_durable VALUES(?,?,?,?)",
                                (event.event_id, durable_kind, event.subject_id, event.event_id))

    def checkpoint(self, head: str, *, parent: str | None, event_ids: tuple[str, ...]):
        require(type(head) is str and len(head) == 64 and all(c in '0123456789abcdef' for c in head), "invalid_save_head")
        require(type(event_ids) is tuple and len(event_ids) <= 4096 and len(set(event_ids)) == len(event_ids), "checkpoint_events_bounds")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            require(parent is None or self.db.execute("SELECT 1 FROM context_checkpoints WHERE head=?", (parent,)).fetchone(), "unknown_parent_save")
            prior = self.db.execute("SELECT parent FROM context_checkpoints WHERE head=?", (head,)).fetchone()
            if prior is not None:
                ids = {r[0] for r in self.db.execute("SELECT id FROM context_saved WHERE head=?", (head,))}
                require(prior[0] == parent and ids == set(event_ids), "checkpoint_conflict")
                return
            for identifier in event_ids:
                require(self.db.execute("SELECT 1 FROM context_events WHERE id=?", (identifier,)).fetchone(), "unknown_saved_event")
            self.db.execute("INSERT INTO context_checkpoints VALUES(?,?)", (head, parent))
            self.db.executemany("INSERT INTO context_saved VALUES(?,?)", [(head, i) for i in event_ids])

    def restore(self, head: str):
        """Select an ordinary saved ancestor; unsaved future rows remain archived."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            chain, current = [], head
            while current is not None:
                require(current not in chain, "save_history_cycle")
                row = self.db.execute("SELECT parent FROM context_checkpoints WHERE head=?", (current,)).fetchone()
                require(row is not None, "unknown_saved_head")
                chain.append(current)
                current = row[0]
            self.db.execute("DELETE FROM context_recent")
            self.db.execute("DROP TABLE IF EXISTS temp.context_visible")
            self.db.execute("CREATE TEMP TABLE context_visible(id TEXT PRIMARY KEY)")
            for checkpoint in reversed(chain):
                self.db.execute("INSERT OR IGNORE INTO context_visible SELECT id FROM context_saved WHERE head=?", (checkpoint,))
            self.db.execute("""INSERT INTO context_recent(id) SELECT e.id FROM context_events e
                JOIN context_visible v ON e.id=v.id ORDER BY e.rowid DESC LIMIT 16""")
            self.db.execute("INSERT OR REPLACE INTO context_settings VALUES('head',?)", (head,))

    def recent(self) -> tuple[ObservedEvent, ...]:
        rows = self.db.execute("""SELECT e.body,e.sha FROM context_events e JOIN context_recent r ON e.id=r.id
                               ORDER BY e.rowid""").fetchall()
        require(all(sha256(body.encode()).hexdigest() == checksum for body, checksum in rows), "history_integrity")
        visible = set()
        if self.db.execute("SELECT 1 FROM context_settings WHERE key='head'").fetchone():
            visible = {r[0] for r in self.db.execute("SELECT id FROM context_visible")}
        events = []
        for body, _ in rows:
            event = ObservedEvent.model_validate_json(body)
            if event.event_id in visible:
                raw = event.model_dump(mode="json")
                raw["provenance"]["persistence"] = "saved"
                event = ObservedEvent.model_validate_json(canonical(raw))
            events.append(event)
        return tuple(events)

    def durable(self) -> tuple[dict, ...]:
        require(self.db.execute("SELECT 1 FROM context_settings WHERE key='head'").fetchone(), "select_saved_head_first")
        rows = self.db.execute("""SELECT d.id,d.kind,d.subject,d.event_id FROM context_durable d
                                JOIN context_visible v ON d.event_id=v.id ORDER BY d.rowid""").fetchall()
        return tuple(dict(zip(("id", "kind", "subject_id", "event_id"), row)) for row in rows)
