"""Bounded loopback JEV1 field recommendations, with no game effect authority."""
from __future__ import annotations

import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import time

from companion.decisions import Candidate, DecisionContext, DecisionRequest, DecisionService, DecisionError
from companion.jev_coach import selected_provider
from companion.jev_snapshot import MOVE_FACTS, KNOWLEDGE_POLICY, CATALOG_KNOWLEDGE_POLICY, OPTIONAL_OPPONENTS
from game_agents.public_lore import validate_public_value

MAGIC = 0x3146564A
LEASE_MAGIC = 0x314C464A
DESCRIPTOR = (MAGIC, 1, 80, 48, 16, 76, 44, 24, 28, 36, 38, 60, 64, 90, 18, 64)
WIRE_LIMIT = 512
LEASE_SECONDS = .4
POLICY = 'helix-field-advice-v1'
CANDIDATES = {
    1: ('observe_water', 'Observe water; the accepted companion has aquatic habits.', 'Observe a água; o companheiro tem hábitos aquáticos.'),
    2: ('approach_signal', 'Approach the signal; the accepted companion notices signals.', 'Aproxime-se do sinal; o companheiro percebe sinais.'),
    3: ('stay_close', 'Stay close together; this does not complete an observation.', 'Fiquem por perto; isto não conclui uma observação.'),
    4: ('wait', 'Wait together; the observations remain open.', 'Aguardem juntos; as observações continuam abertas.'),
    5: ('controlled_sheltered', 'Compare sheltered conditions to prepare a stable marker.', 'Compare condições abrigadas para preparar um marcador estável.'),
    6: ('controlled_exposed', 'Compare exposed conditions to prepare a change sensor.', 'Compare condições expostas para preparar um sensor de mudança.'),
    7: ('prepared_pair', 'Only NAUTIL and REVA form a prepared native project. Birth remains blocked.', 'Só NAUTIL e REVA têm um projeto nativo preparado. O nascimento segue bloqueado.'),
    9: ('quiet_garden', 'Quiet Garden is installed and unfinished; LIA can explain its next step.', 'O Jardim da Vazante está instalado e inacabado; LIA explica a próxima etapa.'),
    10: ('night_expedition', 'The night expedition is installed and unfinished; MIRA can explain its next step.', 'A expedição noturna está instalada e inacabada; MIRA explica a próxima etapa.'),
}
for _slot in range(4):
    CANDIDATES[11+_slot] = (f'opponent_move:{_slot}', 'Choose this legal move using the supplied public facts.',
                          'Escolha este golpe legal usando os fatos públicos disponíveis.')
MASKS = {1: 26, 2: 28, 3: 96, 4: 128, 5: 1536, 6: 0x7800, 7: 0x7800}
STYLES = {0: 'tutor', 1: 'cautious', 2: 'aggressive', 3: 'tactical'}
STYLE_OBJECTIVES = {
    0: 'Teach a visible mechanic with a legal move; prefer variety when useful.',
    1: 'Prefer survival and reversible defensive setup when the public state supports it.',
    2: 'Prefer immediate pressure with a legal damaging move when the public state supports it.',
    3: 'Use the public move effects and visible stat stages to select a useful legal response.',
}


def fnv(data: bytes) -> int:
    result = 2166136261
    for byte in data:
        result = ((result ^ byte) * 16777619) & 0xffffffff
    return result


def decode_snapshot(raw: bytes) -> dict:
    if type(raw) is not bytes or len(raw) != 80:
        raise ValueError('field_snapshot_size')
    seq, magic, version, size, request, frame, deadline, state, candidates = struct.unpack_from('<IIHH5I', raw)
    revision, garden, kind, mask, fallback, recipe, condition, flags, policy, status = struct.unpack_from('<10H', raw, 32)
    namespace, profile, session, epoch, reserved, reserved2, end = struct.unpack_from('<7I', raw, 52)
    if (magic != MAGIC or version != 1 or size != 80 or not seq or seq & 1 or seq != end
            or reserved or reserved2 or status not in (0, 1)):
        raise ValueError('field_snapshot_identity')
    if status == 0:
        if any(raw[12:76]): raise ValueError('invalid_inactive_snapshot')
    else:
        if (kind not in MASKS or not request or not 0 < deadline-frame <= 90 or recipe not in (1, 2)
                or (policy != 1 and not (policy == 2 and kind in (6, 7))) or not mask or mask & ~MASKS[kind] or fallback not in CANDIDATES
                or not mask & 1 << fallback or not session or not epoch
                or kind in (6,7) and (deadline-frame > 30 or flags or condition or garden)
                or candidates != fnv(struct.pack('<3H', policy, kind, mask)) or condition > 2 or flags > 127):
            raise ValueError('field_unsupported_candidates')
        if kind in (1, 2) and (not flags & 1 or mask != MASKS[kind]):
            raise ValueError('field_habit_unavailable')
        if kind == 3 and (not flags & 64 or flags & 8 or mask != MASKS[kind]):
            raise ValueError('field_control_unavailable')
        if kind == 4 and (recipe != 1 or mask != MASKS[kind]):
            raise ValueError('field_pair_unavailable')
    return dict(sequence=seq, request_id=request, frame=frame, deadline=deadline, state_hash=state,
        candidate_hash=candidates, revision=revision, garden_raw=garden, kind=kind, mask=mask,
        fallback=fallback, recipe=recipe, condition=condition, flags=flags, policy=policy, status=status,
        namespace=namespace, profile=profile, session_tag=session, epoch=epoch, wire_sha256=sha256(raw).hexdigest())


