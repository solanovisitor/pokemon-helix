#!/usr/bin/env python3
"""Read-only compiled world/DNA preservation audit; never gameplay evidence."""
from __future__ import annotations

import argparse
from bisect import bisect_right
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from hack_common import TOOLCHAIN,source_identity
from genetics.adventure_package import ASSET_NAMES,verify_package
from genetics.genesis_package import content_header,verify_genesis_package
from genetics.individual_package import art_directory,combat_content_header
from game_agents.expansion_contract import check_native,validate_expansion,require

UPSTREAM='36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f'
PREVIOUS_ROM='31c1202c10fb30d1c0f00cec80537e825dffd9bedb67145345cf243d0c657db4'
PREVIOUS_ELF='2225c4c479f5b151493ba2b206c079c7f6463d74bda5a33b658b5140c46d6cd1'
ACCEPTED_V14='6fdd506c7e5f485a865659341379dde504fde247ebe5b2451a7075ab5d61b6c0'
VERIFIED_V15C='ff8e60e7c8b171bd948e72fc65d325734d6743d795e9e2aad440925d3e12cbe2'


def module(name,file):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/file)
    result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result)
    return result


def file_hash(path):return sha256(Path(path).read_bytes()).hexdigest()


def source_projection(manifest):
    """Exactly recreate temporary build-genesis inputs in memory, no installation."""
    current=source_identity()
    package=ROOT/'artifacts/helix-coral/package-v11'
    legacy=ROOT/'artifacts/individual-combat/package'
    residents=verify_genesis_package(package);previous=verify_package(legacy)
    installed={'include/constants/aurora_adventure_content.h':combat_content_header(previous,legacy),
               'include/constants/helix_genesis_content.h':content_header(residents,package)}
    for slot,folder in enumerate(('aurora_family_one','aurora_family_two','aurora_family_three'),1):
        for name in ASSET_NAMES:installed[f'graphics/pokemon/{folder}/{name}']=(art_directory(legacy,slot)/name).read_bytes()
    for slot,folder in enumerate(('helix_founder_one','helix_founder_two','helix_rival','helix_child'),1):
        for name in ASSET_NAMES:installed[f'graphics/pokemon/{folder}/{name}']=(package/f'slot-{slot}'/name).read_bytes()
    projected={'game_revision':current['game_revision'],'tracked_patch_sha256':current['tracked_patch_sha256'],
               'untracked_files':current['untracked_files']|{key:sha256(value).hexdigest() for key,value in installed.items()}}
    actual=sha256(json.dumps(projected,sort_keys=True).encode()).hexdigest()
    require(actual==manifest['source_identity_sha256'],'current native source/temporary package projection differs from build')
    return {'source_identity_sha256':actual,'temporary_inputs':len(installed),'files_written':0,
            'method':'current native source plus verified temporary build-genesis package headers and art'}


