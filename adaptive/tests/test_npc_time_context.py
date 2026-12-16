"""Real shared SDK context with simulated clocks, never an offline-world claim."""
from dataclasses import replace
import asyncio
import json
from pathlib import Path
import socket
import sqlite3
import struct
import tempfile
import unittest
from unittest.mock import patch

from companion.npc_game_context import RecentNativeContextReader, parse_native_request
from companion.npc_project_jobs import ProjectRequestBroker
from companion.npc_time_context import NpcTimeStore
from companion.settings import SettingsStore
from companion.shared_npc import SharedNpcDialogue
from game_agents.npc_personality import PersonalityCatalog
from game_agents.player_context import NativeGameObservation
from game_agents.quest_program_producer import PlannerIntent
from game_agents.trainer_context import TrainerGameContext, digest
from tests.test_npc_game_context import REQUEST, LAUNCH, fresh_wire
from tests.test_npc_project_tools import ToolModel
from tests.test_quest_program_service import BUILD


def native(root, now, sequence=1, npc=5, request_epoch=REQUEST.epoch, native_epoch=1, session=REQUEST.session, **provenance):
    reader = RecentNativeContextReader(root/'contexts', root/'history', build_sha256=BUILD,
        branch='isolated', launcher_session=LAUNCH, clock=lambda: now)
    wire = fresh_wire(request=replace(REQUEST, request=sequence, npc=npc, epoch=request_epoch, session=session))
    if native_epoch != 1:
        fields = wire.rstrip(b'\n').split(b'|')
        for position, offset in ((8, 40), (9, 24), (10, 16)):
            raw = bytearray.fromhex(fields[position].decode())
            struct.pack_into('<I', raw, offset, native_epoch)
            fields[position] = raw.hex().encode()
        wire = b'|'.join(fields)+b'\n'
    request, capture = parse_native_request(wire)
    observation = reader.fresh(request, capture)
    if provenance:
        # Synthetic history is omitted when changing the scope under test.
        context = TrainerGameContext.model_validate(observation.context.model_copy(update={
            'provenance': observation.context.provenance.model_copy(update=provenance), 'recent_events': ()}))
        observation = NativeGameObservation.model_validate(observation.model_dump() | {
            'context': context, 'context_sha256': digest(context.local_record())})
    return observation


class ContactStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.path = self.root/'contacts.sqlite'
        self.store = NpcTimeStore(self.path)

    def observe(self, at, sequence=1, npc='mira', **scope):
        return self.store.observe(native(self.root, at, sequence, **scope), npc_id=npc, now=at)

    def test_days_weeks_restart_and_world_vs_individual_contact(self):
        first = self.observe(100)
        self.assertEqual(first.status, 'first_contact'); self.assertIsNone(first.seconds_since_npc_contact)
        self.store = NpcTimeStore(self.path)
        day = self.observe(100+7*86400, 2)
        self.assertEqual(day.seconds_since_npc_contact, 7*86400)
        other = self.observe(101+7*86400, 3, npc='ada')
        self.assertEqual(other.status, 'first_contact'); self.assertEqual(other.seconds_since_world_contact, 1)
        weeks = self.observe(100+28*86400, 4)
        self.assertEqual(weeks.seconds_since_npc_contact, 21*86400)
        self.assertEqual(weeks.seconds_since_world_contact, 21*86400-1)
        self.assertEqual(weeks.unavailable, ('native_rtc','played_time','offline_activity','dialogue_delivery'))

    def test_clock_rollback_keeps_high_water_and_unknown_interval(self):
        self.observe(100)
        backwards = self.observe(90, 2)
        self.assertEqual(backwards.status, 'clock_rollback')
        self.assertIsNone(backwards.seconds_since_npc_contact)
        self.assertIsNone(backwards.seconds_since_world_contact)
        self.assertEqual(self.observe(95, 3).status, 'clock_rollback')
        self.assertEqual(self.observe(110, 4).seconds_since_npc_contact, 10)

    def test_scope_isolation_world_trainer_store_branch_and_npc_projection(self):
        self.observe(100)
        for field, value in (('world_id','other-world'), ('player_id','other-player'),
                             ('save_history_id','native-'+'b'*32), ('branch_id','other-branch')):
            with self.subTest(field=field):
                result = self.observe(200, 2, **{field:value})
                self.assertEqual(result.status, 'first_contact')
        context = native(self.root, 300, 3).context
        result = self.observe(300, 3)
        context = TrainerGameContext.model_validate(context.model_copy(update={'npc_time':result}))
        self.assertEqual(context.project(npc_id='mira')['npc_time']['seconds_since_npc_contact'], 200)
        self.assertIsNone(context.project(npc_id='ada')['npc_time'])

    def test_duplicate_request_survives_restart_and_does_not_move_last_seen(self):
        first = self.observe(100)
        self.store = NpcTimeStore(self.path)
        self.assertEqual(self.observe(200), first)
        self.assertEqual(self.observe(300, 2).seconds_since_npc_contact, 200)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM contact_receipts').fetchone()[0], 2)
        changed = native(self.root, 300, 2).model_copy(update={'native_capture_sha256':'f'*64})
        with self.assertRaisesRegex(ValueError, 'contact_replay_conflict'):
            self.store.observe(changed, npc_id='mira', now=300)

    def test_unavailable_historical_stale_and_older_requests_cannot_create_contacts(self):
        observation = native(self.root, 100)
        historical = observation.model_copy(update={'kind':'recent_native_observation'})
        with self.assertRaisesRegex(ValueError, 'contact_fresh_native_required'):
            self.store.observe(historical, npc_id='mira', now=100)
        with self.assertRaisesRegex(ValueError, 'contact_fresh_time_required'):
            self.store.observe(observation, npc_id='mira', now=131)
        self.observe(140, 3)
        with self.assertRaisesRegex(ValueError, 'contact_stale_request'):
            self.observe(141, 2)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM contact_receipts').fetchone()[0], 1)

    def test_saved_generation_rollback_is_not_offline_activity_or_new_scope(self):
        self.observe(100, save_generation=20)
        result = self.observe(100+86400, 2, save_generation=10)
        self.assertEqual(result.seconds_since_npc_contact, 86400)
        self.assertIn('offline_activity', result.unavailable)
        self.assertIn('played_time', result.unavailable)

    def test_missing_time_keeps_legacy_context_and_intent_serialization(self):
        self.assertNotIn('npc_time', native(self.root,100).context.local_record())
        self.assertNotIn('npc_time', PlannerIntent().model_dump(mode='json'))

    def test_native_epoch_advance_after_continue_preserves_contact_and_rejects_old_epoch(self):
        self.observe(100)
        next_epoch = native(self.root, 200, 2, native_epoch=2)
        result = self.store.observe(next_epoch, npc_id='mira', now=200)
        self.assertEqual(result.seconds_since_npc_contact, 100)
        self.assertTrue(result.native_epoch_changed)
        self.assertEqual(self.store.observe(next_epoch, npc_id='mira', now=200), result)
        with self.assertRaisesRegex(ValueError, 'contact_stale_request'):
            self.observe(210)  # Even a retained receipt cannot restore the older native epoch.
        with self.assertRaisesRegex(ValueError, 'contact_stale_request'):
            self.observe(210, 3)
        # GBA epoch changes use a new transport generation, as bridge.lua does.
        newer = native(self.root, 300, 1, native_epoch=3, request_epoch=REQUEST.epoch+1)
        with self.assertRaisesRegex(ValueError, 'contact_stale_request'):
            self.store.observe(newer, npc_id='mira', now=300)
        newer = native(self.root, 300, 1, native_epoch=3, request_epoch=REQUEST.epoch+1,
            session=REQUEST.session.rsplit('-',1)[0]+'-2')
        advanced = self.store.observe(newer, npc_id='mira', now=300)
        self.assertEqual(advanced.seconds_since_npc_contact, 100)
        self.assertFalse(advanced.native_epoch_changed)  # New session has no native epoch baseline.

    def test_generation_high_water_survives_restart_without_poisoning_current_session(self):
        base = REQUEST.session.rsplit('-',1)[0]
        self.observe(100, session=base+'-3')
        with sqlite3.connect(self.path) as db:
            # Exercise upgrade from the prior journal format, not a reset.
            db.execute('DROP TABLE contact_generations')
        self.store = NpcTimeStore(self.path)
        for session in (base+'-2', base+'-03'):
            with self.subTest(session=session), self.assertRaisesRegex(ValueError, 'contact_stale_request'):
                self.observe(200, session=session)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM contact_receipts').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT world_utc,session FROM contact_heads').fetchone(), (100,base+'-3'))
        self.assertEqual(self.observe(300,2,session=base+'-3').seconds_since_npc_contact, 200)
        self.assertEqual(self.observe(400,session=base+'-4').seconds_since_npc_contact, 100)
        # A known retired base cannot seize the current head with a new suffix.
        newer_base = LAUNCH+'c'*16
        self.observe(500,session=newer_base+'-1')
        with self.assertRaisesRegex(ValueError, 'contact_stale_request'):
            self.observe(600,session=base+'-5')
        self.assertEqual(self.observe(700,2,session=newer_base+'-1').seconds_since_npc_contact, 200)


