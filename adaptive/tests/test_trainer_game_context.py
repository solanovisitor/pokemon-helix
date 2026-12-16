"""Synthetic counterfactual packets; these tests make no native gameplay claim."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

from game_agents.trainer_context import (
    Approach, Inventory, InventoryEntry, ItemRequirement, JevContext, Location, Move,
    ObservationPart, ObservedEvent, PartyMember, Pocket, Preference, Progress, Provenance,
    SelectedCompanion, TrainerGameContext, TrainerHistory, assemble_context, canonical,
    feasible_approaches,
)

NOW = 1790000000


def provenance(**updates):
    return Provenance(**(dict(build_sha256="a"*64, capability_manifest_sha256="b"*64,
        package_sha256="c"*64, world_id="fixture", player_id="trainer", save_history_id="history",
        branch_id="original", session_id="session:1", native_epoch=1, revision=1, observed_at=NOW,
        source="synthetic_fixture", save_head_sha256="d"*64, save_generation=1, persistence="unsaved") | updates))


def inventory(quantity=2, money=100):
    return Inventory(money=money, coins=0, pockets=tuple(Pocket(pocket=name, capacity=30,
        entries=(InventoryEntry(slot=0,item_id=13,quantity=quantity),) if name=="items" and quantity else ())
        for name in ("items", "keyItems", "pokeBalls", "TMsHMs", "berries")))


def member(hp=20, pp=5):
    return PartyMember(slot=0, individual_id="founder:1", species_id=1579, level=5, hp=hp,max_hp=20,
        status=0,ability_id=35,held_item_id=0,moves=(Move(move_id=33,pp=pp,max_pp=35),
        *(Move(move_id=0,pp=0,max_pp=0) for _ in range(3))), is_egg=False,
        identity_source="accepted_individual",evidence_sha256="e"*64)


def event(number=1, phase="completed", **updates):
    return ObservedEvent(**(dict(event_id=f"event:{number}",provenance=provenance(revision=number),
        native_sequence=number,kind="preparation",phase=phase,subject_id="sample:1",action_id="prepare",
        before_state_sha256="1"*64,after_state_sha256="2"*64,source="synthetic_fixture") | updates))


def context(**updates):
    values = dict(provenance=provenance(), language="en",location=Location(map_id="HelixField",group=1,
        number=2,x=4,y=5,mode="field"),party=(member(),),
        selected_companion=SelectedCompanion(individual_id="founder:1",location="party"),
        inventory=inventory(),progress=Progress(),unavailable_domains=("jev",))
    return TrainerGameContext(**(values | updates))


def jev(*, replay=False, forecast=False):
    from test_jev_snapshot import wire
    from test_jev_replay import ring_wire
    raw=bytes(wire())
    return JevContext(snapshot_sha256=sha256(raw).hexdigest(),decoder="jev-v1",snapshot_wire_hex=raw.hex(),
        build_sha256="a"*64,replay_ring_hex=ring_wire().hex() if replay else None,
        forecast_available=forecast,forecast_report_sha256="f"*64 if forecast else None)


class TrainerContextTests(unittest.TestCase):
    def test_private_preference_evidence_cannot_change_other_npc_guidance(self):
        private=event(knowledge_scope="npc_local",npc_id="ivo")
        inferred=Preference(key="combat",weight=2,source="inferred",evidence_event_ids=(private.event_id,))
        observed=context(recent_events=(private,),preferences=(inferred,))
        self.assertEqual(observed.project(npc_id="ada")["preferences"],[])
        self.assertEqual(len(observed.project(npc_id="ivo")["preferences"]),1)
        approaches=(Approach(approach_id="a-care",style="care"),Approach(approach_id="b-combat",style="combat"))
        self.assertEqual(feasible_approaches(observed,approaches,npc_id="ada"),("a-care","b-combat"))
        self.assertEqual(feasible_approaches(observed,approaches,npc_id="ivo"),("b-combat","a-care"))
        followup=(Approach(approach_id="followup",style="research",completed_action="prepare"),)
        self.assertEqual(feasible_approaches(observed,followup,npc_id="ada"),())
        self.assertEqual(feasible_approaches(observed,followup,npc_id="ivo"),("followup",))
        unknown=Preference(key="combat",weight=2,source="inferred",evidence_event_ids=("not-observed",))
        self.assertEqual(context(preferences=(unknown,)).project()["preferences"],[])

    def test_twelve_paired_states_change_feasible_guidance_for_mechanical_reasons(self):
        base=context()
        pairs=[
            (base,context(inventory=inventory(0)),Approach(approach_id="material",style="research",items=(ItemRequirement(item_id=13,quantity=1),))),
            (base,context(inventory=inventory(money=0)),Approach(approach_id="cost",style="research",money=50)),
            (base,context(party=(),selected_companion=SelectedCompanion(individual_id="founder:1",location="boxed")),Approach(approach_id="field",style="exploration",companion_in_party=True)),
            (base,context(party=(member(hp=0),)),Approach(approach_id="healthy",style="combat",minimum_hp=1)),
            (base,context(party=(member(pp=0),)),Approach(approach_id="move",style="combat",minimum_pp=1)),
            (context(progress=Progress(equipment=("reader",))),base,Approach(approach_id="equipment",style="research",equipment=("reader",))),
            (context(progress=Progress(discovered_facts=("observed_water",))),base,Approach(approach_id="evidence",style="research",facts=("observed_water",))),
            (context(progress=Progress(commitments=("unfinished",))),base,Approach(approach_id="resume",style="research",commitments=("unfinished",))),
            (context(recent_events=(event(),)),context(recent_events=(event(phase="cancelled"),)),Approach(approach_id="prepared",style="research",completed_action="prepare")),
            (context(jev=jev(replay=True),unavailable_domains=()),context(jev=jev(),unavailable_domains=()),Approach(approach_id="lesson",style="combat",requires_replay=True)),
            (context(jev=jev(forecast=True),unavailable_domains=()),context(jev=jev(),unavailable_domains=()),Approach(approach_id="forecast",style="combat",requires_forecast=True)),
        ]
        for first,second,approach in pairs:
            with self.subTest(approach=approach.approach_id):
                self.assertEqual(feasible_approaches(first,(approach,)),(approach.approach_id,))
                self.assertEqual(feasible_approaches(second,(approach,)),())
                self.assertNotEqual(first.project(required_items=(13,)),second.project(required_items=(13,)))
                self.assertNotEqual(first.human_message(required_items=(13,)).content,
                                    second.human_message(required_items=(13,)).content)
        options=(Approach(approach_id="explore",style="exploration"),Approach(approach_id="train",style="combat"))
        first=context(preferences=(Preference(key="exploration",weight=2,source="explicit"),))
        second=context(preferences=(Preference(key="combat",weight=2,source="explicit"),))
        self.assertEqual(feasible_approaches(first,options),("explore","train"))
        self.assertEqual(feasible_approaches(second,options),("train","explore"))
        self.assertNotEqual(first.project(),second.project())

    def test_coherent_assembly_and_unknown_domains(self):
        c=context()
        parts=tuple(ObservationPart(provenance=c.provenance,domain=name,value=value) for name,value in (
            ("location",c.location),("party",c.party),("inventory",c.inventory),("progress",c.progress),
            ("events",()),("preferences",())))
        kwargs=dict(provenance=c.provenance,language="en",selected_companion=c.selected_companion,
                    unavailable_domains=("jev",))
        self.assertEqual(assemble_context(parts=parts,**kwargs),c)
        with self.assertRaisesRegex(ValueError,"incomplete_context"):
            assemble_context(parts=parts[:-1],**kwargs)
        with self.assertRaisesRegex(ValueError,"torn_context"):
            assemble_context(parts=(parts[0].model_copy(update={"provenance":provenance(revision=2)}),*parts[1:]),**kwargs)
        with self.assertRaises(ValueError):
            context(inventory=None)
        unknown=context(inventory=None,unavailable_domains=("inventory","jev"))
        self.assertIsNone(unknown.project()["inventory"])

    def test_quantities_bounds_and_dependency_absence(self):
        c=context(inventory=inventory(0))
        self.assertEqual(c.project(required_items=(13,))["inventory"]["dependencies"],[{"item_id":13,"quantity":0}])
        with self.assertRaises(ValueError):
            c.inventory.quantity(True)
        with self.assertRaises(ValueError):
            InventoryEntry(slot=0,item_id=13,quantity=True)
        with self.assertRaises(ValueError):
            Pocket(pocket="items",capacity=1,entries=(InventoryEntry(slot=1,item_id=13,quantity=1),))
        with self.assertRaises(ValueError):
            context(party=(member(),member()))
        with self.assertRaises(ValueError):
            context().project(prior_dialogue=("One",)*7)
        forged=context().model_copy(update={"inventory": inventory().model_copy(update={"money": True})})
        with self.assertRaises(ValueError):
            forged.project()

    def test_jev_reuses_public_projection_without_raw_wire_or_rng(self):
        payload=context(jev=jev(replay=True),unavailable_domains=()).project()
        self.assertEqual(payload["jev"]["state"]["rng"],"unknown")
        self.assertEqual(payload["jev"]["state"]["opponent_next_action"],"unknown")
        self.assertEqual(len(payload["jev"]["committed_replay"]),1)
        self.assertNotIn("wire_hex",canonical(payload))
        self.assertLess(len(canonical(payload).encode()),16384)

    def test_declared_cancel_delta_and_npc_scope_do_not_become_completion(self):
        with self.assertRaisesRegex(ValueError,"delta_not_action"):
            event(kind="state_delta")
        with self.assertRaisesRegex(ValueError,"save_not_choice"):
            event(source="save_reconciliation",kind="choice")
        private=event(knowledge_scope="npc_local",npc_id="ivo")
        c=context(recent_events=(private,))
        self.assertEqual(c.project(npc_id="ada")["recent_events"],[])
        self.assertEqual(len(c.project(npc_id="ivo")["recent_events"]),1)
        with self.assertRaisesRegex(ValueError,"event_scope_mismatch"):
            context(recent_events=(event(provenance=provenance(branch_id="copied")),))

    def test_history_retains_milestones_excludes_unsaved_future_after_restart_and_rollback(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"history.sqlite3"
            history=TrainerHistory(path,scope=provenance().history_scope)
            for number in range(1,41):
                history.observe(event(number),durable_kind="milestone" if number==1 else None)
            history.checkpoint("1"*64,parent=None,event_ids=tuple(f"event:{i}" for i in range(1,41)))
            history.restore("1"*64)
            history.observe(event(41),durable_kind="accepted_quest")
            history.checkpoint("2"*64,parent="1"*64,event_ids=("event:41",))
            history.restore("2"*64)
            history.observe(event(42),durable_kind="commitment")
            self.assertEqual(len(history.recent()),16)
            self.assertEqual(len(history.durable()),2)
            history.close()
            history=TrainerHistory(path,scope=provenance().history_scope)
            self.assertEqual(len(history.durable()),2)
            history.restore("1"*64)
            self.assertEqual(len(history.recent()),16)
            self.assertTrue(all(e.provenance.persistence=="saved" for e in history.recent()))
            self.assertNotIn("event:41",[e.event_id for e in history.recent()])
            self.assertEqual([r["id"] for r in history.durable()],["event:1"])
            self.assertEqual(history.db.execute("SELECT COUNT(*) FROM context_events").fetchone()[0],42)
            history.close()
            with self.assertRaisesRegex(ValueError,"separate_branch_store"):
                TrainerHistory(path,scope=provenance(branch_id="copy").history_scope)


if __name__ == "__main__":
    unittest.main()