def dwarf(build,extra=False):
    expressions={name:f'sizeof(struct {name})' for name in ('SaveBlock1','SaveBlock2','SaveBlock3','Pokemon','BoxPokemon','PokemonStorage','PokemonSubstruct0','PokemonSubstruct1','PokemonSubstruct2','PokemonSubstruct3','MapHeader','MapLayout','MapEvents','ObjectEventTemplate','WarpEvent','CoordEvent','BgEvent','MapConnection','SaveSector')}
    expressions|={'party':'&((struct SaveBlock1*)0)->playerParty','vars':'&((struct SaveBlock1*)0)->vars','flags':'&((struct SaveBlock1*)0)->flags','filler1':'&((struct SaveBlock1*)0)->filler1','pokedex':'&((struct SaveBlock2*)0)->pokedex','encryption':'&((struct SaveBlock2*)0)->encryptionKey','dexNavChain':'&((struct SaveBlock3*)0)->dexNavChain','box_personality':'&((struct BoxPokemon*)0)->personality','box_ot':'&((struct BoxPokemon*)0)->otId','box_checksum':'&((struct BoxPokemon*)0)->checksum','box_secure':'&((struct BoxPokemon*)0)->secure','sector_tail':'&((struct SaveSector*)0)->saveBlock3Chunk','sector_checksum':'&((struct SaveSector*)0)->checksum'}
    if extra:
        expressions|={name:f'sizeof(struct {name})' for name in ('HelixUniversalStore','HelixUniversalRecord','HelixUniversalView','HelixExpansionView')}
        expressions|={'universal_offset':'&((struct SaveBlock3*)0)->helixUniversal','universal_records':'&((struct HelixUniversalStore*)0)->records','universal_crc':'&((struct HelixUniversalStore*)0)->crc'}
    cmd=[str(TOOLCHAIN/'bin/arm-none-eabi-gdb'),'-batch','-ex','file '+str((build/'pokeemerald.elf').resolve())]
    for key,expression in expressions.items():cmd+=['-ex',f'printf "{key}=%u\\n", (unsigned int)({expression})']
    completed=subprocess.run(cmd,capture_output=True,text=True,timeout=40,check=True)
    values={key:int(value) for key,value in re.findall(r'^(\w+)=(\d+)$',completed.stdout,re.M)}
    require(values.keys()==expressions.keys(),'incomplete DWARF layout: '+str(expressions.keys()-values.keys()))
    return values


def validate_geometry(before,after):
    require(all(after[key]==value for key,value in before.items() if key!='SaveBlock3'),'existing save/map/mon geometry changed')
    require(before['SaveBlock3']<=after['universal_offset']==4,'universal store must append after retained SaveBlock3 prefix')
    require(after['SaveBlock3']==1476 and after['SaveBlock3']<=116*14,'SaveBlock3 exceeds existing 1624-byte sector-tail capacity')
    require((after['HelixUniversalStore'],after['HelixUniversalRecord'],after['universal_records'],after['universal_crc'])==(1472,36,32,24),'universal save ABI changed')
    require((after['BoxPokemon'],after['Pokemon'],after['HelixUniversalView'],after['HelixExpansionView'])==(80,100,156,20),'record/view sizes changed')
    return {'before':before,'after':after,'old_SaveBlock3_prefix_bytes':before['SaveBlock3'],
            'SaveBlock3_tail_capacity_bytes':1624,'SaveBlock3_remaining_bytes':1624-after['SaveBlock3'],
            'existing_geometry_preserved':True,'new_store_is_append_only':True}


class Reader:
    def __init__(self,build,assets):
        self.build=build;self.manifest=json.loads((build/'build.json').read_bytes())
        self.rom=(build/'pokeemerald.gba').read_bytes()
        self.elf=assets.common.Elf32((build/'pokeemerald.elf').read_bytes())
        self.common=assets.common
        # Elf32's convenience dictionary collapses repeated local names such as
        # __compound_literal.40. Preserve compilation-unit scope for relocation.
        raw=(build/'pokeemerald.elf').read_bytes();self.locals={};self.units={};self.names={};unit=-1
        for section in self.elf.sections:
            if section['type']!=2:continue
            namesec=self.elf.sections[section['link']]
            names=raw[namesec['offset']:namesec['offset']+namesec['size']]
            for at in range(section['offset'],section['offset']+section['size'],section['entsize']):
                ni,value,size,info,_,shndx=struct.unpack_from('<IIIBBH',raw,at)
                name=names[ni:names.index(b'\0',ni)].decode() if ni else ''
                if info&15==4:unit+=1
                if name and shndx and size and info>>4==0 and not name.startswith('$'):
                    entry={'address':value,'size':size,'unit':unit,'name':name}
                    self.locals[(unit,name)]=entry
                    self.units.setdefault(unit,[]).append(entry)
                    self.names.setdefault(name,[]).append(entry)
        self.scoped_at={}
        for entry in self.locals.values():self.scoped_at.setdefault(entry['address'],[]).append(entry)
        self.unit_mapping={}
        require(self.manifest['exit_code']==0 and self.manifest['game_revision']==UPSTREAM,'build/upstream mismatch')
        require(sha256(self.rom).hexdigest()==self.manifest['rom_sha256'] and file_hash(build/'pokeemerald.elf')==self.manifest['elf_sha256'],'retained ROM/ELF checksum mismatch')
        self.reverse={}
        for name,entry in self.elf.symbols.items():self.reverse.setdefault(entry['address'],[]).append(name)
        self.intervals=sorted((entry['address'],entry['address']+entry['size'],name) for name,entry in self.elf.symbols.items() if entry['size'])
        self.starts=[item[0] for item in self.intervals]
        self.maxends=[]
        for _,end,_ in self.intervals:self.maxends.append(max(end,self.maxends[-1] if self.maxends else 0))
        self.pointer_cache={}
    def read(self,address,count):return self.common.read_rom(self.rom,address,count)
    def u32(self,address):return struct.unpack('<I',self.read(address,4))[0]
    def symbol(self,name,count=None):
        e=self.elf.symbols[name]
        return self.read(e['address'],e['size'] if count is None else count)


