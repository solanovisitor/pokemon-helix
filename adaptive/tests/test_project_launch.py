"""Normal launcher project opt-in: pinned descriptors and durable directory scope."""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock,patch
from companion.project_launch import DYNAMIC,HISTORY,SUCCESSOR,project_config,persistent_project_branch,bootstrap_text
from companion.trainer_supplement import EXTRAS_DESCRIPTOR
import importlib.util
SCRIPTS=Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
_spec=importlib.util.spec_from_file_location('planner_live_play_hack',Path(__file__).resolve().parents[1]/'scripts/play-hack.py')
play_hack=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(play_hack)
from tests.planner_live_fixtures import config

ROOT=Path(__file__).resolve().parents[1]


def build(root):
    artifacts=root/'build';artifacts.mkdir()
    rom=bytearray(2048)
    for offset,values in ((64,DYNAMIC),(128,HISTORY),(256,EXTRAS_DESCRIPTOR),(320,SUCCESSOR)):
        struct.pack_into('<'+str(len(values))+'I',rom,offset,*values)
    entries={}
    for name,data in (('pokeemerald.gba',bytes(rom)),('pokeemerald.elf',b'fixture-elf')):
        path=artifacts/name;path.write_bytes(data);entries[name]={'path':str(path),'sha256':sha256(data).hexdigest()}
    symbols={'gAiBridgeMailbox':0x02000100,'gSaveBlock1Ptr':0x02000200,'gHelixDynamicMailbox':0x02001000,
        'gHelixTrainerSnapshot':0x02003000,'gHelixDynamicDescriptor':0x08000040,
        'gHelixDynamicHistoryMailbox':0x02005000,'gHelixDynamicEventRing':0x02006000,'gHelixDynamicHistoryDescriptor':0x08000080,
        'gHelixTrainerExtras':0x02007000,'gHelixTrainerExtrasDescriptor':0x08000100,
        'gHelixSuccessorMailbox':0x02007800,'gHelixSuccessorDescriptor':0x08000140}
    manifest={'exit_code':0,'artifacts':entries,'rom_sha256':entries['pokeemerald.gba']['sha256'],'rom_crc32':'00000000',
        'symbols':symbols,'personalized_gameplay':{'fixture_candidate':True}}
    (artifacts/'build.json').write_text(json.dumps(manifest));return artifacts,manifest