class ContactSdkTests(unittest.IsolatedAsyncioTestCase):
    async def test_delayed_unseen_generation_cannot_poison_real_sdk_contact_state(self):
        from companion.npc_worker import NpcWorkerError
        with tempfile.TemporaryDirectory() as temp, patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden')):
            root=Path(temp); now=[100]; model=ToolModel()
            reader=RecentNativeContextReader(root/'contexts',root/'history',build_sha256=BUILD,
                branch='isolated',launcher_session=LAUNCH,clock=lambda:now[0])
            with patch('companion.shared_npc.fixture_model',lambda:model):
                provider=SharedNpcDialogue(root/'runtime',personality_catalog=PersonalityCatalog.create(root/'catalog.json',
                    world_id='local-world',seed=1),settings=SettingsStore(root/'settings.json'),save_id='isolated',
                    clock=lambda:now[0],game_context_reader=reader)
                await provider.ready()
            base=REQUEST.session.rsplit('-',1)[0]
            async def invoke(generation,sequence=1,epoch=REQUEST.epoch):
                request,capture=parse_native_request(fresh_wire(request=replace(REQUEST,npc=5,
                    session=f'{base}-{generation}',request=sequence,epoch=epoch)))
                return await provider(request,game_capture=capture)
            def rows():
                with sqlite3.connect(root/'runtime/npc-contacts.sqlite3') as db:
                    return {table:db.execute('SELECT * FROM '+table+' ORDER BY rowid').fetchall()
                        for table in ('contact_heads','contact_npcs','contact_sessions','contact_receipts','contact_generations')}
            try:
                await invoke(3)
                before=rows(); now[0]=200
                with self.assertRaises(NpcWorkerError): await invoke(2)
                self.assertEqual(rows(),before); self.assertEqual(len(model._calls),1)
                with self.assertRaises(NpcWorkerError): await invoke(3,2,epoch=REQUEST.epoch+1)
                self.assertEqual(rows(),before); self.assertEqual(len(model._calls),1)
                now[0]=300
                await invoke(3,2)
                now[0]=400
                await invoke(4)
                self.assertEqual(len(model._calls),3)
                packet=json.loads(model._calls[-1][0][-1].content[0]['text'])
                self.assertEqual(packet['trainer_game_observation']['context']['npc_time']['seconds_since_npc_contact'],100)
            finally:
                await provider.close()

    async def test_actual_sdk_reunion_broker_restart_and_quest_intent_receive_same_receipt(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(socket.socket, 'connect', side_effect=AssertionError('network forbidden')):
            root = Path(temp); now = [100]
            catalog = PersonalityCatalog.create(root/'catalog.json', world_id='local-world', seed=1)
            model = ToolModel()
            model._reply = [{'name':'request_project', 'args':{'goal':'Reassess a useful field investigation.'},'id':'idea'}]
            reader = RecentNativeContextReader(root/'contexts',root/'history',build_sha256=BUILD,
                branch='isolated',launcher_session=LAUNCH,clock=lambda:now[0])
            def broker():
                return ProjectRequestBroker(root/'jobs.sqlite',build_sha256=BUILD,branch='isolated',clock=lambda:now[0])
            async def start():
                with patch('companion.shared_npc.fixture_model',lambda:model):
                    provider = SharedNpcDialogue(root/'runtime',personality_catalog=catalog,settings=SettingsStore(root/'settings.json'),
                        save_id='isolated',clock=lambda:now[0],game_context_reader=reader,project_broker_factory=broker)
                    await provider.ready()
                    return provider
            provider = await start()
            async def request(sequence):
                req, cap = parse_native_request(fresh_wire(request=replace(REQUEST,request=sequence,npc=5)))
                return await provider(req,game_capture=cap)
            try:
                await request(1)
                self.assertEqual(json.loads(model._calls[0][0][-1].content[0]['text'])['trainer_game_observation']['context']['npc_time']['status'], 'first_contact')
                await request(1)
                self.assertEqual(len(model._calls), 1)
            finally:
                await provider.close()
            now[0] += 14*86400
            provider = await start()
            try:
                await request(2)
                payload = json.loads(model._calls[-1][0][-1].content[0]['text'])
                contact = payload['trainer_game_observation']['context']['npc_time']
                self.assertEqual(contact['seconds_since_npc_contact'], 14*86400)
                self.assertEqual(len(model._calls), 2)
                with sqlite3.connect(root/'jobs.sqlite') as db:
                    body = db.execute('SELECT body FROM npc_project_jobs ORDER BY rowid DESC LIMIT 1').fetchone()[0]
                stored = ProjectRequestBroker._record(body)
                intent = stored.planner_intent(PlannerIntent())
                self.assertEqual(intent.npc_time.model_dump(mode='json'), contact)
                self.assertEqual(intent.resource_limits, {})
                self.assertFalse(stored.avoid_combat)
                # Real SDK planner dossier, with current resources independent
                # of the historical NPC request's contact timing.
                from langchain_core.messages import HumanMessage
                from game_agents.quest_program import fixture_registry
                from game_agents.quest_program_producer import DeepAgentQuestProducer, ProjectionRules
                from tests.test_quest_program_producer import OfflinePlanner, trainer
                registry = fixture_registry(); planner_model = OfflinePlanner()
                producer = DeepAgentQuestProducer(root/'planner.sqlite',chat_model=planner_model,
                    model_id=planner_model.model_name,personality_catalog=PersonalityCatalog.create(
                        root/'planner-catalog.json',world_id='fixture',seed=1))
                await asyncio.to_thread(producer.produce,'return-project',trainer(registry),registry,
                    ProjectionRules(item_resources={'medium':13}),npc_id='mira',intent=intent)
                dossier = json.loads(next(m.content for m in planner_model._calls[-1][0] if isinstance(m,HumanMessage)))
                self.assertEqual(dossier['intent']['npc_time'], contact)
                self.assertEqual(dossier['gameplay_authority'], 'none')
            finally:
                await provider.close()

    async def test_missing_native_contact_remains_unknown_and_never_seeds_time(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = ToolModel()
            with patch('companion.shared_npc.fixture_model',lambda:model):
                provider = SharedNpcDialogue(root/'runtime',personality_catalog=PersonalityCatalog.create(root/'catalog.json',
                    world_id='local-world',seed=1),settings=SettingsStore(root/'settings.json'),save_id='isolated',clock=lambda:100)
                await provider.ready()
            try:
                await provider(REQUEST)
                payload = json.loads(model._calls[0][0][-1].content[0]['text'])
                self.assertNotIn('trainer_game_observation', payload)
                with sqlite3.connect(root/'runtime/npc-contacts.sqlite3') as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM contact_receipts').fetchone()[0], 0)
            finally:
                await provider.close()