def relocated_pointer(old,new,before,after):
    if before==after:return True
    key=(before,after)
    if key in old.pointer_cache:return old.pointer_cache[key]
    names=old.reverse.get(before,[])
    valid=any(name in new.elf.symbols and new.elf.symbols[name]['address']==after for name in names)
    names=old.reverse.get(before&~1,[])
    if before&1:
        valid |= any(name in new.elf.symbols and (new.elf.symbols[name]['address']|1)==after for name in names)
    # Correlate anonymous/local constants by an unambiguous stable named anchor
    # in their compilation unit; preserve the anonymous name and byte offset.
    if not valid and hasattr(old,'scoped_at'):
        for entry in old.scoped_at.get(before,[]):
            unit=entry['unit']
            if unit not in old.unit_mapping:
                matches=[]
                for anchor in old.units[unit]:
                    name=anchor['name']
                    if not name.startswith('__') and len(old.names[name])==1 and len(new.names.get(name,[]))==1:
                        matches.append(new.names[name][0]['unit'])
                require(len(set(matches))<=1,'ambiguous compilation-unit relocation anchors')
                old.unit_mapping[unit]=matches[0] if matches else None
            other=new.locals.get((old.unit_mapping[unit],entry['name']))
            if other and other['size']==entry['size'] and other['address']==after:valid=True
    # Interval index checks every enclosing symbol without scanning the entire ELF.
    index=bisect_right(old.starts,before)-1
    while not valid and index>=0 and old.maxends[index]>before:
        start,end,name=old.intervals[index]
        if before<end and name in new.elf.symbols:
            other=new.elf.symbols[name]
            valid=other['size']==end-start and after==other['address']+before-start
        index-=1
    old.pointer_cache[key]=valid
    return valid


def compare_pointer_fields(old,new,before,after,offsets,label):
    require(len(before)==len(after),'record length changed: '+label)
    left,right=bytearray(before),bytearray(after)
    for offset in offsets:
        a,b=struct.unpack_from('<I',left,offset)[0],struct.unpack_from('<I',right,offset)[0]
        require(relocated_pointer(old,new,a,b),'pointer target changed: '+label+f' +{offset}: {a:08x}->{b:08x}')
        left[offset:offset+4]=right[offset:offset+4]=b'\0'*4
    require(left==right,'non-pointer data changed: '+label)


