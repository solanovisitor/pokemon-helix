"""Native-format pins and actual SDK projection, with no provider or emulator."""
import asyncio
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import struct
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from companion.native_trainer_context import NativeContextAdapter, trainer_context_from_snapshot
from companion.npc_game_context import NativeDialogueCapture, RecentNativeContextReader, parse_native_request
from companion.project_context import PublicProjectReader, summarize_payload
from companion.quest_program_director_backend import director_qualification_backend
from companion.quest_program_service import QualificationService, decode_snapshot, validate_payload, wrap_records
from companion.settings import SettingsStore
from companion.shared_npc import SharedNpcDialogue
from game_agents.npc_personality import PersonalityCatalog
from game_agents.player_context import inspect_human_message
from game_agents.quest_program import _compile, canonical, digest, parse, QuestProgram
from game_agents.trainer_context import PartyMember, TrainerGameContext
from test_npc_game_context import fresh_wire, REQUEST, LAUNCH
from tests.test_npc_middleware import OfflineModel
from tests.test_quest_program_director_backend import lab_wire
from tests.test_quest_program_service import BUILD, snapshot


class PublicProjectContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "programs.sqlite"
        self.backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / "director", world_id="local-world")
        self.adapter = NativeContextAdapter(self.root / "contexts.sqlite", clock=lambda: 110)
        self.addCleanup(self.adapter.close)
        self.service = QualificationService(self.path, build_sha256=BUILD, backend=self.backend, context_adapter=self.adapter)
        self.addCleanup(self.service.close)
        self.payload = asyncio.run(self.service.resolve_for_transport(self.decode(lab_wire(flags=7)), slot=0, language="en"))
        self.program, _ = self.backend.archive.lookup(validate_payload(self.payload)["package_sha256"])
        self.reader = PublicProjectReader(self.path, build_sha256=BUILD)

    def decode(self, raw):
        return decode_snapshot(raw, BUILD, "isolated")

    def observed(self, *, checkpoint=0, effects=0, payload=None):
        return self.decode(lab_wire(seq=2, active=payload or self.payload, checkpoint=checkpoint, effects=effects))

    def test_xp_is_exact_native_capture_not_level_derived_and_old_capture_unknown(self):
        original = bytearray(snapshot())
        struct.pack_into("<I", original, 128 + 3 * 4, 123456)
        observed = self.decode(bytes(original))
        context = trainer_context_from_snapshot(observed, observed_at=110)
        self.assertEqual(context.party[0].experience, 123456)
        self.assertEqual(context.project()["party"][0]["experience"], 123456)
        self.assertEqual(context.party[0].level, 3)
        old = context.party[0].model_dump(); old.pop("experience")
        self.assertIsNone(PartyMember.model_validate(old).experience)
        for value in (-1, 2**32, True):
            with self.assertRaises(ValueError):
                PartyMember.model_validate(old | {"experience": value})

    def test_cached_proposal_is_not_accepted_and_future_actions_are_not_effects(self):
        self.assertEqual(self.reader(self.decode(lab_wire())), ())
        observed = self.observed()
        summary, = self.reader(observed)
        self.assertEqual(summary.state, "active")
        self.assertEqual(summary.accepted_prompt, self.program.nodes[0].text.en)
        self.assertEqual(summary.maximum_remaining_sample_cost, 1)
        self.assertEqual(summary.committed_actions, ())
        self.assertEqual(summary.save_status, "unknown")
        self.assertEqual(summary.feasibility, "native_recheck_required")
        self.assertEqual(summary.next_step.kind, "choice")
        self.assertEqual(set(summary.next_step.choices_preview), {"Stable guide", "Change sensor"})
        self.assertEqual({a.capability for a in summary.reachable_methods}, {"lab.compare", "lab.prepare", "device.install.marker", "device.install.sensor"})
        # The normal service adapter shares the exact same public projection.
        context = self.adapter.observe(observed)
        self.assertEqual(context.public_projects, (summary,))

    def test_native_effect_mask_and_checkpoint_omit_spent_cost_but_old_save_does_not(self):
        prepared = next(n for n in self.program.nodes if n.op == "action" and n.capability == 4 and n.arguments == (1,))
        compared = next(n for n in self.program.nodes if n.op == "action" and n.capability == 3)
        mask = (1 << prepared.id) | (1 << compared.id)
        summary, = self.reader(self.observed(checkpoint=prepared.next, effects=mask))
        self.assertEqual(summary.maximum_remaining_sample_cost, 0)
        self.assertEqual({a.capability for a in summary.committed_actions}, {"lab.prepare", "lab.compare"})
        self.assertNotIn("device.install.marker", {a.capability for a in summary.committed_actions})
        old, = self.reader(self.observed())
        self.assertEqual(old.committed_actions, ())
        self.assertEqual(old.maximum_remaining_sample_cost, 1)
        forged = self.observed(checkpoint=0, effects=mask)
        self.assertEqual(self.reader(forged), ())
        self.assertIn("progress.current_project_summaries", trainer_context_from_snapshot(forged,
            observed_at=110, public_projects=self.reader(forged)).unavailable_fields)

    def test_exact_revision_locale_branch_build_serial_and_instance_are_required(self):
        observed = self.observed()
        portuguese, = self.reader(replace(observed, language="pt-BR"))
        self.assertEqual(portuguese.accepted_prompt, self.program.nodes[0].text.pt)
        self.assertNotEqual(portuguese.next_step.choices_preview, self.reader(observed)[0].next_step.choices_preview)
        self.assertEqual(self.reader(replace(observed, branch_id="other")), ())
        with self.assertRaises(ValueError):
            self.reader(replace(observed, build_sha256="f"*64))
        for values in ({"revision": 2}, {"instance_id": "f"*32}, {"serial": 7}, {"segment_ordinal": 1}):
            changed = replace(observed, storage=replace(observed.storage, slots=(replace(observed.storage.slots[0], **values), observed.storage.slots[1])))
            self.assertEqual(self.reader(changed), ())

    def test_successor_reads_exact_version_and_older_save_keeps_original_instruction(self):
        changed = self.program.model_dump(mode="json")
        changed["revision"] = 2
        changed["nodes"][0]["text"] = {"en": "Review another method.", "pt": "Confira outro método."}
        revision = parse(QuestProgram, changed)
        raw = wrap_records(_compile(revision, "en"), serial=1,
                           instance_id=validate_payload(self.payload)["instance_id"], program_revision=2)
        row = list(self.service.db.execute("SELECT * FROM qualification_payloads WHERE locale='en'").fetchone())
        row[5:8] = [digest(revision), raw, sha256(raw).hexdigest()]
        self.service.db.execute("INSERT INTO qualification_versions VALUES(?,?,?,?,?,?,?,?,?)", row)
        self.assertEqual(self.reader(self.observed(payload=raw))[0].accepted_prompt, "Review another method.")
        self.assertEqual(self.reader(self.observed())[0].accepted_prompt, self.program.nodes[0].text.en)
        self.assertEqual(self.backend.offline_model._calls, 2)

    def test_corrupt_or_missing_package_stays_unknown_and_never_reads_private_jobs(self):
        self.service.db.execute("CREATE TABLE npc_project_jobs(private TEXT)")
        self.service.db.execute("INSERT INTO npc_project_jobs VALUES('private NPC suggestion')")
        summary = self.reader(self.observed())
        self.assertNotIn("private NPC", canonical([s.model_dump(mode="json") for s in summary]))
        self.service.db.execute("UPDATE qualification_payloads SET checksum=?", ("0"*64,))
        self.assertEqual(self.reader(self.observed()), ())
        self.assertEqual(PublicProjectReader(self.root / "missing", build_sha256=BUILD)(self.observed()), ())

    def test_completed_state_requires_native_end_and_does_not_infer_a_save(self):
        end = next(n for n in self.program.nodes if n.op == "end")
        observed = self.observed(checkpoint=end.id)
        selected = replace(observed.storage.slots[0], status=2, outcome=1)
        observed = replace(observed, storage=replace(observed.storage, slots=(selected, observed.storage.slots[1])))
        summary, = self.reader(observed)
        self.assertEqual((summary.state, summary.next_step.kind, summary.native_outcome), ("completed", "end", 1))
        self.assertEqual(summary.maximum_remaining_sample_cost, 0)
        self.assertEqual(summary.committed_actions, ())  # no invented effect from generated ending copy
        self.assertEqual(summary.save_status, "unknown")

    def test_two_resident_projects_are_bounded_and_each_uses_its_own_pin(self):
        meta = validate_payload(self.payload)
        second = wrap_records(_compile(self.program, "en"), serial=2, instance_id="22"*16, program_revision=1)
        row = list(self.service.db.execute("SELECT * FROM qualification_payloads WHERE locale='en'").fetchone())
        row[2], row[4], row[6], row[7] = 2, "22"*16, second, sha256(second).hexdigest()
        self.service.db.execute("INSERT INTO qualification_payloads VALUES(?,?,?,?,?,?,?,?,?)", row)
        observed = self.observed()
        second_slot = replace(observed.storage.slots[0], serial=2, instance_id="22"*16)
        observed = replace(observed, storage=replace(observed.storage, next_serial=3,
            slots=(observed.storage.slots[0], second_slot)))
        summaries = self.reader(observed)
        context = trainer_context_from_snapshot(observed, observed_at=110, public_projects=summaries)
        self.assertEqual([p.slot for p in summaries], [0, 1])
        self.assertEqual(len({p.instance_id for p in summaries}), 2)
        self.assertLess(len(canonical(context.project()).encode()), 16384)
        self.assertNotIn("progress.current_project_summaries", context.unavailable_fields)
        self.assertEqual({p.package_sha256 for p in summaries}, {meta["package_sha256"]})

    def test_alternate_preparation_cost_matches_actual_native_conservative_review(self):
        from game_agents.quest_program import Node, LocalizedText
        cc = shutil.which("cc")
        if cc is None:
            self.skipTest("C compiler unavailable")
        text = LocalizedText(en="Check the next method.", pt="Confira o próximo método.")
        nodes = (Node(id=0, op="action", capability=4, arguments=(1,), text=text, next=2, alternate=1),
                 Node(id=1, op="action", capability=4, arguments=(1,), text=text, next=2),
                 Node(id=2, op="action", capability=5, arguments=(0,), text=text, next=3),
                 Node(id=3, op="end", text=text, outcome="installation"))
        program = self.program.model_copy(update={"nodes": nodes})
        raw = wrap_records(_compile(program, "en"), serial=1, instance_id="11"*16, program_revision=1)
        summary = summarize_payload(self.observed(payload=raw), 0, raw, capabilities=1022)
        wrapper = self.root / "future.c"
        wrapper.write_text('#include "helix_quest_successor.h"\n#include <stdio.h>\n'
            'int main(int argc,char **argv){struct HqpProgram p;u32 mask,cost;FILE *f;'
            'if(argc!=2 || !(f=fopen(argv[1],"rb")))return 1;'
            'if(fread(&p,1,sizeof(p),f)!=sizeof(p))return 2;fclose(f);'
            'if(HqsFutureInfo(&p,0,&mask,&cost)!=HQS_OK)return 3;printf("%u",cost);return 0;}\n')
        native = Path(__file__).resolve().parents[1] / "gameplay/native"
        binary = self.root / "future"
        compiled = subprocess.run([cc, "-std=c99", "-DHELIX_CONTENT_STORAGE_HOST", "-I", str(native),
            *(str(native / name) for name in ("helix_content_storage.c", "helix_quest_program.c",
                "helix_quest_successor.c", "helix_dynamic_history.c")), str(wrapper), "-o", str(binary)], capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        package = self.root / "package.bin"; package.write_bytes(raw)
        actual = subprocess.run([str(binary), str(package)], capture_output=True, text=True)
        self.assertEqual(actual.returncode, 0, actual.stderr)
        self.assertEqual(summary.maximum_remaining_sample_cost, int(actual.stdout))
        self.assertEqual(summary.maximum_remaining_sample_cost, 2)

    def test_qpg2_history_lookup_binds_segment_and_next_segment_is_not_completion(self):
        from game_agents.quest_segments import QuestSegment, compile_segment
        body = self.program.model_dump(mode="json")
        body.update(schema_version=2, episode_id="episode:public", segment_ordinal=1, revision=2, final=False)
        for node in body["nodes"]:
            if node["op"] == "end":
                node["op"], node["outcome"] = "next_segment", "none"
        segment = parse(QuestSegment, body)
        raw = wrap_records(compile_segment(segment, "en"), serial=1,
            instance_id=validate_payload(self.payload)["instance_id"], program_revision=2)
        history = self.root / "segments.sqlite"
        observed = self.observed()
        selected = replace(observed.storage.slots[0], package_sha256=digest(segment), revision=2, segment_ordinal=1,
            checkpoint=next(n.id for n in segment.nodes if n.op == "next_segment"))
        observed = replace(observed, storage=replace(observed.storage, version=5, slots=(selected, observed.storage.slots[1])))
        scope = digest([BUILD, "isolated", observed.storage.store_id, 1, selected.instance_id])
        with sqlite3.connect(history) as db:
            db.execute("CREATE TABLE segment_config(id INTEGER PRIMARY KEY,body TEXT)")
            db.execute("INSERT INTO segment_config VALUES(1,?)", (canonical({"build": BUILD}),))
            db.execute("CREATE TABLE segment_programs(scope TEXT,package TEXT,locale TEXT,payload BLOB,checksum TEXT)")
            db.execute("INSERT INTO segment_programs VALUES(?,?,?,?,?)", (scope, digest(segment), "en", raw, sha256(raw).hexdigest()))
        reader = PublicProjectReader(self.path, build_sha256=BUILD, history=history)
        summary, = reader(observed)
        self.assertEqual((summary.state, summary.next_step.kind, summary.segment_ordinal), ("active", "next_segment", 1))
        self.assertEqual(summary.save_status, "unknown")
        self.assertEqual(summary.committed_actions, ())
        with sqlite3.connect(history) as db:
            db.execute("UPDATE segment_config SET body=?", (canonical({"build": "f"*64}),))
        self.assertEqual(reader(observed), ())

    def test_same_public_project_reaches_two_real_sdk_npc_roles_without_private_job_data(self):
        model = OfflineModel()
        reader = RecentNativeContextReader(self.root / "context", self.root / "history", programs=self.path,
            build_sha256=BUILD, branch="isolated", launcher_session=LAUNCH, clock=lambda: 110)

        async def run():
            with patch("companion.shared_npc.fixture_model", lambda: model):
                provider = SharedNpcDialogue(self.root / "npc", personality_catalog=PersonalityCatalog.create(
                    self.root / "personalities.json", world_id="local-world", seed=1),
                    settings=SettingsStore(self.root / "settings.json"), save_id="isolated", clock=lambda: 110,
                    game_context_reader=reader)
            try:
                for sequence, npc in ((1, 1), (2, 6)):
                    request, capture = parse_native_request(fresh_wire(request=replace(REQUEST, request=sequence, npc=npc)))
                    raw = bytearray(capture.capture)
                    raw[64:2976] = lab_wire(seq=sequence, active=self.payload)
                    await provider(request, game_capture=NativeDialogueCapture(bytes(raw), capture.history, capture.supplement))
            finally:
                await provider.close()

        asyncio.run(run())
        packets = [inspect_human_message(messages[-1])["context"] for messages, _ in model._calls]
        self.assertEqual([p["npc_personality"]["npc_id"] for p in packets], ["ivo", "ada"])
        views = [p["trainer_game_observation"]["context"]["public_projects"] for p in packets]
        self.assertEqual(views[0], views[1])
        self.assertEqual(views[0][0]["package_sha256"], validate_payload(self.payload)["package_sha256"])
        self.assertEqual(len(model._calls), 2)
        self.assertFalse(any("job_id" in canonical(view) for view in views))


if __name__ == "__main__":
    unittest.main()
