"""Exact, read-only TXS1 context supplement; never a gameplay effect channel."""
from dataclasses import dataclass
from hashlib import sha256
import struct
from game_agents.trainer_context import DeclaredPlaystyle,Inventory,InventoryEntry,JevContext,Pocket,TrainerGameContext,require

WIRE_SIZE=2244
EXTRAS_SIZE=268
EXTRAS_DESCRIPTOR=(0x31585448,1,268,64,50,4,264,16,32,36,48,31)


def verify_extras_descriptor(raw):
    require(type(raw) is bytes and len(raw)==48 and struct.unpack('<12I',raw)==EXTRAS_DESCRIPTOR,'unsupported_trainer_extras_descriptor')


@dataclass(frozen=True)
class TrainerExtras:
    snapshot_sequence:int
    trainer_id:int
    save_generation:int
    native_frame:int
    soul:int|None
    training_eligible:bool|None
    coins:int|None
    pc:Pocket|None
    store_id:str
    observation_sha256:str


def decode_extras(raw,snapshot):
    require(type(raw) is bytes and len(raw)==EXTRAS_SIZE,'trainer_extras_size')
    publication,magic,version,size,seq,trainer,generation,frame,soul,coins,count,available=struct.unpack_from('<12I',raw)
    require(publication>0 and publication%2==0 and struct.unpack_from('<I',raw,264)[0]==publication
        and (magic,version,size)==(0x31585448,1,268) and available<=31
        and (seq,trainer,generation)==(snapshot.sequence,snapshot.trainer_id,snapshot.save_counter)
        and raw[48:64].hex()==snapshot.storage.store_id,'trainer_extras_binding')
    require((1<=soul<=3 if available&1 else soul==0) and (coins<=9999 if available&2 else coins==0)
        and (count==50 if available&4 else count==0) and (not available&16 or available&8),'invalid_trainer_extras')
    entries=[]
    for index in range(50):
        item,quantity=struct.unpack_from('<HH',raw,64+index*4)
        require((item==0)==(quantity==0) and quantity<=999 and (available&4 or item==quantity==0),'invalid_pc_inventory')
        if item:entries.append(InventoryEntry(slot=index,item_id=item,quantity=quantity))
    return TrainerExtras(seq,trainer,generation,frame,soul if available&1 else None,
        bool(available&16) if available&8 else None,coins if available&2 else None,
        Pocket(pocket='pc',capacity=50,entries=tuple(entries)) if available&4 else None,raw[48:64].hex(),sha256(raw).hexdigest())


@dataclass(frozen=True)
class TrainerSupplement:
    extras:TrainerExtras|None
    jev:JevContext|None
    unavailable:tuple[str,...]
    observation_sha256:str
    capture_frame:int


def decode_supplement(raw,snapshot,*,native_epoch):
    from companion import jev_r5_snapshot
    from companion.jev_replay_context import public_committed_events
    require(type(raw) is bytes and len(raw)==WIRE_SIZE,'trainer_supplement_size')
    h=struct.unpack_from('<8I',raw)
    require(h[:3]==(0x31535854,1,WIRE_SIZE) and h[3]==snapshot.sequence and h[4]==native_epoch
        and h[4]>0 and h[6]<=7 and h[7]==0 and raw[32:48].hex()==snapshot.storage.store_id
        and not any(raw[48:64]),'trainer_supplement_binding')
    flags=h[6];extra_raw,jev_raw,replay_raw=raw[64:332],raw[332:528],raw[528:2244]
    for enabled,part in ((flags&1,extra_raw),(flags&2,jev_raw),(flags&4,replay_raw)):
        require(enabled or not any(part),'nonzero_unavailable_supplement')
    extras=decode_extras(extra_raw,snapshot) if flags&1 else None
    missing=[]
    if extras is None:missing.extend(('preferences.native_soul','inventory.coins','inventory.pc'))
    elif extras.soul is None:missing.append('preferences.native_soul')
    wire=None;replay=None
    if flags&2:
        try:
            jev_r5_snapshot.decode_snapshot(jev_raw)
            wire=jev_raw.hex()
        except ValueError:missing.append('jev.snapshot_unsupported')
    else:missing.append('jev.snapshot_unavailable')
    if flags&4:
        try:
            public_committed_events(replay_raw,snapshot.build_sha256)
            replay=replay_raw.hex()
        except ValueError:missing.append('jev.replay_unsupported')
    else:missing.append('jev.replay_unavailable')
    # TGX1 is a field/project capture. Even a coherent retained battle snapshot
    # is not allowed to replace the actual current party or claim a live menu.
    jev=None if wire is None and replay is None else JevContext(
        snapshot_sha256=None if wire is None else sha256(jev_raw).hexdigest(),snapshot_wire_hex=wire,
        replay_ring_hex=replay,build_sha256=snapshot.build_sha256,decoder='jev-r5',current_state_available=False)
    missing.append('jev.current_battle_state')
    missing.append('jev.forecast_report')
    return TrainerSupplement(extras,jev,tuple(missing),sha256(raw).hexdigest(),h[5])


def apply_supplement(context,supplement):
    require(isinstance(context,TrainerGameContext) and isinstance(supplement,TrainerSupplement),'trainer_supplement_required')
    values={name:getattr(context,name) for name in type(context).model_fields}
    missing=list(context.unavailable_fields)
    domains=list(context.unavailable_domains)
    extras=supplement.extras
    if extras is not None:
        inventory=context.inventory
        require(inventory is not None,'supplement_inventory_required')
        pockets=inventory.pockets if extras.pc is None else tuple(p for p in inventory.pockets if p.pocket!='pc')+(extras.pc,)
        values['inventory']=Inventory(money=inventory.money,coins=extras.coins,pockets=pockets,
            prepared_samples=inventory.prepared_samples,tools=inventory.tools)
        for field,available in (('inventory.coins',extras.coins is not None),('inventory.pc',extras.pc is not None)):
            if available and field in missing:missing.remove(field)
        if extras.soul is not None:
            values['declared_playstyle']=DeclaredPlaystyle(value={1:'curious',2:'caring',3:'unhurried'}[extras.soul],
                observation_sha256=extras.observation_sha256)
            if 'preferences' in domains:domains.remove('preferences')
        if extras.training_eligible is True and context.progress is not None:
            values['progress']=context.progress.model_copy(update={'equipment':tuple(dict.fromkeys(context.progress.equipment+('training_available',)))})
        elif extras.training_eligible is None:
            missing.append('progress.training_eligibility')
        if extras.training_eligible is not None and 'progress.training_eligibility' in missing:
            missing.remove('progress.training_eligibility')
    values['jev']=supplement.jev
    if supplement.jev is not None and 'jev' in domains:domains.remove('jev')
    values['unavailable_domains']=tuple(domains)
    values['unavailable_fields']=tuple(dict.fromkeys(missing+list(supplement.unavailable)))
    return TrainerGameContext.model_validate(values)
