"""Read-only bridge from the decoded TGX1 capture into actual model context.

TGX1 is a live observation. An in-RAM saved-generation integer is not proof that
flash committed. Only an independently checked ordinary-save binding can mark a
matching native storage receipt saved; missing domains remain explicit.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time
from companion.archive_chain import ArchiveProjection, project_instance_id

from game_agents.trainer_context import (
    Inventory, InventoryEntry, Location, Move, ObservedEvent, PartyMember, Pocket,
    Preference, Progress, Provenance, SelectedCompanion, TrainerGameContext,
    canonical, digest, require,
)


@dataclass(frozen=True)
class NativeContextScope:
    world_id: str = "local-world"
    session_id: str = "native-session"
    native_epoch: int = 0


@dataclass(frozen=True)
class SavedStorageBinding:
    """Supplied by the trusted ordinary-save sector decoder, never the model."""
    build_sha256: str
    branch_id: str
    store_id: str
    save_generation: int
    save_sha256: str
    storage_sha256: str
    saved_mutation_revision: int

    def matches(self, snapshot):
        storage = snapshot.storage
        return (self.build_sha256 == snapshot.build_sha256 and self.branch_id == snapshot.branch_id
                and self.store_id == storage.store_id and self.save_generation == storage.saved_generation
                and self.save_generation == snapshot.save_counter
                and self.saved_mutation_revision == storage.saved_mutation_revision
                and storage.saved_mutation_revision == storage.mutation_revision
                and self.storage_sha256 == digest(asdict(storage)))


def member_identity(member):
    # Native universal identity is preferred. Legacy identity remains the exact
    # OT/personality pair, never a species-wide surrogate or a new individual.
    return ("individual:" + member.individual_id) if member.individual_id else (
        f"native:{member.trainer_id:08x}:{member.personality:08x}")


def trainer_context_from_snapshot(snapshot, *, scope=NativeContextScope(),
                                 capability_sha256=None, package_sha256=None,
                                 observed_at=None, events=(), preferences=(), saved_binding=None,
                                 archived_projects=ArchiveProjection(), public_projects=()):
    from companion.quest_program_service import NativeSnapshot
    require(isinstance(snapshot, NativeSnapshot), "decoded_native_snapshot_required")
    require(isinstance(scope, NativeContextScope), "native_context_scope_required")
    require(type(events) is tuple and len(events) <= 16, "native_event_bounds")
    require(type(preferences) is tuple and len(preferences) <= 12, "native_preference_bounds")
    require(isinstance(archived_projects,ArchiveProjection),"native_archive_projection_required")
    if saved_binding is not None:
        require(isinstance(saved_binding, SavedStorageBinding) and saved_binding.matches(snapshot), "ordinary_save_binding_mismatch")
    provenance = Provenance(build_sha256=snapshot.build_sha256,
        capability_manifest_sha256=capability_sha256, package_sha256=package_sha256,
        world_id=scope.world_id,player_id=f"trainer-{snapshot.trainer_id:08x}",
        save_history_id="native-"+snapshot.storage.store_id,branch_id=snapshot.branch_id,
        session_id=scope.session_id,native_epoch=scope.native_epoch,revision=snapshot.sequence,
        observed_at=int(time.time()) if observed_at is None else observed_at,source="native_live",
        save_head_sha256=None if saved_binding is None else saved_binding.save_sha256,
        save_generation=snapshot.storage.saved_generation,persistence="unsaved")
    party=tuple(PartyMember(slot=p.slot,individual_id=member_identity(p),species_id=p.species_id,
        level=p.level,experience=p.experience,hp=p.hp,max_hp=p.max_hp,status=p.status,ability_id=p.ability,held_item_id=p.held_item,
        moves=tuple(Move(move_id=m,pp=pp,max_pp=maximum) for m,pp,maximum in p.moves),
        is_egg=p.is_egg,bad_egg=p.bad_egg,identity_source="native_identity",evidence_sha256=snapshot.snapshot_sha256)
        for p in snapshot.party)
    founder=next((p for p in party if p.slot==snapshot.founder_slot),None)
    # Status values are the native HelixSignalInspect contract, not prose guesses.
    location="party" if snapshot.founder_status in (1,3) else "boxed" if snapshot.founder_status==2 else (
        "absent" if snapshot.founder_status==4 else "unknown")
    selected=SelectedCompanion(individual_id=founder.individual_id if founder else None,location=location)
    names=("items","keyItems","pokeBalls","TMsHMs","berries")
    pockets=[]
    for index,name in enumerate(names):
        slots=[row for row in snapshot.inventory if row[0]==index]
        pockets.append(Pocket(pocket=name,capacity=len(slots),entries=tuple(
            InventoryEntry(slot=slot,item_id=item,quantity=quantity) for _,slot,item,quantity in slots if item)))
    inventory=Inventory(money=snapshot.money,coins=None,pockets=tuple(pockets),
        prepared_samples=(("expedition.prepared_sample",) if snapshot.sample_available==1 else ())
            + (("field_research.culture",) if snapshot.field_culture == 1 else ()))
    flags=snapshot.expedition_flags
    facts=[]
    if flags is not None:
        if flags & 7 == 7:facts.append("field_observations")
        if flags & 64:facts.append("inconclusive")
        if flags & 8:facts.append("controlled_stable" if snapshot.condition==1 else "controlled_sensitive")
        for bit,name in ((2,"field.water_observed"),(4,"field.signal_observed"),(64,"lab.preliminary_inconclusive"),
                         (8,"lab.controlled_readings"),(16,"device.installed"),(32,"field.application_observed")):
            if flags & bit: facts.append(name)
        if flags & 8: facts.append("lab.condition.stable" if snapshot.condition==1 else "lab.condition.sensitive")
    if snapshot.founder_status==1: facts.append("companion.ready")
    if snapshot.founder_status==3: facts.append("companion.fainted")
    if snapshot.field_research_flags is not None:
        from companion.field_research import COLLECT_FLAGS, PROCESS_FLAGS
        research = snapshot.field_research_flags
        if research & 1:
            facts.append("field_research.known")
            if snapshot.field_culture == 1: facts.append("field_research.culture_carried")
            if snapshot.field_processed: facts.append("field_research.processed")
            if not research & 128 and research & COLLECT_FLAGS == COLLECT_FLAGS and snapshot.field_culture == 0 and snapshot.field_collections < 65535:
                facts.append("field_research.collect_ready")
            if not research & 128 and research & PROCESS_FLAGS == PROCESS_FLAGS and snapshot.field_culture == 1:
                facts.append("field_research.process_ready")
    equipment=[]
    if snapshot.station_state in (0xB3,0xB5): equipment.append("station.hp")
    if snapshot.station_state in (0xB4,0xB6): equipment.append("station.pp")
    if founder is not None and founder.hp>0 and not founder.is_egg and not founder.bad_egg:
        if snapshot.station_state in (0xB3,0xB5) and founder.hp<founder.max_hp:
            equipment.append("hp_station_needed")
        if snapshot.station_state in (0xB4,0xB6) and any(m.pp<m.max_pp for m in founder.moves):
            equipment.append("pp_station_needed")
    progress=Progress(active_quests=tuple(project_instance_id(s) for s in snapshot.storage.slots if s.status==1),
        inactive_quests=archived_projects.inactive_instances,archived_segments=archived_projects.sealed_segments,
        completed_quests=archived_projects.completed_instances+tuple(project_instance_id(s) for s in snapshot.storage.slots if s.status==2),
        equipment=tuple(equipment),discovered_facts=tuple(facts))
    missing=["inventory.coins","inventory.pc","inventory.tools","party.boxed_roster","party.nicknames",
             "progress.badges","progress.authored_quests","progress.commitments","progress.training_eligibility","relationships","genetic_readings"]
    missing.extend(archived_projects.unavailable)
    if saved_binding is None: missing.append("ordinary_save_head")
    if capability_sha256 is None: missing.append("capability_manifest_identity")
    if package_sha256 is None: missing.append("package_identity")
    if snapshot.sample_available is None: missing.append("inventory.prepared_samples")
    if snapshot.field_research_flags is None or not snapshot.field_research_flags & 1:
        missing.append("progress.field_research")
    if scope.native_epoch==0: missing.append("native_session_epoch")
    if len(public_projects) != sum(s.status != 0 for s in snapshot.storage.slots):
        missing.append("progress.current_project_summaries")
    if archived_projects.completed_instances or archived_projects.inactive_instances or archived_projects.sealed_segments:
        missing.append("progress.archived_project_summaries")
    return TrainerGameContext(provenance=provenance,language=snapshot.language,
        location=Location(map_id=f"map:{snapshot.map_group}.{snapshot.map_number}",group=snapshot.map_group,
            number=snapshot.map_number,x=snapshot.x,y=snapshot.y,mode="field"),party=party,
        selected_companion=selected,inventory=inventory,progress=progress,public_projects=public_projects,
        recent_events=events,preferences=preferences,
        unavailable_domains=tuple(["jev"]+([] if events else ["events"])+([] if preferences else ["preferences"])),
        unavailable_fields=tuple(missing))


class NativeContextAdapter:
    """Bounded observed context journal; source snapshots never become actions."""
    def __init__(self,path,*,scope=NativeContextScope(),capability_sha256=None,package_sha256=None,clock=None,event_reader=None,archive_reader=None,project_reader=None):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        self.scope,self.capability_sha256,self.package_sha256=scope,capability_sha256,package_sha256
        self.clock=clock or (lambda:int(time.time()))
        self.event_reader=event_reader
        self.archive_reader=archive_reader
        self.project_reader=project_reader
        self.db=sqlite3.connect(path)
        path.chmod(0o600)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS native_contexts(id INTEGER PRIMARY KEY,snapshot TEXT UNIQUE,body TEXT NOT NULL,sha TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS native_context_heads(scope TEXT PRIMARY KEY,epoch INTEGER,sequence INTEGER);
        """)
        if "snapshot" not in {row[1] for row in self.db.execute("PRAGMA table_info(native_context_heads)")}:
            self.db.execute("ALTER TABLE native_context_heads ADD COLUMN snapshot TEXT")
        self.latest=None

    def observe(self,snapshot,*,session_id=None,ring=None,supplement=None):
        scope=self.scope if session_id is None else replace(self.scope,session_id=session_id)
        if ring is not None:
            require(ring.store_id==snapshot.storage.store_id
                    and ring.saved_generation==snapshot.storage.saved_generation
                    and all(e.mutation_revision<=snapshot.storage.mutation_revision for e in ring.events),
                    "native_ring_context_mismatch")
            scope=replace(scope,native_epoch=ring.epoch)
        events=() if self.event_reader is None else self.event_reader(snapshot)
        context=trainer_context_from_snapshot(snapshot,scope=scope,
            capability_sha256=self.capability_sha256,package_sha256=self.package_sha256,
            observed_at=self.clock(),events=events,
            public_projects=() if self.project_reader is None else self.project_reader(snapshot),
            archived_projects=ArchiveProjection() if self.archive_reader is None else self.archive_reader(snapshot))
        if ring is not None:
            from companion.dynamic_history import observed_events
            context=TrainerGameContext.model_validate(context.model_dump() | {
                "recent_events":observed_events(ring,context.provenance),
                "unavailable_domains":tuple(v for v in context.unavailable_domains if v!="events"),
                "unavailable_fields":context.unavailable_fields+("saved_event_ancestry",)})
        if supplement is not None:
            from companion.trainer_supplement import apply_supplement
            context=apply_supplement(context,supplement)
        body=canonical(context.local_record())
        key=digest(context.provenance.history_scope+(scope.session_id,))
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            old=self.db.execute("SELECT epoch,sequence,snapshot FROM native_context_heads WHERE scope=?",(key,)).fetchone()
            require(old is None or scope.native_epoch>old[0] or scope.native_epoch==old[0]
                    and snapshot.sequence>=old[1],"stale_native_context")
            require(old is None or (scope.native_epoch,snapshot.sequence)!=(old[0],old[1])
                    or old[2] is None or snapshot.snapshot_sha256==old[2],"changed_native_context")
            observation_key=digest([key,scope.native_epoch,snapshot.snapshot_sha256])
            self.db.execute("INSERT OR IGNORE INTO native_contexts(snapshot,body,sha) VALUES(?,?,?)",
                            (observation_key,body,sha256(body.encode()).hexdigest()))
            self.db.execute("INSERT OR REPLACE INTO native_context_heads VALUES(?,?,?,?)",(key,scope.native_epoch,snapshot.sequence,snapshot.snapshot_sha256))
            self.db.execute("DELETE FROM native_contexts WHERE id NOT IN (SELECT id FROM native_contexts ORDER BY id DESC LIMIT 128)")
        self.latest=context
        return context

    def close(self):
        self.db.close()