def decode_battle_tail(raw: bytes, snapshot: dict) -> dict:
    if type(raw) is not bytes or len(raw) != 64 or snapshot['kind'] not in (6,7):
        raise ValueError('field_battle_tail_size')
    battler,style,player_mask,opponent_mask,turn,opponent_identity=struct.unpack_from('<4B2H',raw)
    catalog = snapshot.get('policy', 1) == 2
    if (battler != (1 if snapshot['kind']==6 else 0) or style not in STYLES or snapshot['kind']==7 and style!=0 or (opponent_identity not in OPTIONAL_OPPONENTS if catalog else opponent_identity != 0) or not player_mask or player_mask & ~15
            or not opponent_mask or opponent_mask & ~15 or snapshot['mask'] != (opponent_mask if battler==1 else player_mask) << 11):
        raise ValueError('field_battle_tail_scope')
    mons=[]
    for index,mask in enumerate((player_mask,opponent_mask)):
        offset=8+28*index
        hp,max_hp=struct.unpack_from('<2H',raw,offset)
        moves=list(struct.unpack_from('<4H',raw,offset+4));pp=list(raw[offset+12:offset+16])
        stages=list(struct.unpack_from('<8b',raw,offset+16))
        last_move,reserved=struct.unpack_from('<2H',raw,offset+24)
        if (not 0<hp<=max_hp or reserved or any(not 0<=stage<=12 for stage in stages)
                or any(move and move not in MOVE_FACTS for move in moves)
                or last_move and last_move not in MOVE_FACTS
                or mask != sum(1<<slot for slot,move in enumerate(moves) if move and pp[slot])):
            raise ValueError('field_battle_tail_public_state')
        mons.append({'hp':hp,'max_hp':max_hp,'moves':[dict(slot=slot,move_id=move,pp=pp[slot],
            legal=bool(mask & 1<<slot),**MOVE_FACTS[move]) for slot,move in enumerate(moves) if move],
            'stages':stages,'last_observed_move':last_move})
    if catalog and tuple(move['move_id'] for move in mons[1]['moves']) != OPTIONAL_OPPONENTS[opponent_identity]['moves']:
        raise ValueError('field_optional_opponent_kit')
    return {'style':STYLES[style],'style_objective':STYLE_OBJECTIVES[style] if battler else 'Explain one useful legal player move from the supplied public facts.','turn':turn,
            'player':mons[0],'opponent':mons[1], 'knowledge_policy':CATALOG_KNOWLEDGE_POLICY if catalog else KNOWLEDGE_POLICY,
            'limitations':'No simulated outcomes, unseen future choice, or random state are supplied.'}


