"""Pinned optional project service setup for the normal local play launcher."""
from pathlib import Path
import json
import re
import struct
import uuid
from companion.trainer_supplement import verify_extras_descriptor

DYNAMIC=(1,2408,2912,24,2384,510,15568,256,2,32,1536,600)
HISTORY=(1,256,1088,64,16,64,112,116,12,52,0x31524848,0x31524548,48,64,80,1)
HISTORY_V2=(2,256,1088,64,16,64,112,256,12,52,0x31524848,0x31524548,48,64,80,4)
HISTORY_V3=(3,256,1088,64,16,64,112,256,12,52,0x31524848,0x31524548,48,64,80,5)
SUCCESSOR_V2=(2,128,2384,2912,24,12,15568,256,2,32,0x31534e48,600,112,5,4,2)
SUCCESSOR=(1,128,2384,2912,24,12,15568,256,2,32,0x31534e48,600,112,4,3,1)


def project_config(manifest,*,port,branch,session,segmented=False):
    if type(segmented) is not bool:raise ValueError("Segmented project selection must be explicit boolean")
    if not manifest.get('personalized_gameplay',{}).get('fixture_candidate'):
        raise ValueError('Dynamic projects require an explicit personalized candidate build')
    symbols=manifest['symbols'];rom=Path(manifest['artifacts']['pokeemerald.gba']['path']).read_bytes()
    capability_mask=manifest.get('helix_dynamic_capabilities',510)
    if type(capability_mask) is not int or capability_mask not in (510,1022,7166):
        raise ValueError('Unsupported dynamic capability mask')
    dynamic_descriptor=list(DYNAMIC);dynamic_descriptor[5]=capability_mask
    from hashlib import sha256
    if sha256(rom).hexdigest()!=manifest['rom_sha256']:
        raise ValueError('Dynamic project ROM identity differs')
    def address(name,size,rom_address=False,iwram=False):
        value=symbols.get(name);low,high=(0x08000000,0x0a000000) if rom_address else (0x02000000,0x02040000)
        if type(value) is not int or value%4 or not (low<=value<=high-size or iwram and 0x03000000<=value<=0x03008000-size):
            raise ValueError('Dynamic project symbol missing or invalid: '+name)
        return value
    def descriptor(name,expected):
        value=address(name,len(expected)*4,True);offset=value-0x08000000
        if rom[offset:offset+len(expected)*4]!=struct.pack('<'+str(len(expected))+'I',*expected):
            raise ValueError('Dynamic project descriptor differs: '+name)
        return value
    dynamic=dict(mailbox=address('gHelixDynamicMailbox',2408),snapshot=address('gHelixTrainerSnapshot',2912),
        descriptor=descriptor('gHelixDynamicDescriptor',dynamic_descriptor),rom_crc32=manifest['rom_crc32'],branch=branch,port=port,
        capability_mask=capability_mask)
    if capability_mask == 7166:
        from companion.field_research import DESCRIPTOR
        descriptor('gHelixFieldResearchDescriptor', DESCRIPTOR)
    history_address=address('gHelixDynamicHistoryDescriptor',64,True)
    history_version=struct.unpack_from('<I',rom,history_address-0x08000000)[0]
    if history_version not in (1,2,3):raise ValueError('Unsupported history version')
    history=dict(version=history_version,mailbox=address('gHelixDynamicHistoryMailbox',256),ring=address('gHelixDynamicEventRing',1088),
        descriptor=descriptor('gHelixDynamicHistoryDescriptor',{1:HISTORY,2:HISTORY_V2,3:HISTORY_V3}[history_version]),saveblockptr=address('gSaveBlock1Ptr',4,iwram=True),
        storage_offset=15568,rom_crc32=manifest['rom_crc32'],branch=branch,session=session,port=port)
    supplement=None
    if 'gHelixTrainerExtras' in symbols or 'gHelixTrainerExtrasDescriptor' in symbols:
        from companion.trainer_supplement import EXTRAS_DESCRIPTOR
        supplement=dict(extras=address('gHelixTrainerExtras',268),extras_descriptor=descriptor('gHelixTrainerExtrasDescriptor',EXTRAS_DESCRIPTOR),
            history_ring=history['ring'],rom_crc32=manifest['rom_crc32'])
        if 'gHelixDecisionSnapshot' in symbols and 'gHelixDecisionDescriptor' in symbols:
            from companion.jev_snapshot import DESCRIPTOR
            supplement.update(jev=address('gHelixDecisionSnapshot',196),jev_descriptor=descriptor('gHelixDecisionDescriptor',DESCRIPTOR))
        if 'gHelixReplayRing' in symbols and 'gHelixReplayDescriptor' in symbols:
            supplement.update(replay=address('gHelixReplayRing',1716),replay_descriptor=descriptor('gHelixReplayDescriptor',(0x3152564A,1,1716,212,8,16,1712,196)))
    successor=None
    if 'gHelixSuccessorMailbox' in symbols or 'gHelixSuccessorDescriptor' in symbols:
        successor_address=address('gHelixSuccessorDescriptor',64,True)
        successor_version=struct.unpack_from('<I',rom,successor_address-0x08000000)[0]
        if successor_version not in (1,2):raise ValueError('Unsupported successor version')
        if successor_version==2 and history_version!=3:raise ValueError('Segment successors require history v3')
        successor=dict(version=successor_version,mailbox=address('gHelixSuccessorMailbox',128),dynamic=dynamic['mailbox'],snapshot=dynamic['snapshot'],
            ring=history['ring'],descriptor=descriptor('gHelixSuccessorDescriptor',SUCCESSOR if successor_version==1 else SUCCESSOR_V2),branch=branch,port=port,rom_crc32=manifest['rom_crc32'])
    if 'gHelixPlanningDescriptor' in symbols:
        planning=descriptor('gHelixPlanningDescriptor',(0x314e4c50,1,32,4,6,2,600,0))
        dynamic['planning_descriptor']=planning
        if successor is not None:successor['planning_descriptor']=planning
    if segmented and (history_version!=3 or successor is None or successor["version"]!=2):
        raise ValueError("Segmented projects require HCS5/HHR3 and HNS2 native descriptors")
    return dynamic,history,supplement,successor


