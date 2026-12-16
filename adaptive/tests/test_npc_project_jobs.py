"""Real scoped intent queue and native transport; no external model calls."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

from companion.native_trainer_context import NativeContextAdapter, NativeContextScope, trainer_context_from_snapshot
from companion.npc_project_jobs import ProjectRequestBroker
from companion.quest_program_director_backend import director_qualification_backend
from companion.quest_program_service import QualificationService, decode_snapshot, validate_payload
from companion.quest_successor_service import prepare_successor
from game_agents.quest_program import digest
from tests.test_quest_program_director_backend import BUILD, control, lab_wire, training_context

LAUNCH = "a" * 32


class NpcProjectJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.broker = ProjectRequestBroker(self.root / "broker.sqlite3", build_sha256=BUILD, branch="isolated", clock=lambda: 100)
        self.scope = NativeContextScope(world_id="fixture", session_id=LAUNCH+"-1-0", native_epoch=1)
        self.backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / "director", world_id="fixture", capability_mask=1022)
        self.addCleanup(self.backend.close)
        self.adapter = NativeContextAdapter(self.root / "contexts.sqlite3", scope=self.scope, clock=lambda: 100)
        self.addCleanup(self.adapter.close)
        self.service = QualificationService(self.root / "programs.sqlite3", build_sha256=BUILD, backend=self.backend,
            context_adapter=self.adapter, capability_mask=1022, project_broker=self.broker)
        self.addCleanup(self.service.close)

    def context(self, seq=1, *, epoch=1, language="en", raw=None, training=False):
        snapshot = decode_snapshot(lab_wire(seq=seq) if raw is None else raw, BUILD, "isolated")
        snapshot = replace(snapshot, language=language)
        scope = replace(self.scope, session_id=LAUNCH+"b"*16+"-1", native_epoch=epoch)
        context = training_context(snapshot, scope) if training else trainer_context_from_snapshot(snapshot, scope=scope, observed_at=100)
        context = context.model_copy(update={"provenance":context.provenance.model_copy(update={"observed_at":100})})
        return snapshot, context

    def bound(self, *, npc="ada", seq=1, utterance="", **kwargs):
        _, context = self.context(seq, **kwargs)
        return self.broker.bound(context, npc_id=npc, request_id=digest([npc,seq]), player_utterance=utterance, fresh=True)

    def test_replay_scope_locale_and_real_nonce_session(self):
        bound = self.bound()
        result = bound.request_project("Investigate the field", ["exploration"])
        self.assertEqual(result, bound.request_project("Investigate the field", ["exploration"]))
        with self.assertRaisesRegex(ValueError, "project_request_rebinding"):
            bound.request_project("Another goal")
        self.assertEqual(self.bound(npc="ivo").inspect_project_job(result["job_id"])["status"], "not_found")
        self.assertEqual(self.bound(epoch=2).inspect_project_job(result["job_id"])["status"], "expired")
        self.assertEqual(self.bound(language="pt-BR").inspect_project_job(result["job_id"])["status"], "not_found")
        _, context = self.context()
        hdy_context = context.model_copy(update={"provenance":context.provenance.model_copy(update={"session_id":LAUNCH+"-2-0"})})
        claimed = self.broker.claim(hdy_context, native_job="b"*64)
        self.assertEqual(claimed.job_id,result["job_id"])
        self.assertEqual(claimed.npc_id,"ada")

    def test_player_constraints_are_distinct_from_model_suggestion_and_correctable(self):
        first = self.bound(utterance="less combat; keep the sample")
        first.request_project("Try training",["combat"],{"prepared_sample":1})
        _, context = self.context()
        request = self.broker.claim(context,native_job="1"*64)
        self.assertTrue(request.avoid_combat)
        self.assertEqual(request.resource_limits,{"prepared_sample":0})
        self.assertEqual(request.player_utterance,"less combat; keep the sample")
        self.assertEqual(request.intent_source,"npc_suggestion")
        self.broker.finish(request,state="unavailable")
        with self.assertRaisesRegex(ValueError,"project_job_unavailable"):
            self.broker.claim(context,native_job="1"*64)
        self.bound(seq=2,utterance="reset preferences").request_project("Try training",["combat"])
        _, newer = self.context(2)
        reset = self.broker.claim(newer,native_job="2"*64)
        self.assertFalse(reset.avoid_combat); self.assertEqual(reset.resource_limits,{})
        with self.assertRaisesRegex(ValueError,"project_goal_bounds"):
            self.bound(seq=3).request_project("Do this",intent_source="player_choice")

    def test_tcp_pending_sdk_program_reentry_and_accepted_cache_before_queue(self):
        bound = self.bound(utterance="less combat")
        job = bound.request_project("Study the field",["exploration"])
        self.backend.background_candidates = True
        async def run():
            server = await asyncio.start_server(self.service.handle,"127.0.0.1",0)
            async def call(raw,seq):
                reader,writer = await asyncio.open_connection("127.0.0.1",server.sockets[0].getsockname()[1])
                try:
                    writer.write((f"HDY1|REQ|{seq}|en|isolated|0|"+raw.hex()+"\n").encode()); await writer.drain()
                    return (await asyncio.wait_for(reader.readline(),10)).decode().strip()
                finally:
                    writer.close(); await writer.wait_closed()
            try:
                pending = await call(lab_wire(),1)
                self.assertEqual(pending,"HDY1|UNAVAILABLE|1|planning_pending")
                await asyncio.gather(*self.service.background_tasks.values())
                ready = await call(lab_wire(seq=2),2)
                payload = bytes.fromhex(ready.split("|")[4])
                self.bound(seq=3,utterance="keep the sample").request_project("Preserve my sample")
                again = await call(lab_wire(seq=3,active=payload),3)
                self.assertEqual(bytes.fromhex(again.split("|")[4]),payload)
                return payload
            finally:
                server.close(); await server.wait_closed()
        payload = asyncio.run(run())
        self.assertEqual(bound.inspect_project_job(job["job_id"])["status"],"ready")
        self.assertFalse(bound.inspect_project_job(job["job_id"])["native_acceptance"])
        self.assertEqual(self.backend.offline_model._calls,2)
        with self.backend.producer._connect() as db:
            produced = json.loads(db.execute("SELECT result FROM planner_requests WHERE status='complete'").fetchone()[0])
        self.assertEqual(produced["npc_id"],"ada")
        program,_ = self.backend.archive.lookup(validate_payload(payload)["package_sha256"])
        self.assertNotIn(9,{n.capability for n in program.nodes})
        with self.broker.connect() as db:
            self.assertEqual(db.execute("SELECT state,count(*) FROM npc_project_jobs GROUP BY state ORDER BY state").fetchall(),
                             [("awaiting_native_context",1),("ready",1)])

    def test_impossible_player_constraint_refuses_before_model_and_stays_unavailable(self):
        bound = self.bound(utterance="keep the sample")
        job = bound.request_project("Use a field method")
        snapshot,_ = self.context()
        with self.assertRaisesRegex(ValueError,"project_constraints_unavailable"):
            asyncio.run(self.service.resolve_for_transport(snapshot,slot=0,language="en"))
        self.assertEqual(bound.inspect_project_job(job["job_id"])["status"],"unavailable")
        self.assertEqual(self.backend.offline_model._calls,0)

    def test_less_combat_filters_training_and_user_sample_limit_preserves_real_supply(self):
        snapshot,context = self.context(training=True)
        binding = self.broker.bound(context,npc_id="ivo",request_id="1"*64,player_utterance="less combat",fresh=True)
        binding.request_project("Try an investigation",["combat"])
        request = self.broker.claim(context,native_job="3"*64)
        result = self.backend(snapshot,slot=0,language="en",trainer_context=context,project_request=request)
        program,_ = self.backend.archive.lookup(result.records.program_sha256)
        self.assertNotIn(9,{n.capability for n in program.nodes})
        self.assertFalse(result.eligibility.needs_training)
        self.broker.finish(request,state="ready",package=result.records.program_sha256)
        second = self.bound(seq=2,training=True,utterance="reset preferences")
        second.request_project("Keep supply",resource_limits={"prepared_sample":0})
        newer,new_context = self.context(2,training=True)
        request = self.broker.claim(new_context,native_job="4"*64)
        result = self.backend(newer,slot=0,language="en",trainer_context=new_context,project_request=request)
        program,_ = self.backend.archive.lookup(result.records.program_sha256)
        self.assertEqual({n.capability for n in program.nodes if n.op=="action"},{9})
        self.assertEqual(newer.sample_available,1)

    def test_hns_preserves_parent_and_uses_npc_intent_only_at_native_request(self):
        snapshot,_ = self.context()
        old = asyncio.run(self.service.resolve_for_transport(snapshot,slot=0,language="en"))
        self.bound(seq=2,utterance="less combat").request_project("Find a change sensor",["research"])
        current,_ = self.context(2,raw=lab_wire(seq=2,active=old))
        new = asyncio.run(prepare_successor(self.service,current,control(current,goal=2),old,language="en"))
        self.assertNotEqual(validate_payload(new)["package_sha256"],validate_payload(old)["package_sha256"])
        self.assertEqual(self.service.resolve(current,slot=0,language="en"),old)
        with self.backend.producer._connect() as db:
            produced = json.loads(db.execute("SELECT result FROM planner_requests ORDER BY rowid DESC LIMIT 1").fetchone()[0])
        self.assertEqual(produced["npc_id"],"ada")
        with self.broker.connect() as db:
            published = db.execute("SELECT instance_id,serial,package FROM project_publications").fetchone()
        metadata = validate_payload(new)
        self.assertEqual(published,(metadata["instance_id"],metadata["serial"],metadata["package_sha256"]))

    def test_publication_status_follows_current_native_identity_and_archive_head(self):
        from companion.archive_chain import project_instance_id
        from companion.dynamic_history import NativeHistoryStore, decode_ring
        from companion.quest_program_service import decode_storage
        from test_archive_chain import native_retired, v3, with_storage
        from test_native_trainer_context import completed_storage, ring
        from test_quest_program_service import storage
        initial = self.bound()
        job = initial.request_project("Study the field")
        snapshot,context = self.context()
        old = asyncio.run(self.service.resolve_for_transport(snapshot,slot=0,language="en"))
        self.assertEqual(initial.inspect_project_job(job["job_id"])["status"],"ready")
        # Publication is a proposal, not evidence of acceptance. The job table
        # stays ready while the status view follows each fresh observed save.
        active = self.bound(seq=2,raw=lab_wire(seq=2,active=old))
        self.assertEqual(active.inspect_project_job(job["job_id"])["status"],"active")
        self.assertFalse(active.inspect_project_job(job["job_id"])["native_acceptance"])
        current,_ = self.context(2,raw=lab_wire(seq=2,active=old))
        successor = asyncio.run(prepare_successor(self.service,current,control(current),old,language="en"))
        self.assertEqual(validate_payload(successor)["revision"],2)
        raw = v3(completed_storage(successor))
        history = NativeHistoryStore(self.root/"archive-status.sqlite",build_sha256=BUILD,capability_mask=1022)
        self.addCleanup(history.close)
        saved = decode_storage(raw)
        self.assertIsNotNone(history.archive_completed(raw,ring=decode_ring(ring(kinds=(5,),mutation=3)),
            branch="isolated",session="archive-status",payload_lookup=lambda *args:(successor,)))
        retired = native_retired(raw)
        def inspect_storage(value,epoch=2,npc="ada",language="en"):
            observed = replace(with_storage(value),language=language)
            scope = replace(self.scope,native_epoch=epoch)
            projection = history.project(observed)
            projected = trainer_context_from_snapshot(observed,scope=scope,observed_at=100,archived_projects=projection)
            return self.broker.bound(projected,npc_id=npc,request_id=digest([epoch,npc,language]),fresh=True).inspect_project_job(job["job_id"])
        self.assertEqual(inspect_storage(retired)["status"],"completed")
        self.assertEqual(inspect_storage(retired,npc="ivo")["status"],"not_found")
        self.assertEqual(inspect_storage(retired,language="pt-BR")["status"],"not_found")
        # The same job cannot acquire future history when an older save, another
        # serial, or a head without its immutable ancestry is observed.
        self.assertEqual(inspect_storage(v3(storage()))["status"],"expired")
        self.assertEqual(inspect_storage(v3(storage()),epoch=1)["status"],"ready")
        unknown = v3(retired,head="f"*32,count=1)
        self.assertEqual(inspect_storage(unknown)["status"],"expired")
        foreign = context.model_copy(update={"progress":context.progress.model_copy(update={
            "completed_quests":(project_instance_id(replace(saved.slots[0],serial=2)),)})})
        self.assertEqual(self.broker.bound(foreign,npc_id="ada",request_id="8"*64,fresh=True)
            .inspect_project_job(job["job_id"])["status"],"ready")
        request = self.broker.claim(context,native_job=digest(["HDY1",BUILD,"isolated",snapshot.storage.store_id,1]))
        metadata = validate_payload(old)
        self.broker.publish(request,instance_id=metadata["instance_id"],serial=1,package=metadata["package_sha256"])
        with self.assertRaisesRegex(ValueError,"project_publication_changed"):
            self.broker.publish(request,instance_id=metadata["instance_id"],serial=2,package=metadata["package_sha256"])
        with self.broker.connect() as db:
            self.assertEqual(db.execute("SELECT state FROM npc_project_jobs").fetchone(),("ready",))

    def test_cached_payload_repairs_publication_without_claiming_or_inference(self):
        job = self.bound().request_project("Study the field")
        snapshot,_ = self.context()
        payload = asyncio.run(self.service.resolve_for_transport(snapshot,slot=0,language="en"))
        # Simulate the retained-payload commit surviving before broker publication.
        with self.broker.connect() as db:
            db.execute("DELETE FROM project_publications")
            db.execute("UPDATE npc_project_jobs SET state='planning',package=NULL WHERE id=?",(job["job_id"],))
        queued = self.bound(seq=2).request_project("Keep this later request queued")
        later,_ = self.context(2,raw=lab_wire(seq=2,active=payload))
        self.assertEqual(self.service.resolve(later,slot=0,language="en"),payload)
        self.assertEqual(self.backend.offline_model._calls,2)
        self.assertEqual(self.bound(seq=3,epoch=2,raw=lab_wire(seq=3,active=payload))
            .inspect_project_job(job["job_id"])["status"],"active")
        self.assertEqual(self.bound(seq=3).inspect_project_job(queued["job_id"])["status"],"awaiting_native_context")
        with self.broker.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM project_publications").fetchone()[0],1)
        # Locale and native-job identity are never guessed from a matching goal.
        metadata = validate_payload(payload)
        self.assertFalse(self.broker.reconcile_publication(native_job="9"*64,instance_id=metadata["instance_id"],
            serial=1,package=metadata["package_sha256"],language="en"))

    def test_player_limits_apply_to_later_projects_and_reset_without_game_mutation(self):
        self.bound(utterance="less combat").request_project("Field investigation")
        snapshot, context = self.context()
        first = self.broker.claim(context,native_job="1"*64)
        self.broker.finish(first,state="ready",package="2"*64)
        _, newer = self.context(2)
        inherited = self.broker.claim(newer,native_job="3"*64)
        self.assertTrue(inherited.avoid_combat); self.assertEqual(inherited.player_utterance,"less combat")
        self.broker.finish(inherited,state="unavailable")
        self.bound(seq=3,utterance="reset preferences").request_project("A new choice")
        _, newer = self.context(3)
        reset = self.broker.claim(newer,native_job="4"*64)
        self.assertFalse(reset.avoid_combat)
        self.broker.finish(reset,state="unavailable")
        self.assertIsNone(self.broker.claim(newer,native_job="5"*64))
        self.assertEqual(snapshot.sample_available,1)

    def test_queue_capacity_does_not_commit_an_unqueued_preference_and_new_epoch_recovers(self):
        for index in range(4):
            self.assertEqual(self.bound(seq=index+1).request_project("Inspect the field")["status"],"awaiting_native_context")
        full = self.bound(seq=5,utterance="less combat").request_project("Inspect the field")
        self.assertEqual(full["status"],"unavailable"); self.assertIsNone(full["job_id"])
        with self.broker.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM project_player_constraints").fetchone()[0],0)
        self.assertEqual(self.bound(seq=1,epoch=2).request_project("Inspect the field")["status"],"awaiting_native_context")

    def test_explicit_correction_after_failed_background_job_is_a_new_bounded_attempt(self):
        self.backend.background_candidates = True
        self.bound(utterance="keep the sample").request_project("Preserve supply")
        async def run():
            first,_ = self.context()
            self.assertIsNone(await self.service.resolve_for_transport(first,slot=0,language="en"))
            await asyncio.gather(*self.service.background_tasks.values())
            with self.assertRaisesRegex(ValueError,"project_job_unavailable"):
                await self.service.resolve_for_transport(first,slot=0,language="en")
            self.assertEqual(self.backend.offline_model._calls,0)
            self.bound(seq=2,utterance="reset preferences").request_project("Choose a feasible method")
            next_snapshot,_ = self.context(2)
            self.assertIsNone(await self.service.resolve_for_transport(next_snapshot,slot=0,language="en"))
            await asyncio.gather(*self.service.background_tasks.values())
            payload = await self.service.resolve_for_transport(next_snapshot,slot=0,language="en")
            self.assertEqual(self.backend.offline_model._calls,2)
            self.assertEqual(self.service.db.execute("SELECT state,count(*) FROM qualification_jobs GROUP BY state ORDER BY state").fetchall()[0][0],"complete")
            return payload
        validate_payload(asyncio.run(run()),capabilities=1022)
        with self.broker.connect() as db:
            self.assertEqual(db.execute("SELECT state,count(*) FROM npc_project_jobs GROUP BY state ORDER BY state").fetchall(),[("ready",1),("unavailable",1)])

    def test_actual_npc_sdk_tool_then_project_tcp_uses_original_role_and_player_input(self):
        from companion.npc_game_context import RecentNativeContextReader,parse_native_request
        from companion.settings import SettingsStore
        from companion.shared_npc import SharedNpcDialogue
        from game_agents.npc_personality import PersonalityCatalog
        from test_npc_game_context import fresh_wire, REQUEST, LAUNCH as NPC_LAUNCH
        from unittest.mock import patch
        from test_npc_project_tools import ToolModel
        # This case has a separate real HNC fixture launcher scope and real SDK
        # dialogue; only the provider is the deterministic local fixture.
        project_scope = NativeContextScope(session_id=NPC_LAUNCH+"-1-0",native_epoch=1)
        self.adapter.scope = project_scope
        self.backend = director_qualification_backend(build_sha256=BUILD,state_dir=self.root/"local-world-director",
            world_id="local-world",capability_mask=1022)
        self.addCleanup(self.backend.close)
        self.service.backend = self.backend
        self.backend.background_candidates = True
        reader = RecentNativeContextReader(self.root/"unused-context",self.root/"unused-history",
            build_sha256=BUILD,branch="isolated",launcher_session=NPC_LAUNCH,clock=lambda:100)
        async def run():
            model = ToolModel()
            # Exercise the compatible request tool carrying original player
            # constraints; the default fixture now offers a dedicated settings
            # correction tool for a standalone preference command.
            model._reply = [{"name":"request_project", "args":{"goal":"Investigate the field",
                "preferred_styles":["exploration"], "resource_limits":{}}, "id":"project-request"}]
            with patch("companion.shared_npc.fixture_model",lambda:model):
                provider = SharedNpcDialogue(self.root/"npc-runtime",personality_catalog=PersonalityCatalog.create(
                    self.root/"npc-catalog.json",world_id="local-world",seed=1), settings=SettingsStore(self.root/"settings.json"),
                    save_id="isolated",clock=lambda:100,game_context_reader=reader,
                    project_broker_factory=lambda:ProjectRequestBroker(self.broker.path,build_sha256=BUILD,branch="isolated",clock=lambda:100))
                await provider.ready()
            server = await asyncio.start_server(self.service.handle,"127.0.0.1",0)
            try:
                request,capture = parse_native_request(fresh_wire())
                answer = await provider(request,"less combat",game_capture=capture)
                self.assertIn("project",answer.lower())
                self.assertEqual(len(model._calls),1)
                with self.broker.connect() as db:
                    row = db.execute("SELECT body FROM npc_project_jobs").fetchone()
                    original = self.broker._record(row[0])
                self.assertEqual(original.player_utterance,"less combat")
                inbound,outbound = await asyncio.open_connection("127.0.0.1",server.sockets[0].getsockname()[1])
                try:
                    outbound.write(("HDY1|REQ|1|en|isolated|0|"+lab_wire().hex()+"\n").encode()); await outbound.drain()
                    reply = (await asyncio.wait_for(inbound.readline(),10)).decode().strip()
                    self.assertEqual(reply,"HDY1|UNAVAILABLE|1|planning_pending")
                    await asyncio.gather(*self.service.background_tasks.values())
                    outbound.write(("HDY1|REQ|2|en|isolated|0|"+lab_wire(seq=2).hex()+"\n").encode()); await outbound.drain()
                    reply = (await asyncio.wait_for(inbound.readline(),10)).decode().strip()
                finally:
                    outbound.close(); await outbound.wait_closed()
                self.assertTrue(reply.startswith("HDY1|PROGRAM|2|"),reply)
                payload = bytes.fromhex(reply.split("|")[4])
                with self.backend.producer._connect() as db:
                    produced = json.loads(db.execute("SELECT result FROM planner_requests").fetchone()[0])
                self.assertEqual(produced["npc_id"],original.npc_id)
                self.assertEqual(self.backend.offline_model._calls,2)
                self.assertEqual(len(model._calls),1)
                return payload
            finally:
                server.close(); await server.wait_closed(); await provider.close()
        validate_payload(asyncio.run(run()),capabilities=1022)


if __name__ == "__main__": unittest.main()
