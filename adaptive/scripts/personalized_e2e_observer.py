"""Read-only exact-build observer for dynamic storage and program admission."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess


def research_inventory_layout(manifest):
    """Read exact ELF offsets for the optional field-research Bag observer."""
    from e2e_build_inputs import observer_gdb
    from hack_common import TOOLCHAIN
    expressions = {
        'berries': '&((struct SaveBlock1*)0)->bag.berries',
        'bytes': 'sizeof(((struct SaveBlock1*)0)->bag.berries)',
        'item_size': 'sizeof(struct ItemSlot)',
        'key': '&((struct SaveBlock2*)0)->encryptionKey',
        'pocket': '&((struct BagPosition*)0)->pocket',
        'cursor': '&((struct BagPosition*)0)->cursorPosition',
        'scroll': '&((struct BagPosition*)0)->scrollPosition',
    }
    command = [str(observer_gdb(manifest, TOOLCHAIN)), '-batch', '-ex',
               'file ' + manifest['artifacts']['pokeemerald.elf']['path']]
    for name, expression in expressions.items():
        command += ['-ex', f'printf "{name}=%u\\n", (unsigned int)({expression})']
    values = {name: int(value) for name, value in re.findall(
        r'^(\w+)=(\d+)$', subprocess.check_output(command, text=True), re.M)}
    if (values.keys() != expressions.keys() or values['item_size'] != 4
            or not 0 < values['bytes'] <= 1024 or values['bytes'] % 4
            or values['berries'] + values['bytes'] > 15568 or values['key'] + 4 > 3884):
        raise ValueError('Unsupported exact-build field research inventory layout')
    return values


def prepare(directory):
    directory = Path(directory).resolve()
    manifest = json.loads((directory / 'build.json').read_text())
    symbols = manifest['symbols']
    rom = Path(manifest['artifacts']['pokeemerald.gba']['path'])
    if sha256(rom.read_bytes()).hexdigest() != manifest['rom_sha256']:
        raise ValueError('ROM identity changed')
    pointers = {key: symbols[key] for key in ('gSaveBlock1Ptr', 'gSaveBlock3Ptr',
        'gSaveCounter', 'gHelixDynamicMailbox', 'gHelixTrainerSnapshot')}
    for key in ('gHelixDynamicEventRing','gHelixDynamicHistoryMailbox','gHelixSuccessorMailbox','sProgram'):
        if key in symbols:pointers[key]=symbols[key]
    research = bool(manifest.get('helix_dynamic_capabilities', 0) & (1 << 11))
    inventory = research_inventory_layout(manifest) if research else None
    if research:
        for key in ('gSaveBlock2Ptr', 'gBagPosition', 'gSpecialVar_ItemId'):
            pointers[key] = symbols[key]
    source = '''-- Only reads native state. Ordinary controls remain in e2e-control.lua.
if personalizedObserverStop then personalizedObserverStop() end
local ids={};local tick=0
local function hex(address,size)
 local out={};for i=0,size-1 do out[#out+1]=string.format('%02x',emu:read8(address+i)) end
 return table.concat(out)
end
function personalizedObserverStop()
 for _,id in ipairs(ids) do callbacks:remove(id) end;ids={}
end
ids[#ids+1]=callbacks:add('frame',function()
 tick=tick+1;if tick%6~=0 then return end
 local sb1=emu:read32(P.gSaveBlock1Ptr);local sb3=emu:read32(P.gSaveBlock3Ptr)
 if sb1<0x02000000 or sb1+15824>0x02040000 or sb3<0x02000000 or sb3+1624>0x02040000 then return end
 local file=assert(io.open(OUT..'.tmp','w'))
 file:write(string.format('{"frame":%u,"save_generation":%u,"storage":"%s","mailbox":"%s","snapshot":"%s","expedition":"%s","station":%u,"history":"%s","retirement":"%s","successor":"%s","resident":"%s"}',
 emu:currentFrame(),emu:read32(P.gSaveCounter),hex(sb1+15568,256),
 hex(P.gHelixDynamicMailbox,2408),hex(P.gHelixTrainerSnapshot,2912),hex(sb3+1484,64),emu:read8(sb1+5007),
 P.gHelixDynamicEventRing and hex(P.gHelixDynamicEventRing,1088) or '',
 P.gHelixDynamicHistoryMailbox and hex(P.gHelixDynamicHistoryMailbox,256) or '',
 P.gHelixSuccessorMailbox and hex(P.gHelixSuccessorMailbox,128) or '',
 P.sProgram and hex(P.sProgram,2384) or ''))
 file:close();os.rename(OUT..'.tmp',OUT)
end)
ids[#ids+1]=callbacks:add('stop',personalizedObserverStop)
ids[#ids+1]=callbacks:add('crashed',personalizedObserverStop)
'''
    if inventory:
        # Extend only the read-only JSON observer, never the game state or its
        # native transport. Quantities retain the engine's saved XOR key.
        source = source.replace('local file=assert(io.open(OUT',
            "local sb2=emu:read32(P.gSaveBlock2Ptr)\n"
            " if sb2<0x02000000 or sb2+3884>0x02040000 then return end\n"
            " local file=assert(io.open(OUT")
        source = source.replace(" file:close();os.rename", """ file:seek('end',-1)
 local pocket=emu:read8(P.gBagPosition+B.pocket)
 local index=pocket<5 and emu:read16(P.gBagPosition+B.cursor+2*pocket)+emu:read16(P.gBagPosition+B.scroll+2*pocket) or 65535
 file:write(string.format(',"berry_inventory":"%s","bag_key":%u,"bag_index":%u,"selected_item":%u}',hex(sb1+B.berries,B.bytes),emu:read32(sb2+B.key),index,emu:read16(P.gSpecialVar_ItemId)))
 file:close();os.rename""")
        source = 'local B={' + ','.join(k+'='+str(v) for k,v in inventory.items()) + '}\n' + source
    source = ('local P={' + ','.join(k+'='+str(v) for k,v in pointers.items()) + '}\n'
        + 'local OUT=' + json.dumps(str(directory/'personalized-state.json')) + '\n' + source)
    observer = directory/'personalized-observer.lua'
    if observer.exists() and observer.read_text() != source:
        raise ValueError('Retained observer changed')
    observer.write_text(source)
    bootstrap = directory/'bridge-bootstrap.lua'
    line = 'dofile('+json.dumps(str(observer))+')\n'
    if line not in bootstrap.read_text():
        with bootstrap.open('a') as stream:
            stream.write('\n'+line)
    return observer
