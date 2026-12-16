"""Public committed replay projection, including the existing r5 training policy.

The historical tutorial decoder stays unchanged. Its ring/event ABI is reused;
r5 records are decoded through the existing strict public r5 snapshot adapter.
No native AI choice, RNG or uncommitted opponent action is read.
"""
from hashlib import sha256
import re
import struct
from companion.jev_replay import CAPACITY,EVENT_SIZE,MAGIC,RING_SIZE,decode_ring
from companion.jev_r5_snapshot import decode_snapshot,legal_candidates
from game_agents.jev_gameplay import ReplayEvent
from game_agents.trainer_context import require


def public_committed_events(raw,build):
    try:
        return tuple(row['event'] for row in decode_ring(raw,build)['events'])
    except ValueError:
        pass
    require(type(raw) is bytes and len(raw)==RING_SIZE and re.fullmatch('[a-f0-9]{64}',build),'invalid_public_replay')
    sequence,magic,serial,count,size=struct.unpack_from('<IIIHH',raw)
    require(sequence>0 and sequence%2==0 and sequence==struct.unpack_from('<I',raw,1712)[0]
        and magic==MAGIC and size==RING_SIZE and count==min(serial,CAPACITY),'invalid_public_replay')
    result=[];previous=None
    for expected in range(serial-count+1,serial+1):
        at=16+(expected-1)%CAPACITY*EVENT_SIZE;record=raw[at:at+EVENT_SIZE]
        before=decode_snapshot(record[:196])
        stored,own,opposing,own_hp,opposing_hp,turn_after,outcome,complete=struct.unpack_from('<I5H2B',record,196)
        require(stored==expected and complete==1 and before['status']==1 and before['battle_epoch']>0
            and outcome in (0,1,2,3) and turn_after==before['turn']+(outcome==0)
            and own_hp<=before['battlers'][0]['max_hp'] and opposing_hp<=before['battlers'][1]['max_hp']
            and (not outcome or not own_hp or not opposing_hp),'incomplete_public_replay')
        chosen=[]
        for side,move,mask in ((0,own,before['legal_mask']),(1,opposing,before['opponent_legal_mask'])):
            slots=[i for i,value in enumerate(before['battlers'][side]['moves']) if value==move and mask&(1<<i)]
            require(len(slots)==1,'illegal_public_replay_action');chosen.append(f'move:{slots[0]}')
        if previous is not None:
            epoch,turn,last_outcome=previous
            require(before['battle_epoch']>epoch or before['battle_epoch']==epoch and before['turn']>turn and not last_outcome,
                    'public_replay_rollback')
        previous=(before['battle_epoch'],before['turn'],outcome)
        observed='both_faint' if own_hp==opposing_hp==0 else 'self_faints' if own_hp==0 else 'opponent_faints' if opposing_hp==0 else 'neither'
        result.append(ReplayEvent(event_id=f'event:{stored}',battle_id=f'battle:{before["battle_epoch"]}',turn=before['turn'],
            build_sha256=build,before_sha256=sha256(record[:196]).hexdigest(),after_sha256=sha256(record[196:]).hexdigest(),
            legal_action_ids=tuple(c['id'] for c in legal_candidates(before)),chosen_action_id=chosen[0],observed_result=observed))
    return tuple(result)
