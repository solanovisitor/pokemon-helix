"""Actual practice C plus existing genesis C under UBSan; not ROM acceptance."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import test_jev_expedition_native as exp

ROOT = Path(__file__).resolve().parents[1]


def native_source():
    source = exp.native_source()
    source = source.replace('struct Bag { struct ItemSlot items[30], keyItems[30]; };',
        'struct Bag { struct ItemSlot items[30], keyItems[30], pokeBalls[16], TMsHMs[64], berries[44]; };', 1)
    source = source.replace('struct SaveBlock3 {', exp.stripped('jev/native/helix_practice.h')+'\nstruct SaveBlock3 {', 1)
    source = source.replace('struct HelixExpeditionSave helixExpedition;',
                            'struct HelixExpeditionSave helixExpedition;struct HelixPracticeSave helixPractice;u32 helixPracticeExerciseStamp;', 1)
    source = source.replace('struct SaveBlock1 { struct Bag bag;', 'struct SaveBlock1 { u32 money; struct Bag bag;', 1)
    source = source.replace('static struct {u8 playerTrainerId[4];} labSave2;',
                            'struct SaveBlock2 {u8 playerTrainerId[4];u32 encryptionKey;};static struct SaveBlock2 labSave2;', 1)
    source = source.replace('static struct {u16 newKeys;} gMain;', 'static struct {u16 newKeys;bool inBattle;u32 vblankCounter1;} gMain;', 1)
    source += '\ntypedef int8_t s8;\n'+exp.stripped('jev/native/helix_decisions.h').replace('void HelixDecisionsBeginBattle(void);', '')+'\n'+exp.stripped('jev/native/helix_exercise.h')+'\n'+exp.stripped('jev/native/helix_replay.h')
    source += r'''
volatile struct HelixDecisionSnapshot gHelixDecisionSnapshot;
volatile struct HelixReplayRing gHelixReplayRing;
#define MON_DATA_MOVE1 200
#define TRAINER_HELIX_PRACTICE 856
static u8 gPartiesCount[2];
static u16 practiceLanguage;
static void HelixOpponentReset(void) {}
static u16 HelixPreferences_LoadLanguage(void) { return practiceLanguage; }
'''
    # Prefer the real wrappers when game/ is the delivered native revision.
    # The preserved predecessor predates them, so supply only that predecessor's
    # missing interface. Never replace an existing production implementation.
    if not re.search(r"^bool32 HelixGenesisPracticeEligible\(void\)\s*\{", source, re.M):
        source += r'''
static bool32 HelixGenesisPracticeEligible(void) {
    struct HelixGenesisRecord record;return Current(&record)&&record.issued&&record.duelWins;
}
static bool32 HelixGenesisPreparePracticeParty(struct Pokemon *party) {
    if(!HelixGenesisPracticeEligible())return FALSE;
    memset(party,0,PARTY_SIZE*sizeof(*party));CreateIndividual(&party[0],2);return TRUE;
}
'''
    source = source.replace('if(field==MON_DATA_HP)return mon->hp;', 'if(field>=200&&field<204)return (u16[]){33,45,93,106}[field-200];if(field==MON_DATA_HP)return mon->hp;')
    return source+'\n'+exp.stripped('jev/native/helix_practice.c')+'\n'+exp.stripped('jev/native/helix_exercise.c')


def event_driver():
    labels, commands = {}, []
    for raw in (ROOT/'jev/native/helix_practice.inc').read_text().splitlines():
        line = raw.split('@', 1)[0].strip()
        if not line: continue
        if line.endswith(':'): labels[line.rstrip(':')] = len(commands)
        else:
            op, _, args = line.partition(' ')
            commands.append((op, [part.strip() for part in args.split(',')]))
    def value(text):
        if text == 'YES': return '1'
        if text == 'VAR_RESULT': return 'gSpecialVar_Result'
        if re.fullmatch('VAR_0x800[4-9]', text): return text.replace('VAR_', 'gSpecialVar_')
        if text.isdigit(): return text
        raise AssertionError(text)
    cases=[]
    for i,(op,args) in enumerate(commands):
        if op in ('setvar','copyvar'): body=f'{value(args[0])}={value(args[1])};'
        elif op == 'goto': body=f'pc={labels[args[0]]};continue;'
        elif op in ('goto_if_ne','goto_if_ge'):
            cmp='!=' if op.endswith('ne') else '>='
            body=f'if({value(args[0])}{cmp}{value(args[1])}){{pc={labels[args[2]]};continue;}}'
        elif op == 'call': body=f'assert(depth<4);stack[depth++]={i+1};pc={labels[args[0]]};continue;'
        elif op == 'return': body='assert(depth);pc=stack[--depth];continue;'
        elif op == 'special':
            body=args[0]+'();'
            if args[0]=='ShowHelixPracticeMenu': body+='menu=gSpecialVar_Result==99;'
        elif op == 'waitstate': body='assert(menu&&index<count);menu=FALSE;gSpecialVar_Result=answers[index++];'
        elif op == 'msgbox': body='assert(index<count);gSpecialVar_Result=answers[index++];' if args[1]=='MSGBOX_YESNO' else ''
        elif op == 'cleartrainerflag':
            assert args==['TRAINER_HELIX_PRACTICE'];body='ownFlag=FALSE;'
        elif op == 'trainerbattle_earlyrival':
            assert args[:2]==['TRAINER_HELIX_PRACTICE','RIVAL_BATTLE_HEAL_AFTER'];body='assert(!ownFlag);PracticeRunBattle(outcome);ownFlag=TRUE;'
        elif op == 'releaseall': body='locked=FALSE;'
        elif op == 'closemessage': body=''
        elif op == 'end': body='assert(index==count&&!locked&&!menu&&!depth&&!sPractice.phase);return;'
        else: raise AssertionError(op)
        cases.append(f'case {i}: {body}pc={i+1};break;')
    return '''
static bool ownFlag;
static void PracticeRunBattle(u16 outcome);
static void PracticeEvent(u16 outcome,u16 count,const u16 *answers) {
    u16 pc=0,stack[4],depth=0,index=0;bool locked=TRUE,menu=FALSE;
    for(u16 step=0;step<1000;step++)switch(pc){
'''+ '\n'.join(cases)+'\ndefault:assert(0);}\nassert(0);}\n'


CASES = r'''
static void PracticeBegin(u16 recipe) {
    PrepareSignalFounder(recipe);HelixPractice_Reset();HelixExerciseReset();memset(&save3,0,sizeof(save3));
    memset(&labSave2,0,sizeof(labSave2));memset(gTasks,0,sizeof(gTasks));
    labSave2.playerTrainerId[0]=77;labSave2.encryptionKey=0x12345678;
    save3.helixUniversal.namespace[0]=0x10203040;
    struct HelixGenesisRecord record;assert(Current(&record));record.duelWins=1;record.attempts=17;WriteRecord(&record);
    save1.location.mapGroup=2;save1.location.mapNum=5;targetX=16;targetY=18;
    gMain.inBattle=FALSE;gBattleOutcome=0;gBattleTypeFlags=BATTLE_TYPE_TRAINER;
    trainerParams.opponentA=TRAINER_HELIX_NOA;gPartiesCount[0]=1;beginCount=0;
    save1.money=0xFADEBEAD;memset(&save1.bag,0x52,sizeof(save1.bag));
    practiceLanguage=0;gSpecialVar_0x8004=0;ownFlag=TRUE;
}
struct Preserved {
    struct Pokemon party[6];struct Bag bag;u32 money;u8 partyCount;
    u8 genesis[52],flags[512];struct HelixExpeditionSave expedition;
};
static void SaveOld(struct Preserved *old) {
    memcpy(old->party,gParties[0],sizeof(old->party));old->bag=save1.bag;old->money=save1.money;
    old->partyCount=gPartiesCount[0];memcpy(old->genesis,save1.filler1,52);memcpy(old->flags,save1.flags,512);
    old->expedition=save3.helixExpedition;
}
static void Preserved(const struct Preserved *old) {
    assert(!memcmp(old->party,gParties[0],sizeof(old->party))&&!memcmp(&old->bag,&save1.bag,sizeof(old->bag)));
    assert(old->money==save1.money&&old->partyCount==gPartiesCount[0]);
    assert(!memcmp(old->genesis,save1.filler1,52)&&!memcmp(old->flags,save1.flags,512));
    assert(!memcmp(&old->expedition,&save3.helixExpedition,sizeof(old->expedition)));
}
static void PracticeStart(u16 style) {
    gSpecialVar_0x8004=style;PrepareHelixPractice();assert(gSpecialVar_Result==1&&sPractice.phase==PRACTICE_ARMED);
    assert(!HelixPractice_IsActive());trainerParams.opponentA=TRAINER_HELIX_PRACTICE;
    gMain.inBattle=TRUE;assert(HelixPractice_CreateTrainerParty(gParties[1],TRAINER_HELIX_PRACTICE));
    assert(sPractice.phase==PRACTICE_STARTED&&HelixPractice_IsActive()&&HelixPractice_Style()==style);
    assert(Resolve(&gParties[1][0].box)==2);
}
static void MutateBattleResources(void) {
    // HP, PP/moves, status, held item, experience, personality, unknown bytes:
    // restore the complete owned native party rather than selected attributes.
    memset(gParties[0],0xAB,sizeof(gParties[0]));gPartiesCount[0]=6;
    memset(&save1.bag,0xDA,sizeof(save1.bag));save1.money=0;
}
static void PracticeRunBattle(u16 outcome) {
    trainerParams.opponentA=TRAINER_HELIX_PRACTICE;gMain.inBattle=TRUE;
    assert(HelixPractice_CreateTrainerParty(gParties[1],TRAINER_HELIX_PRACTICE));
    MutateBattleResources();gBattleOutcome=outcome;HelixPractice_CaptureOutcome();
    HelixPractice_CaptureOutcome();assert(sPractice.phase==PRACTICE_CAPTURED);
    memset(gParties[1],0,sizeof(gParties[1]));HealPlayerParty();gMain.inBattle=FALSE;
}
static void Flow(void) {
    for(u16 recipe=1;recipe<=2;recipe++)for(u16 style=0;style<(HELIX_PRACTICE_STYLES_ENABLED?4:1);style++)
    for(u16 outcome=1;outcome<=3;outcome++) {
        PracticeBegin(recipe);struct Preserved old;SaveOld(&old);struct HelixPracticeSave zero=save3.helixPractice;
        PracticeStart(style);assert(!memcmp(&zero,&save3.helixPractice,sizeof(zero))&&beginCount==1);
        MutateBattleResources();gBattleOutcome=outcome;HelixPractice_CaptureOutcome();
        FinishHelixPractice();assert(gSpecialVar_Result==0&&sPractice.phase==PRACTICE_CAPTURED);
        gMain.inBattle=FALSE;FinishHelixPractice();assert(gSpecialVar_Result==1&&!sPractice.phase);Preserved(&old);
        struct HelixPracticeSave record;assert(PracticeRead(&record)&&record.completed==1&&record.style==style&&record.outcome==outcome);
        assert(record.wins==(outcome==1)&&record.losses==(outcome==2)&&record.draws==(outcome==3));
        FinishHelixPractice();assert(gSpecialVar_Result==0&&!memcmp(&record,&save3.helixPractice,40));Preserved(&old);
    }
    PracticeBegin(1);struct Preserved old;SaveOld(&old);PracticeStart(0);MutateBattleResources();
    gBattleOutcome=B_OUTCOME_FORFEITED;HelixPractice_CaptureOutcome();gMain.inBattle=FALSE;FinishHelixPractice();
    assert(gSpecialVar_Result==1&&save3.helixPractice.losses==1);Preserved(&old);
}
static void Rejection(void) {
    for(u16 mode=0;mode<13;mode++) {
        PracticeBegin(1);
        if(mode==0){struct HelixGenesisRecord r;assert(Current(&r));r.duelWins=0;WriteRecord(&r);}
        if(mode==1)targetX++;
        if(mode==2)save1.location.mapNum++;
        if(mode==3)gParties[0][0].hp=0;
        if(mode==4)save3.helixPractice.magic=1;
        if(mode==5)gSpecialVar_0x8004=4;
        if(mode==6)gMain.inBattle=TRUE;
        if(mode==7)gParties[0][0].box.personality++;
        if(mode==8){struct HelixGenesisRecord r;assert(Current(&r));r.issued=0;WriteRecord(&r);}
        if(mode==9){struct HelixGenesisRecord r;assert(Current(&r));r.packageHash[2]^=1;WriteRecord(&r);}
        if(mode==10){struct HelixGenesisRecord r;assert(Current(&r));r.crc^=1;memcpy(save1.filler1,&r,52);}
        if(mode==11)gPartiesCount[0]=0;
        if(mode==12)gPartiesCount[0]=7;
        struct Preserved old;SaveOld(&old);struct SaveBlock3 before=save3;
        PrepareHelixPractice();assert(gSpecialVar_Result==0&&!sPractice.phase&&!beginCount);Preserved(&old);
        assert(!memcmp(&before,&save3,sizeof(save3)));
    }
    PracticeBegin(1);gSpecialVar_0x8004=1;PrepareHelixPractice();
    assert(gSpecialVar_Result==HELIX_PRACTICE_STYLES_ENABLED);HelixPractice_Reset();
    PracticeBegin(1);PrepareHelixPractice();u16 begins=beginCount;PrepareHelixPractice();
    assert(!gSpecialVar_Result&&beginCount==begins&&sPractice.phase==PRACTICE_ARMED);
    assert(!HelixPractice_CreateTrainerParty(gParties[1],TRAINER_HELIX_NOA));
    struct Preserved old;SaveOld(&old);FinishHelixPractice();assert(!gSpecialVar_Result);Preserved(&old);
}
static void BadOutcome(void) {
    for(u16 mode=0;mode<7;mode++) {
        PracticeBegin(1);struct Preserved old;SaveOld(&old);PracticeStart(0);MutateBattleResources();gBattleOutcome=1;
        if(mode==0)gBattleOutcome=0;
        if(mode==1)gBattleOutcome=7;
        if(mode==2)gBattleTypeFlags=0;
        if(mode==3)trainerParams.opponentA=TRAINER_HELIX_NOA;
        if(mode==4)gParties[1][0].box.personality++;
        if(mode==5)gParties[1][0].box.otId++;
        if(mode==6)gParties[1][0].box.species++;
        HelixPractice_CaptureOutcome();assert(sPractice.phase==PRACTICE_STARTED&&!sPractice.outcome);
        gMain.inBattle=FALSE;FinishHelixPractice();assert(!gSpecialVar_Result&&!save3.helixPractice.completed);Preserved(&old);
    }
}
static void Stale(void) {
    for(u16 mode=0;mode<5;mode++) {
        PracticeBegin(1);PracticeStart(0);MutateBattleResources();gBattleOutcome=1;HelixPractice_CaptureOutcome();
        if(mode==0)labSave2.playerTrainerId[0]++;
        if(mode==1)save3.helixUniversal.namespace[0]++;
        if(mode==2)gSaveBlock2Ptr=NULL;
        if(mode==3)save3.helixPractice.magic=1;
        if(mode==4){struct HelixGenesisRecord r;assert(Current(&r));r.duelWins=0;WriteRecord(&r);}
        struct Pokemon current[6];memcpy(current,gParties[0],sizeof(current));
        struct SaveBlock3 before=save3;gMain.inBattle=FALSE;FinishHelixPractice();assert(!gSpecialVar_Result&&!sPractice.phase);
        assert(!memcmp(&before,&save3,sizeof(save3)));
        assert(!memcmp(current,gParties[0],sizeof(current)));gSaveBlock2Ptr=&labSave2;
    }
}

static void Relocation(void) {
    const u32 keys[]={0,0xFFFF,0xABCD8765,0x12345678};
    for(u16 k=0;k<4;k++) {
        PracticeBegin(1);struct Preserved old;SaveOld(&old);u32 oldKey=labSave2.encryptionKey;
        PracticeStart(0);
        struct SaveBlock1 moved1=save1;struct SaveBlock2 moved2=labSave2;struct SaveBlock3 moved3=save3;
        gSaveBlock1Ptr=&moved1;gSaveBlock2Ptr=&moved2;gSaveBlock3Ptr=&moved3;
        moved2.encryptionKey=keys[k];assert(HelixPractice_IsActive());
        memset(&moved1.bag,0xAD,sizeof(moved1.bag));moved1.money=0;memset(gParties[0],0xCD,sizeof(gParties[0]));
        gBattleOutcome=1;HelixPractice_CaptureOutcome();assert(sPractice.phase==PRACTICE_CAPTURED);
        gMain.inBattle=FALSE;FinishHelixPractice();assert(gSpecialVar_Result&&moved3.helixPractice.completed==1);
        assert(moved2.encryptionKey==keys[k]&&!memcmp(old.party,gParties[0],sizeof(old.party)));
        assert((moved1.money^keys[k])==(old.money^oldKey));
        struct Bag expected=old.bag;
        // Independently apply the upstream quantity XOR convention to every slot.
        struct ItemSlot *pockets[]={expected.items,expected.keyItems,expected.pokeBalls,expected.TMsHMs,expected.berries};
        const u16 counts[]={30,30,16,64,44};
        for(u16 p=0;p<5;p++)for(u16 i=0;i<counts[p];i++)pockets[p][i].quantity^=(u16)(oldKey^keys[k]);
        assert(!memcmp(&expected,&moved1.bag,sizeof(expected)));
        assert(!memcmp(old.genesis,moved1.filler1,52)&&!memcmp(old.flags,moved1.flags,512));
        assert(!memcmp(old.genesis,save1.filler1,52)&&save1.money==old.money);
        gSaveBlock1Ptr=&save1;gSaveBlock2Ptr=&labSave2;gSaveBlock3Ptr=&save3;
    }
}

static void Records(void) {
    PracticeBegin(1);struct HelixPracticeSave read,valid;assert(PracticeRead(&read)&&!read.completed);
    for(u16 byte=0;byte<40;byte++)for(u16 value=1;value<256;value++) {
        memset(&save3.helixPractice,0,40);((u8*)&save3.helixPractice)[byte]=value;assert(!PracticeRead(&read));
    }
    PracticeBegin(1);const u16 answers[]={1,0,1};PracticeEvent(1,3,answers);valid=save3.helixPractice;
    for(u16 byte=0;byte<40;byte++)for(u16 value=0;value<256;value++) {
        save3.helixPractice=valid;((u8*)&save3.helixPractice)[byte]=value;
        assert(PracticeRead(&read)==(value==((u8*)&valid)[byte]));
    }
    save3.helixPractice=valid;save3.helixPractice.completed=65535;save3.helixPractice.wins=65535;
    save3.helixPractice.crc=PracticeCrc(&save3.helixPractice);assert(PracticeRead(&read));
    GetHelixPracticeState();assert(!gSpecialVar_Result);struct HelixPracticeSave before=save3.helixPractice;
    PrepareHelixPractice();assert(!gSpecialVar_Result&&!memcmp(&before,&save3.helixPractice,40));
}
static void Events(void) {
    for(u16 lang=0;lang<2;lang++)for(u16 recipe=1;recipe<=2;recipe++) {
        PracticeBegin(recipe);practiceLanguage=lang;struct Preserved old;SaveOld(&old);
        const u16 no[]={0};PracticeEvent(1,1,no);assert(!save3.helixPractice.completed&&ownFlag);Preserved(&old);
        const u16 menuNo[]={1,HELIX_PRACTICE_STYLES_ENABLED?4:1};PracticeEvent(1,2,menuNo);assert(!save3.helixPractice.completed);Preserved(&old);
        const u16 decline[]={1,0,0};PracticeEvent(1,3,decline);assert(!save3.helixPractice.completed);Preserved(&old);
        const u16 escape[]={1,127};PracticeEvent(1,2,escape);assert(!save3.helixPractice.completed);Preserved(&old);
        const u16 yes[]={1,0,1};PracticeEvent(1,3,yes);assert(save3.helixPractice.completed==1&&ownFlag);Preserved(&old);
        PracticeEvent(2,3,yes);assert(save3.helixPractice.completed==2&&save3.helixPractice.wins==1&&save3.helixPractice.losses==1);Preserved(&old);
        assert(testMenuSize==(HELIX_PRACTICE_STYLES_ENABLED?5:2));
        memset(gTasks,1,sizeof(gTasks));ShowHelixPracticeMenu();assert(!gSpecialVar_Result);
    }
}
int main(int argc,char **argv) {
    assert(argc==2);
    if(!strcmp(argv[1],"flow"))Flow();else if(!strcmp(argv[1],"rejection"))Rejection();
    else if(!strcmp(argv[1],"outcome"))BadOutcome();else if(!strcmp(argv[1],"stale"))Stale();
    else if(!strcmp(argv[1],"relocation"))Relocation();else if(!strcmp(argv[1],"records"))Records();else if(!strcmp(argv[1],"events"))Events();else assert(0);
    return 0;
}
'''


class PracticeNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler=shutil.which('clang')
        if compiler is None: raise AssertionError('clang required')
        cls.temp=tempfile.TemporaryDirectory(prefix='jev-practice-native-')
        cls.addClassCleanup(cls.temp.cleanup)
        root=Path(cls.temp.name);path=root/'practice.c';path.write_text(native_source()+event_driver()+CASES)
        cls.binaries=[]
        for enabled in (0,1):
            binary=root/f'practice-{enabled}'
            result=subprocess.run([compiler,'-std=gnu17','-Wall','-Wextra','-Werror','-Wno-unused-variable',
                '-Wno-unused-parameter','-Wno-unused-function','-fsanitize=undefined','-fno-sanitize-recover=all',
                '-O1',f'-DHELIX_PRACTICE_STYLES_ENABLED={enabled}',str(path),'-o',str(binary)],
                capture_output=True,text=True,timeout=30)
            if result.returncode: raise AssertionError(result.stderr)
            cls.binaries.append(binary)

    def run_native(self,case):
        for binary in self.binaries:
            with self.subTest(styles=binary.name):
                result=subprocess.run([str(binary),case],capture_output=True,text=True,timeout=15)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_full_restore_all_styles_founders_and_outcomes(self): self.run_native('flow')
    def test_gate_location_package_health_and_duplicate_prepare(self): self.run_native('rejection')
    def test_only_authentic_finished_practice_can_record(self): self.run_native('outcome')
    def test_owner_branch_receipt_and_genesis_staleness(self): self.run_native('stale')
    def test_save_relocation_rekey_all_pockets_money_and_stable_owner(self): self.run_native('relocation')
    def test_all_single_byte_corruption_and_counter_cap(self): self.run_native('records')
    def test_actual_event_cancel_menu_language_repeat(self): self.run_native('events')
