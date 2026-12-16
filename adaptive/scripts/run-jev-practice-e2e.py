"""Verify the separate practice encounter with normal controls and normal saves."""
from pathlib import Path
import argparse
import importlib.util
import json
import struct
import time
import zlib
from urllib.request import Request, urlopen

spec=importlib.util.spec_from_file_location('jev_routes',Path(__file__).with_name('run-jev-e2e.py'))
routes=importlib.util.module_from_spec(spec);spec.loader.exec_module(routes)


def decode_practice(raw_hex,view,stamp=0):
    raw=bytes.fromhex(raw_hex)
    if len(raw)!=40 or type(view) is not list or len(view)!=10 or any(type(x) is not int or not 0<=x<=65535 for x in view):
        raise ValueError('Practice observer ABI mismatch')
    if type(stamp) is str:
        stamp_raw=bytes.fromhex(stamp)
        if len(stamp_raw)!=4:raise ValueError('Exercise stamp size differs')
        stamp=struct.unpack('<I',stamp_raw)[0]
    if type(stamp) is not int or not 0<=stamp<=0xffffffff:raise ValueError('Exercise stamp differs')
    completed,wins,losses,draws=struct.unpack_from('<4H',raw,4)
    exercise_valid=(raw[2]==2 and stamp and raw[13] in (1,2,3) and 1<=raw[14]<=4 and raw[15]<=4
        and (raw[13]==3)==(raw[15]==0) and (raw[13]!=1 or raw[14]==raw[15]) and (raw[13]!=2 or raw[14]!=raw[15]))
    if any(raw) and (struct.unpack_from('<H',raw)[0]!=0x4850 or raw[2] not in (1,2) or raw[3]>3
            or not completed or completed!=wins+losses+draws or raw[12] not in (1,2,3)
            or not (wins,losses,draws)[raw[12]-1] or (raw[2]==1 and any(raw[13:16])) or (raw[2]==2 and not exercise_valid)
            or zlib.crc32(raw[:36]+(struct.pack('<I',stamp) if raw[2]==2 else b''))!=struct.unpack_from('<I',raw,36)[0]):
        raise ValueError('Practice CRC, version or outcome counters differ')
    return dict(raw=raw.hex(),version=raw[2],exercise_stamp=stamp,exercise_result=raw[13],goal_slot=raw[14]-1,observed_slot=raw[15]-1,style=raw[3],completed=completed,wins=wins,losses=losses,draws=draws,outcome=raw[12],view=view)


def native_exercise_offer_ready(observed,selection):
    """Read-only transport check; the native menu remains the acceptance proof."""
    try:
        context=bytes.fromhex(observed['exercise_context'])
        offer=bytes.fromhex(observed['exercise_offer'])
        lease=bytes.fromhex(observed['exercise_lease'])
        if (len(context)!=64 or len(offer)!=96 or len(lease)!=16 or not selection
                or selection.get('phase')!='offered'):
            return False
        seq=struct.unpack_from('<I',context)[0]
        if (not seq or seq&1 or seq!=struct.unpack_from('<I',context,60)[0]
                or struct.unpack_from('<IHH',context,4)!=(0x3158454a,1,64)
                or struct.unpack_from('<H',context,42)[0]!=1
                or struct.unpack_from('<IIHH',offer)!=(2,0x3158454a,1,96)
                or struct.unpack_from('<I',offer,92)[0]!=2 or any(offer[84:92])
                or offer[12:42]!=context[12:42]):
            return False
        session,epoch,counter,magic=struct.unpack('<4I',lease)
        if (not counter or magic!=0x314c5845 or (session,epoch)!=struct.unpack_from('<2I',context,12)):
            return False
        chosen=selection['offer']
        expected=struct.pack('<H4I4H',chosen['style'],chosen['eventSerial'],chosen['battleEpoch'],chosen['stateHash'],
            chosen['eventFNV'],chosen['goalSlot'],chosen['originalSlot'],chosen['opposedSlot'],chosen['source'])
        expected+=bytes.fromhex(chosen['evidenceTagHex'])
        return len(expected)==42 and offer[42:84]==expected
    except (KeyError,TypeError,ValueError,struct.error):
        return False


