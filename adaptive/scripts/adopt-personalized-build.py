"""Build/adopt an explicit clean native checkout; derive portable launch metadata.

No predecessor manifest, cache, save, credential, baseline or default checkout is
read. Adopt mode verifies binary/ABI consistency, not source reproducibility.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = next(p for p in Path(__file__).resolve().parents if (p/'companion/project_launch.py').is_file())
sys.path.insert(0, str(ROOT))
from companion.project_launch import project_config, npc_context_config


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def command(argv, *, cwd=None, env=None):
    return subprocess.check_output([str(x) for x in argv], cwd=cwd, env=env, text=True).strip()


def source_identity(game):
    """Only committed, unchanged source has an adoptable source identity."""
    game=Path(game).resolve()
    top=Path(command(['git','rev-parse','--show-toplevel'],cwd=game)).resolve()
    require(top==game, 'game must be the native repository root')
    require(not command(['git','status','--porcelain=v1','--untracked-files=all'],cwd=game), 'native source is dirty or has untracked inputs')
    revision=command(['git','rev-parse','HEAD'],cwd=game)
    require(re.fullmatch('[0-9a-f]{40}',revision), 'native commit identity is invalid')
    tracked=command(['git','ls-files','Makefile','include/global.h','src/helix_dynamic.c'],cwd=game).splitlines()
    require(set(tracked)=={'Makefile','include/global.h','src/helix_dynamic.c'}, 'native personalized source is missing')
    identity={'game_revision':revision,'tracked_patch_sha256':hashlib.sha256(b'').hexdigest(),'untracked_files':{}}
    identity['source_identity_sha256']=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    return {**identity,'source_dirty':False,'source_clean':True}


def clean_environment(toolchain):
    env=os.environ.copy()
    for key in ('MAKEFLAGS','MFLAGS','MAKEOVERRIDES','CFLAGS','CPPFLAGS','LDFLAGS','CC','CXX','DEBUG','RELEASE','TEST','LTO','COMPARE','NODEP','SETUP_PREREQS','O_LEVEL','BUILD','GAME_VERSION','TITLE','GAME_CODE','BUILD_NAME','MAP_VERSION','FILE_NAME'):
        env.pop(key,None)
    env['PATH']=os.pathsep.join((str(Path(toolchain)/'bin'),str(Path(sys.executable).parent),env.get('PATH','')))
    return env


def tool_paths(toolchain):
    folder=Path(toolchain).resolve()/'bin'
    result={name:folder/('arm-none-eabi-'+name) for name in ('gcc','nm','readelf','objcopy','gdb')}
    for name,path in result.items():
        require(path.is_file() and os.access(path,os.X_OK), 'missing explicit ARM tool: '+name)
    return result


def restore_deleted_inputs(game, expected):
    """Restore only missing committed inputs; never overwrite surviving edits.

    Native clean-assets/clean-generated remove some retained binary/header inputs.
    The initially clean committed tree is their authority, not a private cache.
    """
    require(command(['git','rev-parse','HEAD'],cwd=game)==expected['game_revision'],
            'native revision changed during clean; refusing source recovery')
    deleted=subprocess.check_output(['git','ls-files','--deleted','-z'],cwd=game).decode().split('\0')
    restored=[]
    for name in filter(None,deleted):
        relative=Path(name)
        require(not relative.is_absolute() and '..' not in relative.parts, 'unsafe deleted source path')
        target=game/relative
        require(target.parent.resolve().is_relative_to(game), 'deleted source parent escaped checkout')
        entry=subprocess.check_output(['git','ls-tree','-z',expected['game_revision'],'--',name],cwd=game)
        require(entry.endswith(b'\0') and entry.count(b'\0')==1, 'deleted input is not a unique committed blob')
        metadata,recorded_name=entry[:-1].split(b'\t',1)
        mode,kind,oid=metadata.split()
        require(recorded_name.decode()==name and mode in (b'100644',b'100755') and kind==b'blob',
                'unsupported committed input type')
        raw=subprocess.check_output(['git','cat-file','blob',oid.decode()],cwd=game)
        target.parent.mkdir(parents=True,exist_ok=True)
        # Exclusive creation also refuses a concurrently recreated input.
        with target.open('xb') as stream:
            stream.write(raw)
        target.chmod(0o755 if mode==b'100755' else 0o644)
        restored.append({'path':name,'sha256':hashlib.sha256(raw).hexdigest(),'git_blob':oid.decode()})
    require(source_identity(game)==expected, 'native source changed during clean; surviving edits preserved')
    return restored


def clean_native_inputs(game,argv,*,env,log,expected):
    """On failed or successful clean, recover deleted tracked inputs first."""
    restored=[]
    try:
        subprocess.run(argv,cwd=game,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    finally:
        restored=restore_deleted_inputs(game,expected)
    return restored


def parse_symbols(text):
    result={}
    for line in text.splitlines():
        fields=line.split(maxsplit=2)
        if len(fields)==3 and re.fullmatch('[a-fA-F0-9]+',fields[0]):
            result[fields[2]]=int(fields[0],16)
    require(result, 'ELF symbols are missing')
    return result


def read_symbol(rom,symbols,name,size):
    offset=symbols.get(name,-1)-0x08000000
    require(type(offset) is int and 0<=offset<=len(rom)-size and size>0, 'ROM symbol missing or outside binary: '+name)
    return rom[offset:offset+size]


def verify_elf_header(raw):
    require(len(raw)>=52 and raw[:7]==b'\x7fELF\x01\x01\x01' and struct.unpack_from('<H',raw,18)[0]==40,
            'expected little-endian ARM ELF32 with matching debug information')


def verify_padded_rom(unpadded,rom):
    """gbafix -p pads to a power of two with FF; it does not add source bytes."""
    require(unpadded and len(unpadded)<=0x02000000, 'ELF ROM extent is unsupported')
    padded=1 << (len(unpadded)-1).bit_length()
    require(len(rom)==padded and rom[:len(unpadded)]==unpadded and rom[len(unpadded):]==b'\xff'*(padded-len(unpadded)),
            'ROM differs from exact ELF load bytes or gbafix padding')
    require(len(rom)>0xbe and rom[0xb2]==0x96 and rom[0xac:0xb0]==b'BPEE', 'only the supported Emerald build can be adopted')
    require(rom[0xbd]==(-(sum(rom[0xa0:0xbd])+0x19))&255, 'GBA header checksum is invalid')


def native_metadata(rom,symbols):
    dynamic=struct.unpack('<12I',read_symbol(rom,symbols,'gHelixDynamicDescriptor',48))
    capabilities=dynamic[5]
    require(capabilities in (1022,7166) and dynamic==(1,2408,2912,24,2384,capabilities,15568,256,2,32,1536,600), 'unsupported native dynamic descriptor')
    if capabilities == 7166:
        from companion.field_research import DESCRIPTOR
        require(struct.unpack('<12I',read_symbol(rom,symbols,'gHelixFieldResearchDescriptor',48))==DESCRIPTOR,
                'unsupported native field research descriptor')
    history=struct.unpack('<16I',read_symbol(rom,symbols,'gHelixDynamicHistoryDescriptor',64))
    require(history[0]==3 and history[-1]==5, 'portable candidate requires HCS5/HHR3')
    language=struct.unpack('<I',read_symbol(rom,symbols,'gAiBridgeLanguage',4))[0]
    require(language in (0,1), 'unsupported compiled language')
    genesis=struct.unpack('<9I',read_symbol(rom,symbols,'gHelixGenesisDescriptor',36))
    cross=struct.unpack('<8I',read_symbol(rom,symbols,'gHelixCrossDescriptor',32))
    require(genesis[:3]==(1,1,4) and genesis[7:]==(16,0x31475848) and cross[:3]==(1,1,0xC048), 'unsupported native founder profile layout')
    species=(*genesis[3:6],cross[3]);require(len(set(species))==4,'founder species identities collide')
    individuals=read_symbol(rom,symbols,'gHelixGenesisIds',128)
    profiles=read_symbol(rom,symbols,'gHelixGenesisProfileHashes',128)
    personalities=struct.unpack('<4I',read_symbol(rom,symbols,'gHelixGenesisPersonalities',16))
    package=read_symbol(rom,symbols,'gHelixGenesisPackageHash',32)
    require(any(package) and all(any(individuals[i*32:i*32+32]) for i in range(4)), 'native identity commitments are empty')
    mappings=[dict(role=role,species=species[i],personality=personalities[i],individual_id=individuals[32*i:32*i+32].hex(),
                  battle_profile_sha256=profiles[32*i:32*i+32].hex(),provenance='exact compiled native identity; external package/art provenance unavailable')
              for i,role in enumerate(('founder_one','founder_two','rival','later_child'))]
    return {'language':'pt-BR' if language else 'en','helix_package_sha256':package.hex(),'helix_native_mapping':mappings,
            'helix_dynamic_capabilities':capabilities,'personalized_gameplay':{'version':1,'save_storage_version':5,'saveblock1_bytes':15824,
            'runtime_program_bytes':2384,'fixture_candidate':True,'gameplay_verified':False,'live_qualified':False},
            'jev':{'protocol':'JEV1','live_measured':False},'compiled_variant':'emerald-personalized-source'}


def adopt(game,output,toolchain,*,build=False,make='gmake',jobs=2,language='en'):
    game=Path(game).resolve();output=Path(output).resolve();toolchain=Path(toolchain).resolve()
    require(not output.exists(), 'output must be new; existing artifacts are never overwritten')
    require(output!=game and game not in output.parents, 'output cannot be inside the native checkout')
    require(type(jobs) is int and 1<=jobs<=16 and language in ('en','pt-BR'), 'invalid explicit build options')
    before=source_identity(game);tools=tool_paths(toolchain);env=clean_environment(toolchain)
    started=datetime.now(timezone.utc).isoformat()
    # The new output is diagnostic-only until all validation succeeds.
    output.mkdir(parents=True);(output/'build').mkdir();(output/'source').mkdir()
    source_ref=output/'game';source_ref.symlink_to(game,target_is_directory=True)
    commands=[];restored_inputs=[]
    if build:
        resolved_make=shutil.which(make)
        require(resolved_make is not None and 'GNU Make' in command([resolved_make,'--version']).splitlines()[0], 'GNU make is required')
        commands=[[resolved_make,'clean',f'TOOLCHAIN={toolchain}'],[resolved_make,f'-j{jobs}',f'TOOLCHAIN={toolchain}','DINFO=1',f'AURORA_LANGUAGE_PT_BR={int(language=="pt-BR")}']]
        with (output/'build/build.log').open('w') as log:
            restored_inputs=clean_native_inputs(game,commands[0],env=env,log=log,expected=before)
            subprocess.run(commands[1],cwd=game,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    require(source_identity(game)==before, 'native source changed while building/adopting')
    source_elf=game/'pokeemerald.elf';source_rom=game/'pokeemerald.gba'
    elf=source_elf.read_bytes();rom=source_rom.read_bytes();verify_elf_header(elf)
    sections=command([tools['readelf'],'-S',source_elf])
    require('.debug_info' in sections and '.symtab' in sections, 'ELF lacks debug information or symbols')
    symbols=parse_symbols(command([tools['nm'],'--defined-only','--numeric-sort',source_elf]))
    with tempfile.TemporaryDirectory(prefix='verify-elf-rom-',dir=output) as temporary:
        raw=Path(temporary)/'rom.bin'
        subprocess.run([str(tools['objcopy']),'-O','binary',str(source_elf),str(raw)],check=True,capture_output=True)
        verify_padded_rom(raw.read_bytes(),rom)
    metadata=native_metadata(rom,symbols)
    require(not build or metadata['language']==language, 'compiled language differs from requested build')
    artifacts={}
    for name,raw in (('pokeemerald.gba',rom),('pokeemerald.elf',elf)):
        target=output/'build'/name;target.write_bytes(raw)
        artifacts[name]={'path':str(target),'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
    toolchain_version=command([tools['gcc'],'--version']).splitlines()[0]
    report={**before,**metadata,'exit_code':0,'symbols':symbols,'artifacts':artifacts,'rom_sha256':artifacts['pokeemerald.gba']['sha256'],
            'elf_sha256':artifacts['pokeemerald.elf']['sha256'],'rom_crc32':f'{zlib.crc32(rom):08x}',
            'elf_debug_info':True,'elf_symbol_table':True,'started_at_utc':started,'finished_at_utc':datetime.now(timezone.utc).isoformat(),
            'compiler_version':toolchain_version if build else None,'inspection_toolchain_compiler_version':toolchain_version,
            'jev_source_snapshot':str(output/'source'),'source_checkout':str(game),
            'source_build':{'mode':'clean_build' if build else 'adopt_existing','commands':commands,'toolchain':str(toolchain),
                            'built_from_clean_source':build,'independent_reproducibility_verified':False,
                            'restored_committed_inputs_after_clean':restored_inputs,'baseline_or_private_cache_used':False,
                            'limits':'Adopt mode binds matching ROM/ELF/ABI to an associated clean source checkout; it does not prove those binaries were compiled from that checkout. No external package provenance or gameplay/live qualification is inferred.'}}
    # The production launch validators check every supported descriptor/address.
    project_config(report,port=8896,branch='0'*32,session='0'*32,segmented=True)
    require(npc_context_config(report) is not None,'fresh NPC native context is missing')
    require(source_identity(game)==before and sha(source_rom)==report['rom_sha256'] and sha(source_elf)==report['elf_sha256'], 'source or binary changed during adoption')
    snapshot={**before,'source_checkout':str(game),'reference_only':True,'requirement':'Keep this exact clean checkout available while using source-based controller helpers.'}
    (output/'source/manifest.json').write_text(json.dumps(snapshot,indent=2)+'\n')
    (output/'source/game.patch').write_bytes(b'')
    (output/'build/build.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game',type=Path,required=True,help='Explicit clean native repository; build mode cleans its build products')
    parser.add_argument('--output',type=Path,required=True,help='New directory for verified binaries, source reference and launch manifest')
    parser.add_argument('--toolchain',type=Path,required=True)
    mode=parser.add_mutually_exclusive_group(required=True);mode.add_argument('--build',action='store_true');mode.add_argument('--adopt-existing',action='store_true')
    parser.add_argument('--make',default='gmake');parser.add_argument('--jobs',type=int,default=2)
    parser.add_argument('--language',choices=('en','pt-BR'),default='en')
    args=parser.parse_args()
    result=adopt(args.game,args.output,args.toolchain,build=args.build,make=args.make,jobs=args.jobs,language=args.language)
    print(json.dumps({'manifest':str(args.output.resolve()/'build/build.json'),'rom_sha256':result['rom_sha256'],
                      'game_revision':result['game_revision'],'mode':result['source_build']['mode']},indent=2))


if __name__=='__main__':
    main()
