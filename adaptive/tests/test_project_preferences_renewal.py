"""Explicit corrections and renewable native-semantic proposals, offline only."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

from companion.npc_project_jobs import ProjectRequestBroker, player_preference_command
from companion.project_preferences import PreferenceJournal, preference_command
from companion.quest_program_runtime import ControllerOfferRuntime, method_signatures
from game_agents.quest_program import Node, digest, parse, QuestProgram
from game_agents.quest_program_composition import future_program
from tests import test_npc_project_jobs as broker_cases
from tests import test_quest_offer_director as director_cases
from tests.test_quest_program_director_backend import BUILD


class PreferenceRenewalTests(unittest.TestCase):
    def setUp(self):
        self.env = broker_cases.NpcProjectJobTests(methodName="runTest")
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.assertIs(self.env.backend.runtime.preferences, self.env.broker.preferences)

    def correction(self, text, seq=1):
        return self.env.bound(seq=seq, utterance=text).correct_project_preferences()

    def test_patch_commands_merge_and_inspection_preserves_exact_player_provenance(self):
        first = self.correction("less combat")
        second = self.correction("guardar a amostra", 2)
        third = self.correction("mais exploração; mais desafio", 3)
        self.assertTrue(second["explicit"]["avoid_combat"])
        self.assertEqual(second["explicit"]["sample_limit"], 0)
        self.assertEqual(third["explicit"]["style_weights"]["exploration"], 2)
        self.assertEqual(third["explicit"]["style_weights"]["challenge"], 2)
        self.assertEqual(third["provenance"]["avoid_combat"], first["provenance"]["avoid_combat"])
        self.assertFalse(third["native_acceptance"])
        before = self.env.broker.preferences.snapshot(self.env.context(3)[1])
        self.env.bound(seq=4).request_project("Try a challenge", ["combat"], {"prepared_sample": 1})
        self.assertEqual(self.env.broker.preferences.snapshot(self.env.context(4)[1]), before)
        with self.env.broker.connect() as db:
            bodies = [json.loads(row[0]) for row in db.execute("SELECT body FROM project_preference_events ORDER BY rowid")]
        self.assertEqual([b["utterance"] for b in bodies], ["less combat", "guardar a amostra", "mais exploração; mais desafio"])
        self.assertEqual({b["source"] for b in bodies}, {"explicit_player_text"})
        focused = self.env.bound(seq=5, utterance="ver preferência de exploração").inspect_project_preferences()
        self.assertEqual(focused["focus"], "style.exploration")
        self.assertEqual(focused["explicit"]["style_weights"]["exploration"], 2)
        self.assertEqual(focused["revision"], third["revision"])

    def test_exact_grammar_conflicts_unknown_words_and_per_field_relaxation(self):
        self.assertEqual(player_preference_command("mostrar preferências"), "inspect")
        self.assertIsNone(player_preference_command("The NPC suggested more combat someday"))
        self.correction("less combat; preserve the sample")
        relaxed = self.correction("allow combat; usar até 2 amostras", 2)
        self.assertFalse(relaxed["explicit"]["avoid_combat"])
        self.assertEqual(relaxed["explicit"]["sample_limit"], 2)
        for text in ("less combat; allow combat", "reset preferences; more challenge"):
            with self.assertRaisesRegex(ValueError, "project_conflicting_player_constraints"):
                preference_command(text)
        unknown = self.correction("Let us defeat everything", 3)
        self.assertEqual(unknown["status"], "preferences_unchanged")
        self.assertEqual(unknown["revision"], relaxed["revision"])

    def test_reset_clears_hns_ranking_without_erasing_legacy_or_game_history(self):
        _, context = self.env.context()
        runtime = self.env.backend.runtime
        runtime.correct(context, goal=2, control_id="observed-native-control")
        self.assertEqual(self.env.bound().inspect_project_preferences()["explicit"]["method"], 2)
        self.correction("more challenge; keep the sample", 2)
        reset = self.correction("redefinir preferências", 3)
        self.assertEqual(reset["status"], "preferences_reset")
        self.assertEqual(runtime.preference(context), 0)
        self.assertFalse(any(reset["explicit"]["style_weights"].values()))
        self.assertIsNone(reset["explicit"]["sample_limit"])
        with runtime.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM method_corrections").fetchone()[0], 1)
        with self.env.broker.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM project_preference_events").fetchone()[0], 3)
        self.assertEqual(self.env.context()[0].sample_available, 1)
        restarted = ProjectRequestBroker(self.env.broker.path, build_sha256=BUILD, branch="isolated", clock=lambda: 100)
        self.assertEqual(restarted.preferences.snapshot(context), self.env.broker.preferences.snapshot(context))

    def test_late_legacy_method_import_does_not_resurrect_reset_preferences(self):
        _, context = self.env.context()
        self.correction("reset preferences")
        with self.env.backend.runtime.connect() as db:
            db.execute("INSERT INTO method_corrections VALUES(?,?,?)", ("legacy-method", self.env.backend.runtime.history_scope(context), 2))
        self.assertEqual(self.env.backend.runtime.preference(context), 0)

    def test_legacy_broker_journal_is_imported_without_rewriting_old_records(self):
        _, context = self.env.context()
        legacy = {"avoid_combat": True, "resource_limits": {}, "reset": False}
        with self.env.broker.connect() as db:
            db.execute("INSERT INTO project_player_constraints VALUES(?,?,?)",
                ("old-event", self.env.broker.preferences.scope(context), json.dumps(legacy)))
        result = self.correction("preservar a amostra")
        self.assertTrue(result["explicit"]["avoid_combat"])
        self.assertEqual(result["explicit"]["sample_limit"], 0)
        self.assertEqual(result["provenance"]["avoid_combat"]["source"], "legacy_explicit")
        with self.env.broker.connect() as db:
            self.assertEqual(json.loads(db.execute("SELECT body FROM project_player_constraints WHERE event='old-event'").fetchone()[0]), legacy)

    def test_preference_control_is_independent_of_full_queue_and_rejects_stale_binding(self):
        for seq in range(1, 5): self.env.bound(seq=seq).request_project("A useful project")
        result = self.correction("more exploration", 5)
        self.assertEqual(result["explicit"]["style_weights"]["exploration"], 2)
        with self.env.broker.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM npc_project_jobs").fetchone()[0], 4)
        bound = self.env.bound(seq=6, utterance="less combat")
        self.env.broker.clock = lambda: 131
        for method in (bound.correct_project_preferences, bound.inspect_project_preferences):
            with self.assertRaisesRegex(ValueError, "project_fresh_context_required"): method()

    def test_replayed_correction_does_not_expire_later_requests_or_rebind_its_input(self):
        control = self.env.bound(utterance="less combat")
        first = control.correct_project_preferences()
        queued = self.env.bound(seq=2).request_project("A later investigation")
        self.assertEqual(control.correct_project_preferences(), first)
        self.assertEqual(self.env.bound(seq=2).inspect_project_job(queued["job_id"])["status"], "awaiting_native_context")
        with self.assertRaisesRegex(ValueError, "project_preference_rebinding"):
            self.env.bound(utterance="allow combat").correct_project_preferences()

    def test_paused_status_requires_current_exact_inactive_instance_and_serial(self):
        import asyncio
        from companion.quest_program_service import validate_payload
        job = self.env.bound().request_project("Study the field")
        snapshot, _ = self.env.context()
        payload = asyncio.run(self.env.service.resolve_for_transport(snapshot, slot=0, language="en"))
        metadata = validate_payload(payload)
        identity = f'instance:{metadata["instance_id"]}:serial:{metadata["serial"]}'
        _, context = self.env.context(2, epoch=2)
        def status(project_id):
            progress = context.progress.model_copy(update={"inactive_quests": (project_id,)})
            observed = context.model_copy(update={"progress": progress})
            return self.env.broker.bound(observed, npc_id="ada", request_id="9" * 64, fresh=True).inspect_project_job(job["job_id"])
        self.assertEqual(status(identity)["status"], "paused")
        self.assertFalse(status(identity)["native_acceptance"])
        self.assertEqual(status(identity + "0")["status"], "expired")

    def test_explicit_challenge_ranks_fixed_native_practice_without_inventing_difficulty(self):
        self.correction("more challenge")
        snapshot, context = self.env.context(training=True)
        candidate = self.env.backend(snapshot, slot=0, language="en", trainer_context=context)
        program, _ = self.env.backend.archive.lookup(candidate.records.program_sha256)
        first = future_program(program, program.nodes[0].choices[0].next)
        self.assertEqual([(n.capability, n.arguments) for n in first.nodes if n.op == "action"], [(9, (0,))])
        self.assertEqual(len(program.nodes[0].choices), 3)  # Keep deliberate alternatives.
        self.correction("less challenge; more exploration", 2)
        later, context = self.env.context(2, training=True)
        revised = self.env.backend(later, slot=0, language="en", trainer_context=context)
        program, _ = self.env.backend.archive.lookup(revised.records.program_sha256)
        self.assertEqual(program.nodes[0].choices[0].label.en, "Stable guide")
        self.assertIn(9, {n.capability for n in program.nodes})
        self.correction("less combat", 3)
        later, context = self.env.context(3, training=True)
        revised = self.env.backend(later, slot=0, language="en", trainer_context=context)
        program, _ = self.env.backend.archive.lookup(revised.records.program_sha256)
        self.assertNotIn(9, {n.capability for n in program.nodes})
        self.assertEqual(later.sample_available, 1)

    def test_daily_guidance_survives_reconnect_while_new_requests_are_explicit(self):
        _, context = self.env.context()
        runtime = self.env.backend.runtime
        runtime.begin(context, request="initial")
        runtime.finish(context, request="initial")
        later = context.model_copy(update={"provenance": context.provenance.model_copy(update={
            "session_id": "b" * 32 + "-2", "native_epoch": 2})})
        runtime.begin(later, request="after-load")
        with runtime.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM renewal_jobs WHERE kind='daily'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM renewal_jobs WHERE kind='requested'").fetchone()[0], 2)
        tomorrow = later.model_copy(update={"provenance": later.provenance.model_copy(update={"observed_at": 86500})})
        runtime.begin(tomorrow, request="tomorrow")
        with runtime.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM renewal_jobs WHERE kind='daily'").fetchone()[0], 2)

    def test_novelty_ignores_menu_order_copy_and_checkpoint_padding_and_enforces_unseen_option(self):
        snapshot, context = self.env.context()
        candidate = self.env.backend(snapshot, slot=0, language="en", trainer_context=context)
        program, registry = self.env.backend.archive.lookup(candidate.records.program_sha256)
        rows = program.model_dump(mode="json")
        rows["nodes"][0]["choices"].reverse()
        for index, choice in enumerate(rows["nodes"][0]["choices"]): choice["id"] = index
        reordered = parse(QuestProgram, rows)
        self.assertEqual(sorted(method_signatures(program, registry)), sorted(method_signatures(reordered, registry)))
        first, second = [future_program(program, c.next) for c in program.nodes[0].choices]
        rows = first.model_dump(mode="json")
        for node in rows["nodes"]:
            node["id"] += 1
            for edge in ("next", "alternate"):
                if node[edge] != 255: node[edge] += 1
            for choice in node["choices"]: choice["next"] += 1
        rows["nodes"].insert(0, Node(id=0, op="checkpoint", next=1, text={"en":"Continue this project.","pt":"Continue este projeto."}).model_dump(mode="json"))
        self.assertEqual(method_signatures(first, registry), method_signatures(parse(QuestProgram, rows), registry))
        runtime = ControllerOfferRuntime(self.env.root / "separate-runtime.sqlite", build_sha256=BUILD)
        runtime.finish(context, request="past", program=first, registry=registry)
        offers = tuple((c.label, p) for c, p in zip(program.nodes[0].choices, (first, second)))
        runtime.choose_methods(context, offers, registry, request="new")
        with self.assertRaisesRegex(ValueError, "renewal_requires_unseen_method"):
            runtime.validate_novelty(context, first, registry, request="new")
        runtime.validate_novelty(context, second, registry, request="new")
        novel_first = runtime.choose_methods(context, offers, registry, request="prefer-new", novelty_weight=2)
        self.assertEqual(novel_first[0][1], second)
        runtime.finish(context, request="past", program=first, registry=registry)
        runtime.finish(context, request="intentional-repeat", program=first, registry=registry)
        with runtime.connect() as db:
            self.assertEqual(db.execute("SELECT count FROM method_presentations").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM program_novelty").fetchone()[0], 1)
        with self.assertRaisesRegex(ValueError, "renewal_publication_rebinding"):
            runtime.finish(context, request="past", program=second, registry=registry)


class DeclinedOpportunityTests(unittest.TestCase):
    def test_declined_unexecuted_installation_returns_after_cooldown(self):
        env = director_cases.DirectorTests(methodName="runTest")
        env.setUp(); self.addCleanup(env.doCleanups)
        env.producer.forced = "marker"
        director = env.director()
        director.replenish(env.ctx, trigger=env.trigger())
        old = director.available(env.ctx)[0]
        director.select(env.ctx, old.offer_id, decision="decline")
        self.assertTrue(director.replenish(env.ctx, trigger=env.trigger(2)).unavailable)
        later = env.ctx.model_copy(update={"provenance": env.ctx.provenance.model_copy(update={
            "observed_at": env.ctx.provenance.observed_at + 86400})})
        result = director.replenish(later, trigger=env.trigger(3))
        self.assertEqual(len(result.offer_ids), 1)
        again = director.available(later)[0]
        self.assertTrue(again.repeated_method)
        self.assertNotEqual(again.offer_id, old.offer_id)
        self.assertEqual(director.stats(later)["declined"], 1)


if __name__ == "__main__": unittest.main()