def decode_tactics(raw_hex):
    raw=bytes.fromhex(raw_hex)
    if len(raw)!=40:raise ValueError('Tactics observer ABI mismatch')
    fields=('magic','version','active','available','source','slot','move','pp','power','epoch','revision','state_hash','shown','language','exit')
    result=dict(zip(fields,struct.unpack('<I8H4I2H',raw)))
    if any(raw) and (result['magic']!=0x31544148 or result['version']!=1 or result['active']>1
            or result['available']>1 or result['source'] not in (1,2,3,4) or result['language']>1
            or result['exit']>3 or result['available'] and (result['slot']>3 or not result['pp']
            or result['move'] not in (33,45,55,93,106,129) or result['power']>999)):
        raise ValueError('Tactics identity or selected move fields differ')
    return result


def decode_forecast(raw_hex):
    raw=bytes.fromhex(raw_hex)
    if len(raw)!=104:raise ValueError('Forecast observer ABI mismatch')
    active,status,page,opponent=struct.unpack_from('<4H',raw)
    if active>1 or status>3 or page>4 or opponent>3 or not active and any(raw):
        raise ValueError('Forecast display fields differ')
    result=dict(raw=raw.hex(),active=active,status=status,page=page,opponent_slot=opponent)
    sample=raw[8:]
    if status!=1:
        if any(sample):raise ValueError('Unavailable forecast has sample data')
        return result
    sequence,magic,version,size=struct.unpack_from('<IIHH',sample)
    keys=('request_id','battle_epoch','revision','state_hash','snapshot_sequence','deadline_frame','session_tag','adapter_epoch')
    data=dict(zip(keys,struct.unpack_from('<8I',sample,12)))
    own,foe,reply_status,n=struct.unpack_from('<4H',sample,44)
    counts=struct.unpack_from('<4H',sample,52)
    ranges=struct.unpack_from('<4H',sample,60)
    if (not sequence or sequence&1 or sequence!=struct.unpack_from('<I',sample,92)[0]
            or magic!=0x3143464a or version!=1 or size!=96 or reply_status!=1
            or any(not value for value in data.values())
            or own>3 or foe!=opponent or not 1<=n<=256 or sum(counts)!=n
            or ranges[0]>ranges[1] or ranges[2]>ranges[3] or max(ranges)>999
            or not any(sample[68:84]) or any(sample[84:92])):
        raise ValueError('Forecast sample identity, counts or ranges differ')
    data.update(self_slot=own,opponent_slot=foe,n=n,
                counts=dict(zip(('neither','player_only','opponent_only','both'),counts)),
                self_hp_loss=list(ranges[:2]),opponent_hp_loss=list(ranges[2:]),evidence_tag=sample[68:84].hex())
    result['sample']=data
    return result


def decode_opponent(values):
    if type(values) is not list or len(values)!=12 or any(type(x) is not int or not 0<=x<=65535 for x in values):
        raise ValueError('Opponent observer ABI mismatch')
    keys=('version','style','source','result','slot','move','target','legal_mask','reason','turn','count','reserved')
    result=dict(zip(keys,values))
    if any(values) and (result['version']!=1 or result['style']>3 or result['source']>4
            or result['result'] not in (1,2,3) or result['legal_mask']&~15 or result['reserved']
            or result['result']==1 and (result['slot']>3 or not result['legal_mask']&(1<<result['slot'])
                or result['source'] not in (0,1,3) or not result['count'] or result['target']>3
                or result['move'] not in (33,45,55,93,106,129))
            or result['result']==2 and result['source']!=2
            or result['result']==3 and result['source']!=4):
        raise ValueError('Opponent style, source or legal proposal differs')
    return result