def npc_context_config(manifest):
    """Optional dedicated fresh capture, independently pinned to the ROM."""
    from hashlib import sha256
    from companion.npc_game_context import NPC_CONTEXT_DESCRIPTOR
    symbols=manifest['symbols']
    names=('gHelixNpcContext','gHelixNpcContextDescriptor')
    if not any(name in symbols for name in names):return None
    rom=Path(manifest['artifacts']['pokeemerald.gba']['path']).read_bytes()
    if sha256(rom).hexdigest()!=manifest['rom_sha256']:raise ValueError('NPC context ROM identity differs')
    context,descriptor,ring=(symbols.get(name) for name in (*names,'gHelixDynamicEventRing'))
    if (type(context) is not int or context%4 or not 0x02000000<=context<=0x02040000-3244
        or type(ring) is not int or ring%4 or not 0x02000000<=ring<=0x02040000-1088
        or type(descriptor) is not int or descriptor%4 or not 0x08000000<=descriptor<=0x0a000000-64):
        raise ValueError('NPC context symbols missing or invalid')
    if rom[descriptor-0x08000000:descriptor-0x08000000+64]!=struct.pack('<16I',*NPC_CONTEXT_DESCRIPTOR):
        raise ValueError('NPC context descriptor differs')
    return dict(context=context,descriptor=descriptor,ring=ring,rom_crc32=manifest['rom_crc32'])


def npc_context_bootstrap(root,manifest):
    config=npc_context_config(manifest)
    if config is None:return ''
    return 'NPC_CONTEXT_CONFIG={'+','.join(k+'='+json.dumps(v) for k,v in config.items())+'}\n'+'dofile('+json.dumps(str(Path(root)/'bridge/npc_context.lua'))+')\n'


def persistent_project_branch(play_dir,build_sha256):
    play_dir=Path(play_dir).resolve();path=play_dir/'dynamic-projects.json'
    if path.exists():
        record=json.loads(path.read_text())
        if (set(record)!={'schema','build_sha256','branch','directory'} or record['schema']!=1
            or record['build_sha256']!=build_sha256 or record['directory']!=str(play_dir)
            or not re.fullmatch('[a-f0-9]{32}',record['branch'])):
            raise ValueError('Dynamic project history belongs to another build or directory; use a new isolated play directory')
        return record['branch']
    branch=uuid.uuid4().hex
    path.write_text(json.dumps(dict(schema=1,build_sha256=build_sha256,branch=branch,directory=str(play_dir)),indent=2)+'\n')
    path.chmod(0o600)
    return branch


def bootstrap_text(root,configs):
    dynamic,history,supplement,successor=configs
    def load(name,config,file):
        return name+'={'+','.join(key+'='+json.dumps(value) for key,value in config.items())+'}\n'+'dofile('+json.dumps(str(Path(root)/'bridge'/file))+')\n'
    result=load('DYNAMIC_HISTORY_CONFIG',history,'dynamic_history.lua')
    if supplement is not None:result+=load('TRAINER_SUPPLEMENT_CONFIG',supplement,'trainer_supplement.lua')
    result+=load('QUEST_PROGRAM_CONFIG',dynamic,'quest_program.lua')
    if successor is not None:result+=load('QUEST_SUCCESSOR_CONFIG',successor,'quest_successor.lua')
    return result
