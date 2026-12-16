"""Launch isolated fixture qualification; generated programs remain unreleased.

The native build, seed, ordinary save and host store are pinned per run. No
credential lookup, provider or user configuration is selected by this command.
"""
from __future__ import annotations
import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def project_bootstrap(manifest,port,branch,session,segmented=False):
    """Validate optional project channels before starting any owned process."""
    from companion.project_launch import bootstrap_text,project_config
    symbols=manifest['symbols']
    if 'gHelixDynamicHistoryDescriptor' in symbols:
        configs=project_config(manifest,port=port,branch=branch,session=session,segmented=segmented)
        if manifest.get('helix_dynamic_capabilities',510) & (1 << 9):
            supplement=configs[2]
            if supplement is None or not all(key in supplement for key in ('jev','jev_descriptor','replay','replay_descriptor')):
                raise ValueError('Training qualification requires exact public Jev and replay descriptors')
            if configs[3] is None:
                raise ValueError('Training qualification requires the successor bridge')
        return bootstrap_text(ROOT,configs)
    if segmented:raise ValueError("Segmented qualification requires new history and successor descriptors")
    # Retained candidate03/04 did not retain the history descriptor. Their
    # original HDY-only qualification remains reproducible, without implying
    # that newer context or successor channels were available in those builds.
    if manifest.get('helix_dynamic_capabilities',510)!=510 or any(name in symbols for name in
            ('gHelixTrainerExtras','gHelixSuccessorMailbox')):
        raise ValueError('Supplemental qualification channels require the history descriptor')
    config={'mailbox':symbols['gHelixDynamicMailbox'],'snapshot':symbols['gHelixTrainerSnapshot'],
        'descriptor':symbols['gHelixDynamicDescriptor'],'rom_crc32':manifest['rom_crc32'],
        'branch':branch,'port':port,'capability_mask':510}
    return ('QUEST_PROGRAM_CONFIG={'+','.join(k+'='+json.dumps(v) for k,v in config.items())+'}\n'
        +'dofile('+json.dumps(str(ROOT/'bridge/quest_program.lua'))+')\n')


def npc_fixture_setup(directory,manifest,branch,launcher_session,port,project_jobs=False):
    """Build explicit fixture-only launch inputs; no process or provider call."""
    from companion.project_launch import npc_context_bootstrap
    from game_agents.npc_personality import PersonalityCatalog
    fresh=npc_context_bootstrap(ROOT,manifest)
    if not fresh:raise ValueError('NPC fixture qualification requires the dedicated fresh native context descriptor')
    catalog=directory/'npc-personalities.json'
    PersonalityCatalog.create(catalog,world_id='local-world',seed=20260922)
    symbols=manifest['symbols']
    config=dict(mailbox=symbols['gAiBridgeMailbox'],port=port,session=launcher_session,rom_crc32=manifest['rom_crc32'])
    if 'gAiBridgeConversationActive' in symbols:config['conversation_active']=symbols['gAiBridgeConversationActive']
    lua=fresh+'BRIDGE_CONFIG={'+','.join(k+'='+json.dumps(v) for k,v in config.items())+'}\n'
    lua+='dofile('+json.dumps(str(ROOT/'bridge/bridge.lua'))+')\n'
    command=[sys.executable,'-m','companion','--mode','fixture','--npc-runtime','shared','--npc-personalities',str(catalog),
        '--port',str(port),'--settings',str(directory/'settings.json'),'--save-id',branch,
        '--memory-db',str(directory/'memory.sqlite3'),'--log',str(directory/'companion.jsonl'),
        '--npc-context-store',str(directory/'programs.contexts.sqlite'),'--npc-context-programs',str(directory/'programs.sqlite3'),'--npc-context-history',str(directory/'programs.history.sqlite'),
        '--npc-context-build',manifest['rom_sha256'],'--npc-context-branch',branch,'--npc-context-session',launcher_session]
    if project_jobs: command.extend(['--npc-project-store',str(directory/'programs.npc-projects.sqlite')])
    return command,lua