def advance_sfc32(raw, steps):
    """Read-only reproduction of pinned random.c's STREAM1 state transition."""
    if len(raw)!=16 or type(steps) is not int or not 0<=steps<=108003:
        raise ValueError('SFC32 audit extent or step bound differs')
    a,b,c,counter=struct.unpack('<4I',raw)
    for _ in range(steps):
        result=(a+b+counter)&0xffffffff
        a=b^(b>>9);b=(c*9)&0xffffffff
        c=(result+((c<<21)|(c>>11)))&0xffffffff
        counter=(counter+1)&0xffffffff
    return struct.pack('<4I',a,b,c,counter)


def compare_native_audits(before, after):
    """Conserve battle inputs; account for vanilla RNG advances during waiting.

    VBlankIntr and VBlankCB_Battle each advance STREAM1. The waiting action
    selector also samples it once per main-loop iteration. Emulator frame
    boundaries can straddle these calls, and a main loop can miss a frame.
    The observed full state must follow exactly its counter-indicated steps;
    call rate is bounded by these native paths, not forced to RNG equality.
    """
    if set(before)!=set(after):raise AssertionError('Native audit fields differ')
    first,last=before.get('_frame'),after.get('_frame')
    if type(first) is not int or type(last) is not int or not 0<=last-first<=36000:
        raise AssertionError('Native audit frame interval differs')
    frames=last-first
    for key in before:
        if key not in ('_frame','gRngValue') and before[key]!=after[key]:
            raise AssertionError('Native audit changed '+key)
    try:
        initial=bytes.fromhex(before['gRngValue']);final=bytes.fromhex(after['gRngValue'])
        secondary=bytes.fromhex(before['gRng2Value'])
    except (KeyError,TypeError,ValueError) as error:
        raise AssertionError('Native audit RNG fields missing or malformed') from error
    if len(initial)!=16 or len(final)!=16 or len(secondary)!=16:
        raise AssertionError('Native audit RNG ABI differs')
    steps=(struct.unpack_from('<I',final,12)[0]-struct.unpack_from('<I',initial,12)[0])&0xffffffff
    lower,upper=max(0,2*frames-2),3*frames+3
    if not lower<=steps<=upper:
        raise AssertionError('Primary RNG calls incompatible with native menu frame interval')
    if advance_sfc32(initial,steps)!=final:
        raise AssertionError('Primary RNG does not follow the exact native SFC32 transition')
    return {'frame_delta':frames,'primary_steps':steps,'primary_exact_transition':True,
            'primary_nominal_steps':3*frames,'primary_steps_minus_nominal':steps-3*frames,
            'primary_calls_per_frame':steps/frames if frames else None,
            'allowed_primary_step_range':[lower,upper],'secondary_unchanged':True,
            'rate_scope':'Native VBlank and waiting turn-selection calls; no attribution of individual calls to UI.'}


def opening_cross(state):
    raw=bytes.fromhex(state['helixCross']['raw'])
    if len(raw)!=20 or state.get('helixCrossAdmissionReleased')!=0:
        raise ValueError('Cross ABI/admission differs')
    if any(raw) and (struct.unpack_from('<H',raw)[0]!=0xc048 or raw[2:4]!=bytes((1,1))
            or struct.unpack_from('<3I',raw,4)!=(0,0,125)
            or zlib.crc32(raw[:16])!=struct.unpack_from('<I',raw,16)[0]):
        raise ValueError('Expected absent or initialized-only cross, with no birth/reward')
    return raw.hex()