def make_request(snapshot: dict, *, build: str, branch: str, session: str, battle: dict | None = None) -> DecisionRequest:
    if snapshot['status'] != 1: raise ValueError('field_inactive')
    kind, recipe = snapshot['kind'], snapshot['recipe']
    public = {'policy': POLICY, 'domain': {1:'water_habit',2:'signal_habit',3:'controlled_experiment',4:'breeding_plan',5:'regional_offer',6:'practice_opponent',7:'player_move_advice'}[kind],
              'source': 'native_allowlisted_snapshot', 'founder': 'NAUTIL' if recipe == 1 else 'FERRO',
              'no_effect_authority': True}
    if kind in (1,2):
        public['accepted_habits'] = dict(aquatic=(82,76)[recipe-1],signal=(81,57)[recipe-1],
            social=(67,42)[recipe-1],curiosity=(73,58)[recipe-1])
    elif kind == 3:
        public['result'] = 'inconclusive_single_reading'
        public['available_prepared_samples'] = 1
    elif kind == 4:
        public['parent_habits'] = {'NAUTIL': {'night':65,'social':67},'REVA':{'night':76,'social':37}}
        public['child_habits'] = 'unknown'
        public['birth'] = 'blocked'
    elif kind in (6,7):
        if battle is None: raise ValueError('field_battle_tail_missing')
        public['battle'] = battle
    else:
        # Public facts only. Raw flags, namespace, profiles and save hashes do
        # not become model context. Hidden author lore is never loaded here.
        public['night_started'] = bool(snapshot['flags'] & 1)
        public['night_field_used'] = bool(snapshot['flags'] & 32)
        public['garden_started'] = bool(snapshot['garden_raw'])
    candidates=[]
    for code, (identifier,en,pt) in CANDIDATES.items():
        if snapshot['mask'] & 1 << code:
            facts={'native_id':code,'policy':POLICY,'available':True}
            if kind in (6,7):
                move=next((move for move in battle['opponent' if kind==6 else 'player']['moves'] if move['slot']==code-11 and move['legal']),None)
                if move is None: raise ValueError('field_battle_candidate_unavailable')
                if kind==7:identifier=f'player_move:{code-11}'
                facts['move']=move
                en=f"Choose {move['name_en']} using the supplied public facts."
                pt=f"Escolha {move['name_pt']} usando os fatos públicos disponíveis."
            candidates.append(Candidate(identifier, facts, en, pt))
    validate_public_value(public)
    context=DecisionContext(build_id=build,abi=1,policy_id=POLICY,
        player_id='field-'+format(snapshot['namespace'],'08x'),save_branch=branch,session=session,
        epoch=snapshot['epoch'],request_id=snapshot['request_id'],scope='battle' if kind in (6,7) else 'quest',
        scope_id='practice-opponent' if kind==6 else 'player-advice' if kind==7 else 'field-'+str(kind),revision=snapshot['revision'])
    # The opaque context commitment is a binding, not narration/model lore.
    public['native_snapshot_commitment']=snapshot['wire_sha256']
    public['native_state_commitment']=format(snapshot['state_hash'],'08x')
    public['native_candidates_commitment']=format(snapshot['candidate_hash'],'08x')
    fallback=f"player_move:{snapshot['fallback']-11}" if kind==7 else CANDIDATES[snapshot['fallback']][0]
    return DecisionRequest.create(context,public,candidates,fallback)


def encode_reply(snapshot: dict, selected: str, source: str) -> bytes:
    codes = {item[0]:code for code,item in CANDIDATES.items()}
    if snapshot['kind']==7:codes={f'player_move:{slot}':slot+11 for slot in range(4)}
    code=codes.get(selected,0)
    if not code or not snapshot['mask'] & 1 << code: raise ValueError('field_illegal_choice')
    origin={'fixture':1,'openrouter':2,'fallback':0,'native':0}.get(source)
    if origin is None: raise ValueError('field_invalid_source')
    return struct.pack('<IIHH5IHH3I',2,MAGIC,1,48,snapshot['request_id'],snapshot['state_hash'],
        snapshot['candidate_hash'],snapshot['deadline'],snapshot['sequence'],code,origin,
        snapshot['session_tag'],snapshot['epoch'],2)