class ProjectLaunchTests(unittest.TestCase):
    def test_context_descriptors_and_exact_rom_are_required(self):
        with tempfile.TemporaryDirectory() as temp:
            artifacts,manifest=build(Path(temp))
            config=project_config(manifest,port=8770,branch='a'*32,session='b'*32)
            script=bootstrap_text(ROOT,config)
            self.assertLess(script.index('dynamic_history.lua'),script.index('quest_program.lua'))
            self.assertIn('trainer_supplement.lua',script)
            self.assertIn('quest_successor.lua',script)
            altered=dict(manifest);altered['rom_sha256']='0'*64
            with self.assertRaisesRegex(ValueError,'ROM identity'):project_config(altered,port=8770,branch='a'*32,session='b'*32)
            altered=dict(manifest);altered['personalized_gameplay']={}
            with self.assertRaisesRegex(ValueError,'candidate'):project_config(altered,port=8770,branch='a'*32,session='b'*32)
    def test_branch_persists_and_refuses_copied_or_changed_build_before_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);branch=persistent_project_branch(root,'a'*64)
            self.assertEqual(branch,persistent_project_branch(root,'a'*64))
            with self.assertRaisesRegex(ValueError,'another build'):persistent_project_branch(root,'b'*64)
            copied=root/'copied';copied.mkdir();(copied/'dynamic-projects.json').write_bytes((root/'dynamic-projects.json').read_bytes())
            with self.assertRaisesRegex(ValueError,'another build'):persistent_project_branch(copied,'a'*64)
    def test_normal_start_wires_optional_service_and_reuses_store_with_no_gba1_host(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);artifacts,manifest=build(root)
            app=root/'fake.app';exe=app/'Contents/MacOS/mGBA';exe.parent.mkdir(parents=True);exe.touch()
            args=argparse.Namespace(play_dir=root/'play',build_dir=artifacts,mode='fixture',model=None,port=8765,
                save_seed=None,native_offline=True,dynamic_projects='sdk-fixture',project_port=8770)
            process=MagicMock();process.poll.return_value=None
            metadata=[]
            for _ in range(2):
                output=io.StringIO()
                with patch.dict(play_hack.os.environ,{'MGBA_APP':str(app)}),patch.object(play_hack,'companion_python',return_value=Path(sys.executable)),\
                    patch.object(play_hack,'record_process',return_value={'pid':1,'identity':'owned-fixture'}),patch.object(play_hack,'same_process',return_value=False),\
                    patch.object(play_hack.socket,'socket'),patch.object(play_hack.socket,'create_connection'),\
                    patch.object(play_hack.subprocess,'Popen',return_value=process) as launch,patch.object(play_hack.time,'sleep'),redirect_stdout(output):
                    play_hack.start(args)
                commands=[entry.args[0] for entry in launch.call_args_list]
                self.assertEqual(len(commands),2)
                self.assertIn('companion.quest_program_service',commands[0])
                self.assertIn('--director-qualification',commands[0])
                self.assertNotIn('No companion service or bridge is running',output.getvalue())
                metadata.append(json.loads((args.play_dir/'run.json').read_text()))
            self.assertEqual(metadata[0]['dynamic_projects'],metadata[1]['dynamic_projects'])
            self.assertNotEqual(metadata[0]['session'],metadata[1]['session'])
            self.assertEqual(set(metadata[1]['processes']),{'program_service','emulator'})
            self.assertEqual(metadata[1]['runtime'],'native-with-local-projects')
            self.assertIn('QUEST_PROGRAM_CONFIG',(args.play_dir/'bridge-bootstrap.lua').read_text())
    def test_actual_cli_advertises_explicit_project_modes(self):
        result=subprocess.run([sys.executable,str(ROOT/'scripts/play-hack.py'),'--help'],capture_output=True,text=True,check=True)
        self.assertIn('--dynamic-projects {fixture,sdk-fixture,live-qualification}',result.stdout)
        self.assertIn('--project-port',result.stdout)
        self.assertIn('--project-model',result.stdout)
        self.assertIn('--project-max-attempts',result.stdout)
        self.assertIn('--npc-live-config',result.stdout)

    def test_shared_live_normal_launcher_forwards_price_envelope_without_launching_real_processes(self):
        from dataclasses import asdict
        from companion.npc_live import NpcLiveConfig
        from companion.settings import SettingsStore
        from game_agents.npc_personality import PersonalityCatalog
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);artifacts,manifest=build(root)
            app=root/'fake.app';exe=app/'Contents/MacOS/mGBA';exe.parent.mkdir(parents=True);exe.touch()
            catalog=root/'catalog.json';PersonalityCatalog.create(catalog,world_id='local-world',seed=1)
            config=root/'live.json';config.write_text(json.dumps(asdict(NpcLiveConfig('test','explicit/model','test-provider',32768,'1','2',2,'0.1'))))
            settings=root/'settings.json';SettingsStore(settings).update({'connectivity':'ask'},expected_revision=0)
            args=argparse.Namespace(play_dir=root/'play',build_dir=artifacts,mode='openrouter',model='explicit/model',port=8765,
                save_seed=None,native_offline=False,dynamic_projects='sdk-fixture',project_port=8770,
                npc_runtime='shared',npc_personalities=catalog,npc_live_config=config,settings=settings)
            process=MagicMock();process.poll.return_value=None
            with patch.dict(play_hack.os.environ,{'MGBA_APP':str(app),'OPENROUTER_API_KEY':'injected-launch-test-key'}),patch.object(play_hack,'companion_python',return_value=Path(sys.executable)),\
                patch.object(play_hack,'record_process',return_value={'pid':1,'identity':'fixture'}),\
                patch.object(play_hack.socket,'socket'),patch.object(play_hack.socket,'create_connection'),\
                patch.object(play_hack.subprocess,'Popen',return_value=process) as launch,patch.object(play_hack.time,'sleep'),redirect_stdout(io.StringIO()):
                play_hack.start(args)
            commands=[entry.args[0] for entry in launch.call_args_list]
            command=next(row for row in commands if 'companion' in row)
            self.assertEqual(command[command.index('--npc-live-config')+1],str(config.resolve()))
            self.assertIn('--npc-context-build',command);self.assertIn('--npc-project-store',command)
            self.assertEqual(json.loads((args.play_dir/'run.json').read_text())['model'],'explicit/model')
    def test_live_qualification_requires_explicit_valid_budget_before_launch(self):
        for model,budget in ((None,1),('provider/model',None),('provider/model',0),('provider/model',True),('provider/model',1025)):
            args=argparse.Namespace(play_dir=Path('/missing'),dynamic_projects='live-qualification',
                project_model=model,project_max_attempts=budget)
            with self.subTest(model=model,budget=budget),self.assertRaisesRegex(ValueError,'explicit'):
                play_hack.start(args)
    def test_normal_live_qualification_forwards_explicit_model_and_persistent_cap(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);artifacts,manifest=build(root)
            app=root/'fake.app';exe=app/'Contents/MacOS/mGBA';exe.parent.mkdir(parents=True);exe.touch()
            args=argparse.Namespace(play_dir=root/'play',build_dir=artifacts,mode='fixture',model=None,port=8765,
                save_seed=None,native_offline=True,dynamic_projects='live-qualification',project_port=8770,
                project_model='explicit/model',project_max_attempts=3, project_live_config=root/'project-live.json',
                settings=root/'settings.json')
            from companion.settings import SettingsStore
            from dataclasses import asdict
            SettingsStore(args.settings).update({'connectivity':'ask'},expected_revision=0)
            args.project_live_config.write_text(json.dumps(asdict(config(model='explicit/model'))))
            process=MagicMock();process.poll.return_value=None
            with patch.dict(play_hack.os.environ,{'MGBA_APP':str(app),'OPENROUTER_API_KEY':'injected-launch-key'}),patch.object(play_hack,'companion_python',return_value=Path(sys.executable)),\
                patch.object(play_hack,'record_process',return_value={'pid':1,'identity':'fixture'}),\
                patch.object(play_hack.socket,'socket'),patch.object(play_hack.socket,'create_connection'),\
                patch.object(play_hack.subprocess,'Popen',return_value=process) as launch,patch.object(play_hack.time,'sleep'),redirect_stdout(io.StringIO()):
                play_hack.start(args)
            command=launch.call_args_list[0].args[0]
            self.assertIn('--live-director-qualification',command)
            self.assertEqual(command[command.index('--model')+1],'explicit/model')
            self.assertEqual(command[command.index('--max-external-attempts')+1],'3')
            self.assertEqual(command[command.index('--live-config')+1],str(args.project_live_config.resolve()))
            self.assertEqual(command[command.index('--settings')+1],str(args.settings.resolve()))
            record=json.loads((args.play_dir/'run.json').read_text())['dynamic_projects']
            self.assertTrue(record['paid_provider']);self.assertFalse(record['native_release'])


if __name__=='__main__':unittest.main()