class PracticeRun(routes.FieldRun):
    def __init__(self,directory,language='en',forecast_available=False):
        super().__init__(directory,language,1)
        self.report_path=self.directory/'jev-practice-report.json'
        if self.report_path.exists():
            self.report=json.loads(self.report_path.read_text())
            self.require(self.report['rom_sha256']==self.manifest['rom_sha256'] and self.report['seed']==self.seed
                         and self.report['language']==int(language=='pt'),'Practice report binding differs')
        else:self.report.update(suite='jev-practice',checkpoints=[],ordinary_saves=[],status='partial')
        self.report.setdefault('cross_baseline',opening_cross(self.emu.state()))
        self.forecast_available=forecast_available

    def blocked(self):
        state=self.emu.state();raw=opening_cross(state)
        self.require(raw==self.report.get('cross_baseline',raw),'Practice changed cross record')
        child=self.manifest['helix_native_mapping'][3]['species']
        self.require(not any(mon['species']==child for area in ('party','boxed') for mon in state['companion'][area]),'CORAL unexpectedly present')
        self.require(len(self.family())==1,'Single admitted founder changed')

    def observed(self):
        path=self.directory/'jev-state.json'
        if time.time()-path.stat().st_mtime>3:raise AssertionError('Stale practice observer')
        return json.loads(path.read_text())

    def practice(self):
        state=self.observed();result=decode_practice(state['practice'],state['practice_view'],state.get('practice_exercise_stamp',0))
        if result['completed']:
            raw=bytes.fromhex(result['raw'])
            self.require(raw[16:28].hex()==self.manifest['helix_package_sha256'][:24],'Practice package pin differs')
            state=self.emu.state();space=bytes.fromhex(state['helixUniversal']['raw'])[12:24]
            data=struct.pack('<I',state['companion']['trainer_id'])+space
            tags=[2166136261,0x9e3779b9]
            for byte in data:
                tags[0]=((tags[0]^byte)*16777619)&0xffffffff
                tags[1]=((tags[1]^byte)*2246822519)&0xffffffff
            self.require(tuple(tags)==struct.unpack_from('<2I',raw,28),'Practice owner tag differs')
        return result

    def tactics(self):return decode_tactics(self.observed()['tactics'])

    def forecast_view(self):return decode_forecast(self.observed()['forecast'])

    def audit(self,label):
        ack=self.directory/'jev-ack.txt'
        sequence=max(int(time.time()*1000),int(ack.read_text())+1 if ack.exists() else 0)
        temporary=self.directory/'jev-command.tmp'
        temporary.write_text(f'{sequence}|audit|{label}\n');temporary.replace(self.directory/'jev-command.txt')
        deadline=time.monotonic()+4
        while time.monotonic()<deadline:
            if ack.exists() and ack.read_text()==str(sequence):break
            time.sleep(.05)
        else:raise TimeoutError('Read-only native input audit timeout')
        result=json.loads((self.directory/f'{label}-audit.json').read_text())
        for name in ('gBattleMons','gChosenActionByBattler','gChosenMoveByBattler','gMoveSelectionCursor','gRngValue','gRng2Value'):
            self.require(name in result and bytes.fromhex(result[name]),'Native audit missing '+name)
        self.require(len(bytes.fromhex(result['gMoveSelectionCursor']))==4,'Move cursor audit ABI differs')
        return result

    def capture_opponent(self,label,required=False):
        observed=self.observed();view=decode_opponent(observed['opponent'])
        if not view['version']:
            self.require(not required,'No opponent style proposal observed at move menu')
            return
        self.require(view['style']==observed['practice_view'][2],'Opponent style differs from armed practice')
        epoch=struct.unpack_from('<I',bytes.fromhex(observed['hex']),12)[0]
        battle_id=[epoch,struct.unpack_from('<H',bytes.fromhex(observed['practice']),4)[0]]
        key=[*battle_id,view['turn'],view['count'],view['source'],view['result'],view['slot'],view['move']]
        events=self.report.setdefault('opponent_turns',[])
        if events and events[-1]['key']==key:return
        previous=next((event for event in reversed(events) if event['battle_id']==battle_id),None)
        if previous:
            self.require(view['turn']>=previous['view']['turn'],'Opponent turn evidence rewound')
            self.require(view['turn']<=previous['view']['turn']+1,'Harness missed an opponent turn')
            self.require(previous['view']['count']<=view['count']<=previous['view']['count']+1,
                         'Harness missed an opponent selection or its counter rewound')
        event={'key':key,'epoch':epoch,'battle_id':battle_id,'frame':observed['frame'],'label':label,'view':view,
               'source':{0:'JEV',1:'LOCAL',2:'NATIVE_FALLBACK',3:'FIXTURE',4:'PENDING'}[view['source']]}
        events.append(event);self.write_report()

    def forecast(self):
        from companion.jev_snapshot import decode_snapshot
        advice=self.tactics()
        self.require(advice['active'] and advice['available'],'Open available advice before the forecast stage')
        self.require(advice['language']==self.report['language'],'Native forecast language differs from selected run')
        before=decode_snapshot(bytes.fromhex(self.observed()['hex']))
        label=f'forecast-{self.report["language"]}-{len(self.report.get("forecasts",[]))+1}-{time.time_ns()}'
        audit=self.audit(label+'-before')
        self.press('R',frames=3,settle=36)
        self.emu.wait(lambda _:self.forecast_view()['status']!=0,timeout=3,description='bounded exact-engine forecast response')
        view=self.forecast_view()
        self.require(view['active']==1,'Forecast display did not open')
        self.require(view['status']==(1 if self.forecast_available else 2),
                     'Expected exact engine sample' if self.forecast_available else 'Expected explicit unavailable forecast')
        entry={'expected_available':self.forecast_available,'language':self.report['language'],'before':before,'pages':[]}
        if self.forecast_available:
            sample=view['sample']
            self.require(sample['battle_epoch']==before['battle_epoch'] and sample['revision']==before['revision']
                         and sample['state_hash']==before['state_hash'] and sample['self_slot']==advice['slot'],
                         'Forecast sample does not match advice/current public state')
            self.require(before['opponent_legal_mask']&(1<<sample['opponent_slot']),'Forecast assumes an illegal opponent slot')
            for who,key in ((0,'self_hp_loss'),(1,'opponent_hp_loss')):
                counts=sample['counts'];knockouts=counts['both']+counts['player_only' if who==0 else 'opponent_only']
                lo,hi=sample[key];hp=before['battlers'][who]['hp']
                self.require(hi<=hp and (knockouts>0)==(hi==hp) and (knockouts==sample['n'])==(lo==hp),
                             'Sample KO counts and observed HP loss disagree')
            for page in range(5):
                view=self.forecast_view();self.require(view['page']==page and view['sample']==sample,'Forecast changed while paging')
                self.checkpoint(label+'-page-'+str(page));entry['pages'].append(view)
                if page<4:self.press('R',frames=3,settle=12)
        else:
            self.checkpoint(label+'-unavailable');entry['pages'].append(view)
        self.press('B',frames=3,settle=18)
        self.require(not self.forecast_view()['active'] and self.tactics()['active']==1,'Forecast did not return to advice')
        after=decode_snapshot(bytes.fromhex(self.observed()['hex']))
        self.require(after['state_hash']==before['state_hash'] and after['battle_epoch']==before['battle_epoch'],
                     'Forecast changed the native public battle state')
        current=self.audit(label+'-after')
        rng_evidence=compare_native_audits(audit,current)
        self.require(self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseMove'),
                     'Forecast executed or left the move menu')
        entry.update(audit_before=audit,audit_after=current,rng_evidence=rng_evidence,returned_to_same_cursor=True)
        self.report.setdefault('forecasts',[]).append(entry);self.write_report()

    def resume_cancel(self):
        # Recovery for an interrupted harness already inside NOA's first offer.
        before=self.practice()['raw'];old=self.record()['raw']
        self.choice('practice-resumed-offer')
        self.press('B',frames=3,settle=180);self.feedback('practice-resumed-declined')
        self.require(self.practice()['raw']==before and self.record()['raw']==old,'Resume cancellation changed records')

    def offer(self,style,cancel=False,exercise=False,coach_port=8792):
        self.require(type(style) is int and 0<=style<=3,'Unsupported practice style')
        self.boot_continue()
        self.require(self.record().get('duel_wins',0)>0,
            'Practice requires a recorded victory in the original NOA duel. Complete that duel first; this seed has no victory receipt.')
        if self.map_of(self.emu.state())!=(2,5):
            if self.map_of(self.emu.state())[0]==75:self.laboratory()
            else:self.return_lab()
        before=self.practice()['raw'];old=self.record()['raw']
        self.talk('HelixLaboratory',(9,10),'DOWN');self.choice('practice-separate-offer')
        if exercise:
            self.emu.wait(lambda _:self.exercise_ready(coach_port),timeout=5,
                description='fresh native exercise offer and lease at NOA; reconnect and explicitly reselect if disconnected')
        self.press('B' if cancel else 'A',frames=3,settle=180)
        if cancel:
            self.feedback('practice-declined')
            self.require(self.practice()['raw']==before and self.record()['raw']==old,'Decline changed receipt')
            return
        self.xmenu('practice-style-choice')
        if exercise:
            self.require(self.exercise_ready(coach_port),'Exercise offer expired before the native menu; reconnect and reselect')
            self.require(self.emu.state().get('roster',{}).get('vars',{}).get('8009')==5,
                'Native Replay exercise option is absent; refusing to select Leave at index 4')
        self.select(4 if exercise else style);self.choice('practice-final-confirm');self.press('A',frames=3,settle=180)
        self.wait_practice_menu()
        self.require(self.practice()['view'][1:3]==[2,style],'Practice not authenticated/started with requested style')
        self.require(self.record()['raw']==old,'Practice changed original duel')
        routes.founder_move_layout(self.emu.state())
        self.checkpoint('practice-battle-style-'+str(style))
        self.report.setdefault('styles',[]).append({'style':style,'opponent':self.observed()['opponent']});self.write_report()

    def wait_practice_menu(self):
        menus=(self.symbol('HandleInputChooseAction'),self.symbol('HandleInputChooseMove'))
        # An intro-confirmation A can reach the move menu directly. Both menus
        # are terminal here: another A would commit an unintended first move.
        for _ in range(20):
            if self.emu.state()['companion']['battle_input']&~1 in menus:break
            self.press('A',frames=3,settle=180)
        return self.emu.wait(lambda s:s['companion']['battle_input']&~1 in menus,
                             description='practice action or move menu')

    def enter_moves(self):
        controller=self.emu.state()['companion']['battle_input']&~1
        if controller==self.symbol('HandleInputChooseAction'):
            self.press('UP',frames=3,settle=12);self.press('LEFT',frames=3,settle=12);self.press('A',settle=60)
        self.require(self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseMove'),'Moves unavailable')
        self.emu.wait(lambda _:decode_opponent(self.observed()['opponent'])['result'] in (1,2),
                      timeout=3,description='opponent style selected at move menu')
        self.capture_opponent('entered-move-menu',required=True)

    def advice(self):
        from companion.jev_snapshot import decode_snapshot
        self.enter_moves()
        before=decode_snapshot(bytes.fromhex(self.observed()['hex']))
        audit_label=f'advice-{self.report["language"]}-{len(self.report.get("advice",[]))+1}-{time.time_ns()}'
        audit_before=self.audit(audit_label+'-before')
        self.press('SELECT',frames=3,settle=60)
        self.emu.wait(lambda _:self.tactics()['source']!=4,description='bounded advice or native fallback')
        advice=self.tactics();self.require(advice['active']==1 and advice['available']==1,'Native coach did not open an available move')
        self.require(advice['epoch']==before['battle_epoch'] and advice['state_hash']==before['state_hash'],'Advice binding differs')
        self.checkpoint('native-coach-visible');self.report.setdefault('advice',[]).append(advice)
        self.forecast()
        self.press('B',frames=3,settle=30)
        self.require(self.tactics()['active']==0 and self.tactics()['exit']==2,'Advice refusal not recorded')
        self.require(self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseMove'),'Refusal left move menu')
        self.checkpoint('native-coach-refused')
        self.press('SELECT',frames=3,settle=60)
        self.emu.wait(lambda _:self.tactics()['source']!=4,description='second bounded advice')
        self.press('A',frames=3,settle=30)
        self.require(self.tactics()['active']==0 and self.tactics()['exit']==1,'Advice acknowledgement not recorded')
        self.require(self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseMove'),'Advice chose action automatically')
        after=decode_snapshot(bytes.fromhex(self.observed()['hex']))
        self.require(after['state_hash']==before['state_hash'],'Advice changed the battle public state')
        audit_after=self.audit(audit_label+'-after')
        rng_evidence=compare_native_audits(audit_before,audit_after)
        self.report.setdefault('advice_audits',[]).append({'before':audit_before,'after':audit_after,
                                                        'rng_evidence':rng_evidence,'same_cursor':True})
        self.checkpoint('native-coach-acknowledged-without-action')

    def choose_practice_move(self,slot,label):
        self.require(type(slot) is int and 0<=slot<4,'Unsupported player move slot')
        self.enter_moves()
        moves,mon=routes.founder_move_layout(self.emu.state())
        self.require(mon['pp'][slot]>0,'Requested player move has no PP')
        self.press('UP',frames=3,settle=12);self.press('LEFT',frames=3,settle=12)
        if slot&1:self.press('RIGHT',frames=3,settle=12)
        if slot&2:self.press('DOWN',frames=3,settle=12)
        self.capture_opponent('before-player-choice',required=True)
        self.checkpoint(label+'-move-'+str(moves[slot]))
        self.report.setdefault('player_choices',[]).append({'label':label,'slot':slot,'move':moves[slot],
                                                          'observer_frame':self.observed()['frame']})
        self.write_report();self.press('A',frames=3,settle=180)

    def finish(self,win=True,opening_slot=None,expect_outcome=True):
        self.require(not self.tactics()['active'],'Close native advice before continuing the encounter')
        receipt=self.practice()['completed']
        usual_slot=2 if win else 3
        first_slot=usual_slot if opening_slot is None else opening_slot
        self.choose_practice_move(first_slot,'practice-opening')
        for _ in range(400):
            self.capture_opponent('finish-turn-observation')
            state=self.emu.state()
            if self.free(state):break
            controller=state['companion']['battle_input']&~1
            if state['companion']['battle_outcome']==0 and controller in (
                    self.symbol('HandleInputChooseAction'),self.symbol('HandleInputChooseMove')):
                self.choose_practice_move(usual_slot,'practice-intentional-loss' if not win else 'practice-attacking')
            else:self.press('A',frames=40,settle=18)
        else:raise TimeoutError('Practice did not finish')
        result=self.practice()
        self.require(result['completed']==receipt+1 and (result['outcome']==(1 if win else 2) if expect_outcome else result['outcome'] in (1,2,3)),'Practice outcome or receipt differs from requested route')
        self.checkpoint('practice-outcome')

    def exercise_ready(self,coach_port=8792):
        replay=self.coach_state(coach_port).get('replay',{})
        return bool(replay.get('exercise_native_ready')
                    and native_exercise_offer_ready(self.observed(),replay.get('exercise_selection')))

    def coach_state(self,port=8792):
        with urlopen(f'http://127.0.0.1:{port}/state',timeout=2) as response:return json.load(response)

    def exercise(self,coach_port=8792,candidate_id=None,opening_slot=None):
        self.boot_continue()
        state=self.coach_state(coach_port);replay=state.get('replay',{})
        self.require(state.get('exercise_transport') and replay.get('available'),'Verified lesson/exercise transport unavailable')
        candidate_id=candidate_id or replay['selected_id']
        self.require(any(c['id']==candidate_id for c in replay['choices']),'Requested lesson is not verified')
        body=json.dumps({'csrf':state['csrf'],'candidate_id':candidate_id}).encode()
        request=Request(f'http://127.0.0.1:{coach_port}/exercise',data=body,headers={'Content-Type':'application/json','Origin':f'http://127.0.0.1:{coach_port}'},method='POST')
        with urlopen(request,timeout=2) as response:selection=json.load(response)['selection']
        self.report['exercise_selection']=selection;self.write_report()
        before=self.emu.state();original=self.record()['raw'];expedition=self.exp()['raw'];completed=self.practice()['completed']
        goal=selection['offer']['goalSlot'];chosen=goal if opening_slot is None else opening_slot
        self.offer(selection['offer']['style'],exercise=True,coach_port=coach_port)
        if self.forecast_available:self.advice()
        self.finish(opening_slot=chosen,expect_outcome=False)
        after=self.emu.state();result=self.practice()
        self.require(result['version']==2 and result['completed']==completed+1 and result['goal_slot']==goal
            and result['observed_slot']==chosen and result['exercise_result']==(1 if chosen==goal else 2),'Exercise did not record the actual first-turn decision')
        self.require(self.record()['raw']==original and self.exp()['raw']==expedition,'Exercise changed original progression')
        self.require(before['companion']['party']==after['companion']['party'] and before['companion']['boxed']==after['companion']['boxed'],'Exercise did not restore party/PC')
        self.emu.wait(lambda _:self.coach_state(coach_port).get('replay',{}).get('exercise_selection',{}).get('phase')=='completed',timeout=5,description='bound host exercise feedback')
        feedback=self.coach_state(coach_port)['replay']['exercise_selection']
        self.require(feedback['expected_stamp']==result['exercise_stamp'],'Host lesson and native receipt stamp differ')
        self.report['exercise_feedback']=feedback;self.checkpoint('replay-exercise-feedback')
        self.save_reload('replay-exercise');loaded=self.practice()
        self.require(loaded['raw']==result['raw'] and loaded['exercise_stamp']==result['exercise_stamp'],'Exercise receipt changed after Save/Continue')
        self.report.update(status='passed-state-assertions',visual_review='pending');self.write_report()

    def one(self,style,win=True,advice=True,opening_slot=None):
        self.boot_continue();before=self.emu.state();original=self.record()['raw'];receipt=self.practice();expedition=self.exp()['raw']
        self.offer(style)
        if advice:self.advice()
        self.finish(win,opening_slot)
        self.require(self.record()['raw']==original,'Practice rewrote first-duel record')
        after=self.emu.state()
        self.require(after['companion']['party']==before['companion']['party'] and after['companion']['boxed']==before['companion']['boxed'],'Practice did not restore party/PC')
        self.require(self.exp()['raw']==expedition,'Practice changed field project')
        result=self.practice();counter='wins' if win else 'losses'
        self.require(result['completed']==receipt['completed']+1 and result['style']==style and result[counter]==receipt[counter]+1,'Missing separate outcome receipt')
        raw=result['raw'];self.save_reload('practice-style-'+str(style))
        self.require(self.practice()['raw']==raw,'Practice receipt changed after ordinary Save/Continue')
        if (self.directory/'jev-replay-config.json').exists():
            self.report['replay_note']='Reset stopped new recording. Buffered pre-reset records remain exportable via replayFlush() on the same ROM; another duel needs a fresh replay directory/session and explicit recorder reload.'
        self.report.update(status='passed-state-assertions',visual_review='pending');self.write_report()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    parser.add_argument('stage',choices=('cancel','resume-cancel','one','advice','forecast','finish','exercise'))
    parser.add_argument('--style',type=int,choices=range(4),default=0);parser.add_argument('--language',choices=('en','pt'),default='en')
    parser.add_argument('--lose',action='store_true')
    parser.add_argument('--coach-port',type=int,default=8792)
    parser.add_argument('--candidate-id',help='Explicit verified replay choice; defaults to displayed recommendation')
    parser.add_argument('--opening-slot',type=int,choices=range(4),help='Ordinary player choice on first turn only; later turns use the usual win/loss move')
    parser.add_argument('--forecast-available',action='store_true',help='Require retained exact-engine samples; default requires explicit unavailable')
    args=parser.parse_args();run=PracticeRun(args.directory,args.language,args.forecast_available)
    try:
        if args.stage=='cancel':run.offer(args.style,True)
        elif args.stage=='resume-cancel':run.resume_cancel()
        elif args.stage=='one':run.one(args.style,not args.lose,opening_slot=args.opening_slot)
        elif args.stage=='advice':run.advice()
        elif args.stage=='forecast':run.forecast()
        elif args.stage=='exercise':run.exercise(args.coach_port,args.candidate_id,args.opening_slot)
        else:run.finish(not args.lose,args.opening_slot)
    except BaseException as error:
        run.report.setdefault('diagnostics',[]).append(str(error));run.write_report();raise
    finally:run.emu.command('release');run.write_report()


if __name__=='__main__':main()
