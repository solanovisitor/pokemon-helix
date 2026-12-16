"""The optional release survives isolated builds and public segment reentry."""
from dataclasses import replace
from hashlib import sha256
import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest

from companion.dynamic_history import NativeHistoryStore
from companion.field_research import offers
from companion.project_context import PublicProjectReader
from companion.quest_program_service import SavedSlot, decode_snapshot, wrap_records
from companion.quest_segment_service import SegmentService
from game_agents.quest_program import AdmissionContext, canonical, digest, parse
from game_agents.quest_segments import QuestSegment, compile_segment
from tests.test_field_research import research_wire
from tests.test_quest_program_service import BUILD

ROOT = Path(__file__).resolve().parents[1]


class FieldResearchCompatibilityTests(unittest.TestCase):
    def test_isolated_overlay_installs_new_dependencies_before_wiring(self):
        spec = importlib.util.spec_from_file_location("field_research_overlay_build", ROOT / "scripts/build-personalized-gameplay.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp)
            (game / "src").mkdir(); (game / "include").mkdir()
            # The reconstructed predecessor has only expedition v1 handlers.
            (game / "src/helix_expedition.c").write_text("legacy expedition\n")
            module.install_native_overlays(game)
            self.assertIn("bool32 HelixFieldResearchAvailable", (game / "src/helix_expedition.c").read_text())
            self.assertIn("HelixFieldResearchCapture", (game / "include/helix_expedition.h").read_text())
            self.assertIn("HelixFieldResearchCapture", (game / "src/helix_dynamic.c").read_text())
            self.assertIn("gHelixExpeditionSaveLayout[0] == 2", (game / "src/helix_jev_projects.c").read_text())

    def test_segment_history_retains_release_mask_and_public_resource_summary(self):
        snapshot = decode_snapshot(research_wire(cargo=1, field=False), BUILD, "isolated")
        programs, registry, _ = offers(snapshot, build_sha256=BUILD)
        body = programs[0][1].model_dump(mode="json")
        body.update(schema_version=2, episode_id="episode:research", segment_ordinal=1, revision=2, final=True)
        segment = parse(QuestSegment, body)
        raw = wrap_records(compile_segment(segment, "en"), serial=1, instance_id="11"*16, program_revision=2)
        selected = SavedSlot(1, "11"*16, digest(segment), 1, 2, 2, 0, 2, 0, segment_ordinal=1)
        snapshot = replace(snapshot, storage=replace(snapshot.storage, version=5, next_serial=2,
            mutation_revision=2, slots=(selected, snapshot.storage.slots[1])))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"segments.sqlite"
            history = NativeHistoryStore(path, build_sha256=BUILD, capability_mask=7166)
            self.addCleanup(history.close)
            service = SegmentService(history, context_factory=lambda *_: AdmissionContext(
                context_sha256="b"*64, build_sha256=BUILD))
            scope = service.scope(snapshot.branch_id, snapshot.storage.store_id, 1, selected.instance_id)
            with history.db:
                history.db.execute("INSERT INTO segment_programs VALUES(?,?,?,?,?,?,?)", (
                    scope, digest(segment), "en", "episode:research", canonical(segment), raw, sha256(raw).hexdigest()))
            reader = PublicProjectReader(Path(temp)/"unavailable-programs.sqlite", build_sha256=BUILD, history=path)
            summary, = reader(snapshot)
            self.assertEqual(summary.next_step.capability, "lab.culture.process")
            self.assertEqual(summary.next_step.field_culture_cost, 1)
            # Wrong/missing release bindings do not turn into silently accepted
            # capabilities merely because a payload contains their numeric ID.
            with history.db:
                history.db.execute("UPDATE segment_capability_config SET mask=1022")
            self.assertEqual(reader(snapshot), ())
            with self.assertRaisesRegex(ValueError, "segment_capabilities_changed"):
                SegmentService(history, context_factory=lambda *_: None)

    def test_existing_segment_configuration_is_not_rewritten_during_upgrade(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"legacy.sqlite"
            configuration = canonical({"build": BUILD, "max_model_attempts": 1})
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE segment_config(id INTEGER PRIMARY KEY,body TEXT)")
                db.execute("INSERT INTO segment_config VALUES(1,?)", (configuration,))
            history = NativeHistoryStore(path, build_sha256=BUILD, capability_mask=1022)
            self.addCleanup(history.close)
            SegmentService(history, context_factory=lambda *_: None)
            self.assertEqual(history.db.execute("SELECT body FROM segment_config").fetchone(), (configuration,))
            self.assertEqual(history.db.execute("SELECT mask FROM segment_capability_config").fetchone(), (1022,))