def compare_relocated_blob(old,new,name):
    before,after=old.symbol(name),new.symbol(name)
    require(len(before)==len(after),'symbol size changed: '+name)
    count=0
    for offset in range(0,len(before)-3,4):
        if before[offset:offset+4]!=after[offset:offset+4]:
            a,b=struct.unpack_from('<I',before,offset)[0],struct.unpack_from('<I',after,offset)[0]
            require(relocated_pointer(old,new,a,b),'catalog data or target changed: '+name+f' +{offset}')
            count+=1
    require(before[len(before)//4*4:]==after[len(after)//4*4:],'catalog tail changed')
    return {'bytes':len(after),'relocated_pointer_words':count,'sha256':sha256(after).hexdigest()}


def map_header(reader,group,number):
    return reader.u32(reader.u32(reader.elf.symbols['gMapGroups']['address']+group*4)+number*4)


def compare_layout(old,new,left,right,label):
    a,b=old.read(left,28),new.read(right,28)
    compare_pointer_fields(old,new,a,b,(8,12,16,20),label)
    w,h,pa,ga=struct.unpack('<iiII',a[:16]);wb,hb,pb,gb=struct.unpack('<iiII',b[:16])
    size=(a[25] or 2)*(a[26] or 2)*2
    require(old.read(pa,size)==new.read(pb,size),'border changed: '+label)
    require(old.read(ga,w*h*2)==new.read(gb,wb*hb*2),'collision/grid changed: '+label)
    return {'width':w,'height':h,'grid_sha256':sha256(new.read(gb,w*h*2)).hexdigest()}


def audit_old_maps(old,new):
    groups=json.loads((ROOT/'game/data/maps/map_groups.json').read_text())
    order=groups['group_order'];count=0;inactive=0;event_totals=[0]*4;new_objects=[]
    require(len(order)==76 and groups[order[75]]==['HelixFieldVillage','HelixShelterTrail','HelixResearchPost','HelixQuietGarden'],'only the reviewed map append is supported')
    for group,group_name in enumerate(order):
        oldgroup=old.u32(old.elf.symbols['gMapGroups']['address']+4*group)
        newgroup=new.u32(new.elf.symbols['gMapGroups']['address']+4*group)
        if oldgroup==0:
            require(newgroup==0,'previously disabled group unexpectedly activated')
            inactive+=len(groups[group_name]);continue
        for number,name in enumerate(groups[group_name]):
            if name=='HelixQuietGarden':continue
            ha,hb=map_header(old,group,number),map_header(new,group,number)
            require(ha==old.elf.symbols[name]['address'] and hb==new.elf.symbols[name]['address'],'permanent map ID changed: '+name)
            ah,bh=old.read(ha,28),new.read(hb,28)
            compare_pointer_fields(old,new,ah,bh,(0,4,8,12),'map '+name)
            la,ea,sa,ca=struct.unpack('<4I',ah[:16]);lb,eb,sb,cb=struct.unpack('<4I',bh[:16])
            compare_layout(old,new,la,lb,name)
            # Map-script dispatch entries are byte type + pointer until terminator.
            for index in range(32):
                at,bt=old.read(sa+index*5,1),new.read(sb+index*5,1)
                require(at==bt,'map callback type changed: '+name)
                if at==b'\0':break
                require(relocated_pointer(old,new,old.u32(sa+index*5+1),new.u32(sb+index*5+1)),'map callback changed: '+name)
            else:raise ValueError('unbounded map callbacks: '+name)
            ac,bc=tuple(old.read(ea,4)),tuple(new.read(eb,4))
            expected=1 if name in ('HelixShelterTrail','HelixResearchPost') else 0
            require(bc==(ac[0]+expected,*ac[1:]),'unapproved event count change: '+name)
            ap,bp=struct.unpack('<4I',old.read(ea+4,16)),struct.unpack('<4I',new.read(eb+4,16))
            for kind,(stride,pointers) in enumerate(((24,(16,)),(8,()),(16,(12,)),(12,(8,)))):
                for index in range(ac[kind]):
                    compare_pointer_fields(old,new,old.read(ap[kind]+index*stride,stride),new.read(bp[kind]+index*stride,stride),pointers,name+f' event {kind}/{index}')
                event_totals[kind]+=ac[kind]
            if expected:
                entry=new.read(bp[0]+ac[0]*24,24)
                x,y=struct.unpack('<hh',entry[4:8]);pointer=struct.unpack('<I',entry[16:20])[0]
                want=(18,15,'HelixExpansion_EventScript_Travel') if name=='HelixShelterTrail' else (9,5,'HelixUniversal_EventScript_Inspect')
                require((x,y)==want[:2] and pointer==new.elf.symbols[want[2]]['address'],'unexpected appended NPC binding')
                require(entry[0]==ac[0]+1 and entry[8]==3 and entry[10:16]==b'\0'*6 and entry[20:24]==b'\0'*4,'new NPC is not a static harmless interaction')
                new_objects.append({'map':name,'position':[x,y],'script':want[2]})
            if ca:
                n=old.u32(ca);require(new.u32(cb)==n,'connection count changed: '+name)
                require(old.read(old.u32(ca+4),n*12)==new.read(new.u32(cb+4),n*12),'geographical connection changed: '+name)
            else:require(cb==0,'new unreviewed connection')
            count+=1
    require((count,inactive)==(522,417),'unexpected prior map inventory')
    # All layout table indices, including unused/reused layouts, retain meaning.
    layouts=json.loads((ROOT/'game/data/layouts/layouts.json').read_text())['layouts']
    require(len(layouts)==789 and layouts[-1]['id']=='LAYOUT_HELIX_QUIET_GARDEN','layout inventory changed beyond append')
    active_layouts=0
    for index in range(788):
        la=old.u32(old.elf.symbols['gMapLayouts']['address']+index*4)
        lb=new.u32(new.elf.symbols['gMapLayouts']['address']+index*4)
        if not la:require(not lb,'disabled layout unexpectedly activated');continue
        compare_layout(old,new,la,lb,f'layout {index+1}');active_layouts+=1
    return {'prior_maps':count,'prior_map_declarations':count+inactive,'inactive_frlg_declarations':inactive,'prior_layouts':788,'prior_active_layouts':active_layouts,'prior_event_counts':event_totals,'appended_objects':new_objects,
            'comparison':'exact scalar/event-prefix/grid/border bytes; pointer targets retain symbol and interior offset'}


def audit_garden(new):
    fixture=json.loads((ROOT/'data/expansions/helix-quiet-garden-v1.json').read_bytes())
    validation=validate_expansion(fixture);files=check_native(fixture,ROOT/'game')
    h=map_header(new,75,3);require(h==new.elf.symbols['HelixQuietGarden']['address'],'garden map slot differs')
    raw=new.read(h,28);layout,events,scripts,connections=struct.unpack('<4I',raw[:16])
    require(struct.unpack('<H',raw[18:20])[0]==789 and connections==0,'garden layout ID/connection mismatch')
    w,h,border,grid,primary,secondary,frlg,bw,bh,pad=struct.unpack('<ii4I4B',new.read(layout,28))
    require((w,h,frlg,bw,bh)==(20,20,0,0,0),'garden dimensions/layout flavor mismatch')
    require(primary==new.elf.symbols['gTileset_General']['address'] and secondary==new.elf.symbols['gTileset_Petalburg']['address'],'garden tilesets mismatch')
    for relative,pointer,size in [('data/layouts/HelixQuietGarden/map.bin',grid,800),('data/layouts/HelixQuietGarden/border.bin',border,8)]:
        require(sha256(new.read(pointer,size)).hexdigest()==files[relative],'garden compiled bytes differ: '+relative)
    counts=tuple(new.read(events,4));require(counts==(3,0,0,3),'garden object/event counts mismatch')
    pointers=struct.unpack('<4I',new.read(events+4,16))
    for kind,index,stride,offset in [('object_events',0,24,16),('bg_events',3,12,8)]:
        for n,event in enumerate(fixture['map']['native'][kind]):
            entry=new.read(pointers[index]+n*stride,stride)
            x,y=struct.unpack('<hh',entry[4:8] if index==0 else entry[:4])
            require((x,y)==(event['x'],event['y']) and struct.unpack_from('<I',entry,offset)[0]==new.elf.symbols[event['script']]['address'],'garden interaction binding mismatch')
    callback=new.elf.symbols['HelixQuietGarden_OnLoad']['address'];helper=new.elf.symbols['HelixExpansion_ApplyLayout']['address']
    require(new.read(scripts,6)==b'\1'+struct.pack('<I',callback)+b'\0','garden on-load binding mismatch')
    require(new.read(callback,6)==b'\4'+struct.pack('<I',helper)+b'\2','garden on-load helper mismatch')
    return {'address':[75,3],'layout_id':789,'dimensions':[20,20],'event_counts':counts,'native_files':files,'validation':validation}


def memory(reader):
    allocated=[s for s in reader.elf.sections if s['flags']&2]
    result={}
    for name,base,capacity in [('ewram',0x02000000,262144),('iwram',0x03000000,32768)]:
        used=max(s['addr']+s['size']-base for s in allocated if base<=s['addr']<base+capacity)
        require(used<=capacity,'linked budget exceeded: '+name)
        result[name]={'linked_high_water_bytes':used,'capacity_bytes':capacity,'remaining_bytes':capacity-used}
    loads=[p for p in reader.elf.programs if p['type']==1 and p['filesz'] and 0x08000000<=p['paddr']<0x0A000000]
    used=max(p['paddr']+p['filesz'] for p in loads)-0x08000000
    require(used<=33554432,'ROM budget exceeded')
    result['rom']={'linked_high_water_bytes':used,'capacity_bytes':33554432,'remaining_bytes':33554432-used}
    return result


def audit(build,previous):
    require(file_hash(ROOT/'artifacts/helix-care/acceptance-v14.json')==ACCEPTED_V14,'accepted v14 record changed')
    require(file_hash(ROOT/'artifacts/helix-quest-native/verification-v15c.json')==VERIFIED_V15C,'verified v15c record changed')
    assets=module('world_dna_assets','verify-helix-assets.py')
    old,new=Reader(previous,assets),Reader(build,assets)
    require(old.manifest['rom_sha256']==PREVIOUS_ROM and old.manifest['elf_sha256']==PREVIOUS_ELF,'predecessor must be pinned v15c')
    projection=source_projection(new.manifest)
    before,after=dwarf(previous),dwarf(build,True)
    geometry=validate_geometry(before,after)
    art=assets.verify(ROOT/'artifacts/helix-coral/package-v11',build)
    stable=('gAuroraIndividualSaveLayout','gAuroraRosterSaveLayout','gAuroraAdventureSaveLayout','gAuroraCombatSaveLayout','gHelixGenesisSaveLayout','gHelixCrossSaveLayout','gPokemonBirthDateDescriptor','gHelixRegionSaveLayout','gHelixQuestSaveLayout','gHelixQuestDescriptor','gHelixCareDescriptor','gHelixUtilityDescriptor','gHelixGenesisPackageHash','gHelixGenesisIds','gHelixGenesisPersonalities','gHelixGenesisProfiles','gHelixGenesisProfileHashes','gHelixGenesisDescriptor','gHelixGenesisPredecessorHash','gHelixCrossDescriptor','gAuroraCombatDescriptor','gAuroraCombatIds','gAuroraCombatProfileHashes','gAuroraCombatProfiles','gAuroraCombatEventIds')
    unchanged={}
    for name in stable:
        a,b=old.symbol(name),new.symbol(name);require(a==b,'accepted identity/receipt changed: '+name)
        unchanged[name]={'bytes':len(b),'sha256':sha256(b).hexdigest()}
    require(struct.unpack('<I',new.symbol('gHelixCrossAdmissionReleased'))==(0,),'CORAL released')
    title={}
    for name in ('gHelixGeneratedTitleDescriptor','gHelixGeneratedTitleSourceHash','gHelixGeneratedTitleTiles','gHelixGeneratedTitleMap','gHelixGeneratedTitlePalette','gHelixTitleSpriteDescriptor','gHelixTitleSpriteFrames','gHelixTitleSpriteRegions'):
        a,b=old.symbol(name),new.symbol(name);require(a==b,'title bytes changed: '+name)
        title[name]={'bytes':len(b),'sha256':sha256(b).hexdigest()}
    require(old.manifest['generated_presentation']==new.manifest['generated_presentation'],'title source provenance changed')
    all_art={}
    for name,entry in old.elf.symbols.items():
        if entry['size'] and name.startswith(('gMonFrontPic_','gMonBackPic_','gMonIcon_','gMonPalette_','gMonShinyPalette_')):
            a,b=old.symbol(name),new.symbol(name);require(a==b,'existing sprite/palette changed: '+name)
            all_art[name]={'bytes':len(b),'sha256':sha256(b).hexdigest()}
    require(len(all_art)>1000,'incomplete native art inventory')
    catalog={name:compare_relocated_blob(old,new,name) for name in ('gSpeciesInfo','gPokedexOrder_Alphabetical','gPokedexOrder_Weight','gPokedexOrder_Height')}
    maps=audit_old_maps(old,new);garden=audit_garden(new)
    descriptor=struct.unpack('<8I',new.symbol('gHelixUniversalDescriptor'))
    require(descriptor==(1,3,1,96,96,2,16,40),'universal descriptor differs')
    layout=struct.unpack('<16I',new.symbol('gHelixUniversalSaveLayout'))
    require(layout[:8]==(4,1472,36,32,24,1476,80,100) and layout[8:12]==(14,30,6,156) and layout[14:]==(0x31445548,116),'universal save allocation differs')
    require(struct.unpack('<4I',new.symbol('gHelixExpansionSaveLayout'))==(after['flags'],48,2,2),'expansion flag allocation differs')
    require(struct.unpack('<6H',new.symbol('gHelixExpansionDescriptor'))==(1,0x6000,0xFFC0,48,16,2),'expansion descriptor differs')
    budgets=memory(new);oldbudgets=memory(old)
    for name in budgets:budgets[name]['change_from_v15c_bytes']=budgets[name]['linked_high_water_bytes']-oldbudgets[name]['linked_high_water_bytes']
    return {'schema_version':1,'status':'passed_compiled_audit','checked_at_utc':datetime.now(timezone.utc).isoformat(),
            'build':str(build.resolve()),'previous_build':str(previous.resolve()),
            **{key:new.manifest[key] for key in ('rom_sha256','elf_sha256','source_identity_sha256','game_revision','helix_package_sha256')},
            'accepted_v14_record_sha256':ACCEPTED_V14,'verified_candidate_v15c_record_sha256':VERIFIED_V15C,
            'source_projection':projection,'save_and_map_geometry':geometry,'unchanged_identity_receipts':unchanged,
            'accepted_resident_assets':art,'unchanged_all_species_art':{'symbol_count':len(all_art),'inventory_sha256':sha256(json.dumps(all_art,sort_keys=True).encode()).hexdigest(),'symbols':all_art},
            'catalog':catalog,'title_assets':title,'old_maps':maps,'garden':garden,
            'universal_native':{'descriptor':descriptor,'save_layout':layout,'supported_species':list(layout[12:14]),'coverage':'bounded Wingull/Pelipper slice; not universal native coverage'},
            'coral_locked':True,'linked_memory_budget':budgets,
            'limitations':['Compiled equality is not mGBA playability, rendering, capture, migration or Save/Continue proof.',
                           'Pointer-bearing records compare unchanged data with exact symbol-relative relocation, not raw addresses.',
                           'Linked remaining RAM is not measured runtime heap or stack.',
                           'SaveBlock3 growth is explicit; this audit proves allocation and preserved prefix, not migration behavior.',
                           'No candidate is accepted or promoted by this audit.']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build',type=Path,required=True)
    parser.add_argument('--previous',type=Path,default=ROOT/'artifacts/helix-quest-native/build-v15c')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();require(not args.output.exists(),'audit output already exists')
    report=audit(args.build.resolve(),args.previous.resolve())
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x') as out:json.dump(report,out,indent=2,sort_keys=True);out.write('\n')
    print(json.dumps({'status':report['status'],'output':str(args.output),'rom_sha256':report['rom_sha256'],'old_maps':report['old_maps']['prior_maps'],'sprite_palette_symbols':report['unchanged_all_species_art']['symbol_count'],'budget':report['linked_memory_budget']},indent=2))


if __name__=='__main__':main()