def prepare(build,seed,port,sdk_fixture=False,director=False,npc_fixture=False,npc_port=8765,segmented=False):
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',port))
    build=build.resolve();seed=seed.resolve()
    manifest=json.loads((build/'build.json').read_bytes())
    if not manifest.get('personalized_gameplay',{}).get('fixture_candidate'):
        raise ValueError('Explicit personalized candidate required')
    rom=(build/'pokeemerald.gba').read_bytes()
    if sha256(rom).hexdigest()!=manifest['rom_sha256'] or sha256((build/'pokeemerald.elf').read_bytes()).hexdigest()!=manifest['elf_sha256']:
        raise ValueError('Compiled identity changed')
    symbols=manifest['symbols']
    if npc_fixture:
        from companion.project_launch import npc_context_config
        if npc_context_config(manifest) is None:raise ValueError('NPC fixture qualification requires fresh native context')
        if not 1024<=npc_port<=65535 or npc_port==port:raise ValueError('NPC fixture needs a distinct valid port')
        with socket.socket() as probe:probe.bind(('127.0.0.1',npc_port))
    import struct
    offset=symbols['gHelixDynamicDescriptor']-0x08000000
    capabilities=manifest.get('helix_dynamic_capabilities',510)
    if struct.unpack_from('<12I',rom,offset)!=(1,2408,2912,24,2384,capabilities,15568,256,2,32,1536,600):
        raise ValueError('Unknown dynamic ABI')
    branch=uuid.uuid4().hex
    launcher_session=uuid.uuid4().hex
    project_lua=project_bootstrap(manifest,port,branch,launcher_session,segmented=segmented)
    seed_hash=sha256(seed.read_bytes()).hexdigest()
    result=subprocess.check_output([sys.executable,str(ROOT/'scripts/prepare-jev-e2e.py'),
        '--build-dir',str(build),'--seed',str(seed),'--record-replay'],text=True)
    match=re.search(r'^E2E_DIR=(.+)$',result,re.M)
    if not match: raise ValueError('Isolated launcher did not return a run')
    directory=Path(match[1])
    # Reuse the exact-build Jev observer and replay recorder, while qualification
    # keeps coach/forecast/exercise transports absent and player input native.
    observer_spec=importlib.util.spec_from_file_location('personalized_training_observer',ROOT/'scripts/run-helix-training-e2e.py')
    observer_module=importlib.util.module_from_spec(observer_spec);observer_spec.loader.exec_module(observer_module)
    observer_module.prepare(directory)
    bootstrap=directory/'bridge-bootstrap.lua'
    with bootstrap.open('a') as stream:
        stream.write('\n'+project_lua)
    command=[sys.executable,'-m','companion.quest_program_service','--candidate-build',str(build/'build.json'),
        '--director-qualification' if director else '--sdk-fixture-qualification' if sdk_fixture else '--fixture-qualification',
        '--store',str(directory/'programs.sqlite3'),'--port',str(port)]
    if segmented:command.append("--segmented-projects")
    if npc_fixture and director:
        command.extend(['--npc-project-store',str(directory/'programs.npc-projects.sqlite'),'--npc-project-branch',branch])
    with (directory/'program-service.log').open('a') as stream:
        process=subprocess.Popen(command,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=stream,start_new_session=True)
    spec=importlib.util.spec_from_file_location('personalized_launch',ROOT/'scripts/play-hack.py')
    launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)
    session=directory/'run.json'
    record=json.loads(session.read_text())
    record['processes']['program_service']=launcher.record_process(process,'fixture program qualification')
    session.write_text(json.dumps(record,indent=2)+'\n')
    try:
        deadline=time.monotonic()+30
        while True:
            if process.poll() is not None:
                raise RuntimeError('Program service failed; inspect program-service.log')
            try:
                with socket.create_connection(('127.0.0.1',port),timeout=.1):
                    break
            except OSError:
                if time.monotonic()>=deadline:
                    raise RuntimeError('Program service did not become ready')
                time.sleep(.05)
        if npc_fixture:
            npc_command,npc_lua=npc_fixture_setup(directory,manifest,branch,launcher_session,npc_port,project_jobs=director)
            with bootstrap.open('a') as stream:stream.write('\n'+npc_lua)
            with (directory/'companion-console.log').open('a') as stream:
                npc_process=subprocess.Popen(npc_command,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=stream,start_new_session=True)
            record['processes']['companion']=launcher.record_process(npc_process,'shared NPC fixture')
            record.update(native_offline=False,runtime='shared-npc-with-local-projects',orchestration='deepagents-shared',
                          npc_fixture=True,session=launcher_session,save_id=branch)
            session.write_text(json.dumps(record,indent=2)+'\n')
            deadline=time.monotonic()+30
            while True:
                if npc_process.poll() is not None:raise RuntimeError('NPC fixture failed; inspect companion-console.log')
                try:
                    with socket.create_connection(('127.0.0.1',npc_port),timeout=.1):break
                except OSError:
                    if time.monotonic()>=deadline:raise RuntimeError('NPC fixture did not become ready')
                    time.sleep(.05)
    except BaseException:
        launcher.stop_owned(record)
        raise
    (directory/'personalized.json').write_text(json.dumps({'schema':1,'build_sha256':manifest['rom_sha256'],
        'seed':str(seed),'seed_sha256':seed_hash,'branch':branch,
        'mode':'director_qualification' if director else 'sdk_fixture_qualification' if sdk_fixture else 'fixture_qualification',
        'director':director,'segmented':segmented,'npc_fixture':npc_fixture,'native_release':False,'live_calls':0,'bootstrap':str(bootstrap)},indent=2)+'\n')
    from personalized_e2e_observer import prepare as prepare_observer
    prepare_observer(directory)
    print(result,end='')
    print('PROJECT_BOOTSTRAP='+str(bootstrap))
    return directory


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-dir',type=Path,required=True)
    parser.add_argument('--seed',type=Path,required=True)
    parser.add_argument('--port',type=int,default=8770)
    parser.add_argument('--sdk-fixture-qualification',action='store_true',help='Use the real Deep Agents SDK with an offline fake model')
    parser.add_argument('--director-qualification',action='store_true',help='Exercise renewable multi-offer programs and negotiated successors')
    parser.add_argument("--segmented-projects",action="store_true",help="Exercise SDK-produced finite QPG2 episodes with native next-segment consent")
    parser.add_argument('--npc-fixture',action='store_true',help='Explicit shared NPC fixture with fresh native context, alongside project host')
    parser.add_argument('--npc-port',type=int,default=8765)
    args=parser.parse_args()
    if not 1024<=args.port<=65535: parser.error('Invalid port')
    prepare(args.build_dir,args.seed,args.port,args.sdk_fixture_qualification,args.director_qualification,args.npc_fixture,args.npc_port,args.segmented_projects)