class FieldServer:
    def __init__(self, build: str, branch: str, directory: Path, provider=None):
        if not re.fullmatch('[0-9a-f]{64}',build) or not re.fullmatch('[A-Za-z0-9_.:-]{1,64}',branch):
            raise ValueError('field_invalid_scope')
        self.build,self.branch=build,branch
        Path(directory).mkdir(parents=True,exist_ok=True)
        self.service=DecisionService(Path(directory)/'field-decisions.sqlite',provider)
        self.active=None
        self.clear()

    def clear(self):
        self.service.invalidate()
        self.transport=self.request=self.ticket=self.snapshot=None
        self.last_frame=self.last_sequence=None
        self.received=0
        self.delivered=False

    def ingest(self,line:bytes):
        if type(line) is not bytes or len(line)>WIRE_LIMIT or not line.endswith(b'\n') or b'\n' in line[:-1]:
            raise ValueError('field_wire_framing')
        parts=line[:-1].decode('ascii').split('|')
        if (len(parts) not in (6,7,8) or parts[0]!='JEV1' or parts[1] not in ('FIELD','FIELD_IDLE') or parts[2]!=self.build
                or not re.fullmatch('[0-9a-f]{32}',parts[3]) or not re.fullmatch('[0-9]{1,10}',parts[4])
                or not re.fullmatch('[0-9]{1,10}',parts[5])
                or parts[1]=='FIELD' and (len(parts) not in (7,8) or not re.fullmatch('[0-9a-f]{160}',parts[6]))
                or parts[1]=='FIELD_IDLE' and len(parts)!=6):
            raise ValueError('field_wire_identity')
        epoch,frame=int(parts[4]),int(parts[5]);transport=(parts[3],epoch)
        if not 0<epoch<=0xffffffff or not 0<=frame<=0xffffffff or self.transport not in (None,transport):
            raise ValueError('field_transport_changed')
        if self.last_frame is not None and frame<=self.last_frame: raise ValueError('field_frame_rollback')
        if parts[1]=='FIELD_IDLE':
            self.service.invalidate();self.request=self.ticket=self.snapshot=None;self.delivered=False
            self.transport,self.last_frame=transport,frame;self.received=time.monotonic();return
        snapshot=decode_snapshot(bytes.fromhex(parts[6]))
        battle=None
        if snapshot['kind'] in (6,7):
            if len(parts)!=8 or not re.fullmatch('[0-9a-f]{128}',parts[7]): raise ValueError('field_battle_tail_missing')
            battle=decode_battle_tail(bytes.fromhex(parts[7]),snapshot)
        elif len(parts)!=7:raise ValueError('field_battle_tail_unexpected')
        if self.last_sequence is not None and snapshot['sequence']<self.last_sequence: raise ValueError('field_sequence_rollback')
        self.transport,self.last_frame,self.last_sequence=transport,frame,snapshot['sequence']
        self.received=time.monotonic()
        if snapshot['status']==0:
            self.service.invalidate();self.request=self.ticket=self.snapshot=None;self.delivered=False;return
        if snapshot['epoch']!=epoch or snapshot['session_tag']!=fnv(parts[3].encode()):
            raise ValueError('field_native_lease_mismatch')
        request=make_request(snapshot,build=self.build,branch=self.branch,session=parts[3],battle=battle)
        if self.request is None or self.request.payload_hash!=request.payload_hash:
            self.service.invalidate();self.request=request;self.ticket=self.service.submit(request);self.delivered=False
        self.snapshot=snapshot

    def response(self):
        if self.request is None or self.delivered: return None
        if time.monotonic()-self.received>LEASE_SECONDS:
            self.service.invalidate();self.request=self.ticket=self.snapshot=None;return None
        result=self.service.poll(self.ticket,self.request)
        if result is None: return None
        raw=encode_reply(self.snapshot,result.selected_id,result.source)
        self.delivered=True
        return ('JEV1|FIELD_RESULT|'+self.build+'|'+self.transport[0]+'|'+str(self.transport[1])+'|'+raw.hex()+'\n').encode()

    async def connection(self,reader,writer):
        if self.active is not None:
            writer.close();await writer.wait_closed();return
        self.active=writer;self.clear()
        try:
            while True:
                line=await asyncio.wait_for(reader.readline(),LEASE_SECONDS)
                if not line:break
                self.ingest(line)
                reply=self.response()
                if reply:
                    writer.write(reply);await asyncio.wait_for(writer.drain(),.15)
        except (TimeoutError,ValueError,UnicodeError,DecisionError,ConnectionError,asyncio.LimitOverrunError):
            pass
        finally:
            self.clear();self.active=None;writer.close()
            try:await writer.wait_closed()
            except ConnectionError:pass


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--build-manifest',type=Path,required=True)
    p.add_argument('--save-branch',required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--port',type=int,default=8793)
    p.add_argument('--mode',choices=('fixture','openrouter'),default='fixture')
    p.add_argument('--model');p.add_argument('--deadline',type=float);p.add_argument('--max-calls',type=int)
    p.add_argument('--max-input-tokens',type=int);p.add_argument('--max-total-usd',type=float)
    p.add_argument('--reserve-per-call-usd',type=float);p.add_argument('--budget-id')
    return p


async def run(args):
    provider=selected_provider(args)
    if not 1024<=args.port<=65535:raise ValueError('field_invalid_port')
    if args.mode=='openrouter' and args.deadline>1.2:raise ValueError('field_deadline_exceeds_native_budget')
    manifest=json.loads(args.build_manifest.read_bytes())
    for name,key in [('pokeemerald.gba','rom_sha256'),('pokeemerald.elf','elf_sha256')]:
        if sha256(Path(manifest['artifacts'][name]['path']).read_bytes()).hexdigest()!=manifest[key]:
            raise ValueError('field_build_artifact_mismatch')
    args.output.mkdir(parents=True,exist_ok=True);args.output.chmod(0o700)
    server=FieldServer(manifest['rom_sha256'],args.save_branch,args.output,provider)
    endpoint=await asyncio.start_server(server.connection,'127.0.0.1',args.port,limit=WIRE_LIMIT)
    print(f'{args.mode} field advice on loopback port {args.port}',flush=True)
    try:
        async with endpoint:await endpoint.serve_forever()
    finally:
        server.clear();server.service.close()


def main():
    args=parser().parse_args()
    try:asyncio.run(run(args))
    except KeyboardInterrupt:pass


if __name__=='__main__':main()
