"""Production practice style selector against host fixtures; no emulation claim."""
from pathlib import Path
import importlib.util
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('native_snapshot_fixture', Path(__file__).with_name('test_jev_native_snapshot.py'))
_fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixture)

EXTRA_STUB = r'''
#define TRAINER_HELIX_PRACTICE 856
#ifndef HELIX_PRACTICE_STYLES_ENABLED
#define HELIX_PRACTICE_STYLES_ENABLED 1
#endif
#define DEFAULT_STAT_STAGE 6
#define MAX_STAT_STAGE 12
#define STAT_ATK 1
#define STAT_DEF 2
#define STAT_ACC 6
#define TYPE_FLYING 3
#define B_COMM_TO_ENGINE 0
#define B_ACTION_EXEC_SCRIPT 0
bool32 HelixPractice_IsActive(void);
u16 HelixPractice_Style(void);
void BtlController_EmitTwoReturnValues(u32,u32,u32,u32);
'''
MAIN = r'''
#include "helix_opponent.h"
#include "helix_field_decisions.h"
static u32 bridge,publishes,cancels;
static u16 response,responseSource;
static struct HelixFieldDecisionSnapshot lastRequest;
static struct HelixFieldBattleTail lastTail;
bool32 HelixFieldPublishExternal(struct HelixFieldDecisionSnapshot *request,const struct HelixFieldBattleTail *tail,u16 budget) {
 assert(budget==30);if(!bridge)return FALSE;publishes++;request->sequence=publishes*2;request->deadlineFrame=gMain.vblankCounter1+budget;
 lastRequest=*request;lastTail=*tail;return TRUE;
}
u16 HelixFieldPollExternal(const struct HelixFieldDecisionSnapshot *request,u16 *source) {
 assert(request->sequence==lastRequest.sequence);*source=responseSource;
 return gMain.vblankCounter1>=request->deadlineFrame?65535:response;
}
void HelixFieldCancelExternal(const struct HelixFieldDecisionSnapshot *request) {(void)request;cancels++;}
static u32 active=1,style,emits,emit[4],activeCalls,failAfter;
bool32 HelixPractice_IsActive(void) { activeCalls++; return active && (!failAfter || activeCalls < failAfter); }
u16 HelixPractice_Style(void) { return style; }
void BtlController_EmitTwoReturnValues(u32 a,u32 b,u32 c,u32 d) {emits++;emit[0]=a;emit[1]=b;emit[2]=c;emit[3]=d;}
static void Fixture(void) {
 memset(&gMain,0,sizeof(gMain));gMain.inBattle=1;
 memset(&battle,0,sizeof(battle));gBattleStruct=&battle;
 memset(gBattleMons,0,sizeof(gBattleMons));memset(gLastMoves,0,sizeof(gLastMoves));
 memset(gSideStatuses,0,sizeof(gSideStatuses));memset(&gFieldTimers,0,sizeof(gFieldTimers));
 gFieldStatuses=gBattleWeather=gBattleOutcome=0;gBattlersCount=2;gBattleTypeFlags=BATTLE_TYPE_TRAINER;
 gTrainer.opponentA=TRAINER_HELIX_PRACTICE;gHelixGenesisResolvedBattlers[0]=1;gHelixGenesisResolvedBattlers[1]=3;
 for(u32 i=0;i<2;i++) {
  gBattleMons[i].hp=gBattleMons[i].maxHP=20;gBattleMons[i].ability=ABILITY_ILLUMINATE;
  gBattleMons[i].moves[0]=MOVE_TACKLE;gBattleMons[i].moves[1]=MOVE_WATER_GUN;
  gBattleMons[i].moves[2]=MOVE_SWIFT;gBattleMons[i].moves[3]=MOVE_HARDEN;
  memset(gBattleMons[i].pp,10,4);memset(gBattleMons[i].statStages,6,8);
 }
 gBattleResults.battleTurnCounter=1;active=1;style=0;emits=activeCalls=failAfter=0;
 for(u32 i=0;i<4;i++){gRngValue[i]=0xabababab;gRng2Value[i]=0xcdcdcdcd;gChosenMoveByBattler[i]=0xefef;}
 memset(gChosenActionByBattler,0x55,4);memset(gFutureChoice,0x55,16);
 HelixOpponentReset();bridge=publishes=cancels=response=responseSource=0;
}
static void Same(const struct Inputs *before) { struct Inputs after;Capture(&after);assert(!memcmp(before,&after,sizeof(after))); }
static u16 Mask(void) {struct Inputs before;Capture(&before);u16 value=HelixOpponentGetLegalMask(1);Same(&before);return value;}
static u16 Slot(u32 style,u32 mask) {struct Inputs before;Capture(&before);u16 value=HelixOpponentSelectSlot(style,mask);Same(&before);return value;}
static bool32 Choose(u32 who) {struct Inputs before;Capture(&before);bool32 value=HelixOpponentChooseMove(who);Same(&before);return value;}
static void Styles(void) {
 const u16 wanted[4]={1,3,2,0};
 for(u32 i=0;i<4;i++) {Fixture();style=i;assert(Mask()==15);assert(Slot(i,15)==wanted[i]);assert(Choose(1));assert(emits==1);assert(emit[0]==1&&emit[1]==B_COMM_TO_ENGINE&&emit[2]==B_ACTION_EXEC_SCRIPT);assert((emit[3]&255)==wanted[i]);assert((emit[3]>>8)==(i==1));assert(gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL&&gHelixOpponentView[3]==1);}
 Fixture();gLastMoves[0]=MOVE_TACKLE;assert(Slot(3,15)==3);gBattleMons[1].statStages[STAT_DEF]=7;assert(Slot(3,15)==0);
 Fixture();gBattleMons[1].hp=6;assert(Slot(1,15)==2);gBattleMons[1].hp=20;gBattleMons[1].statStages[STAT_DEF]=8;assert(Slot(1,15)==2);
 Fixture();gBattleResults.battleTurnCounter=0;assert(Slot(0,15)==3);gBattleResults.battleTurnCounter=2;assert(Slot(0,15)==2);
 Fixture();gBattleMons[0].statStages[STAT_DEF]=7;assert(Slot(3,15)==2);gBattleMons[1].statStages[STAT_ATK]=5;assert(Slot(3,15)==2);
}
static void Masks(void) {
 for(u32 m=0;m<16;m++)for(u32 s=0;s<4;s++) {Fixture();style=s;for(u32 i=0;i<4;i++)gBattleMons[1].pp[i]=(m&(1u<<i))?1:0;assert(Mask()==m);u16 slot=Slot(s,m);if(m){assert(slot<4&&(m&(1u<<slot)));assert(Choose(1));}else{assert(slot==HELIX_OPPONENT_NO_SLOT);assert(!Choose(1));assert(emits==0);assert(gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_NATIVE);}}
 Fixture();assert(Slot(4,15)==HELIX_OPPONENT_NO_SLOT);assert(Slot(0,16)==HELIX_OPPONENT_NO_SLOT);
 Fixture();gBattleMons[1].moves[3]=MOVE_NONE;assert(Mask()==7);
}
static void Gates(void) {
 #define REJECT(code) do {Fixture();code;assert(!Mask());assert(!Choose(1));assert(emits==0);}while(0)
 REJECT(active=0);REJECT(gTrainer.opponentA=TRAINER_HELIX_NOA);REJECT(gMain.inBattle=0);REJECT(gBattleStruct=0);
 REJECT(gBattleOutcome=1);REJECT(gBattlersCount=4);REJECT(gBattleTypeFlags=0);REJECT(gBattleTypeFlags|=BATTLE_TYPE_LINK);
 REJECT(gBattleTypeFlags|=BATTLE_TYPE_DOUBLE);REJECT(gBattleTypeFlags|=BATTLE_TYPE_RECORDED);
 REJECT(gHelixGenesisResolvedBattlers[0]=3);REJECT(gHelixGenesisResolvedBattlers[1]=1);
 REJECT(gBattleWeather=1);REJECT(gFieldStatuses=1);REJECT(gSideStatuses[0]=1);REJECT(gSideStatuses[1]=1);
 REJECT(battle.gimmick.playerSelect=1);REJECT(battle.gimmick.toActivate=1);REJECT(battle.gimmick.activeGimmick[3][5]=1);
 for(u32 who=0;who<2;who++) {
  REJECT(gBattleMons[who].hp=0);REJECT(gBattleMons[who].hp=21);REJECT(gBattleMons[who].status1=1);
  REJECT(gBattleMons[who].item=1);REJECT(gBattleMons[who].ability=0);REJECT(gBattleMons[who].affectionHearts=3);
  REJECT(gBattleMons[who].moves[0]=999);REJECT(gBattleMons[who].volatiles.unsupportedEffect=1);
  Fixture();gBattleMons[who].volatiles.confusionTimer=1;assert(Mask()==15);u16 first=Slot(2,15);gBattleMons[who].volatiles.confusionTimer=4;assert(Slot(2,15)==first);
 }
 for(u32 i=0;i<sizeof(gFieldTimers);i++){Fixture();((u8*)&gFieldTimers)[i]=1;assert(!Mask());}
 Fixture();assert(!Choose(0));assert(emits==0);Fixture();style=4;assert(!Choose(1));assert(emits==0);
 Fixture();failAfter=3;assert(!Choose(1));assert(emits==0);
 #undef REJECT
}
static void Hidden(void) {
 Fixture();u16 selected[4];for(u32 i=0;i<4;i++)selected[i]=Slot(i,15);
 memset(gRngValue,0,sizeof(gRngValue));memset(gRng2Value,255,sizeof(gRng2Value));
 memset(gChosenMoveByBattler,0,sizeof(gChosenMoveByBattler));memset(gChosenActionByBattler,0,sizeof(gChosenActionByBattler));memset(gFutureChoice,255,16);
 for(u32 i=0;i<4;i++)assert(Slot(i,15)==selected[i]);
}
static void OrdinaryTurnContinuation(void) {
 for(u32 founder=1;founder<=2;founder++)for(u32 who=0;who<2;who++)for(u32 policy=0;policy<4;policy++) {
  Fixture();style=policy;gHelixGenesisResolvedBattlers[0]=founder;gBattleResults.battleTurnCounter=2;
  gBattleMons[0].hp=17;gBattleMons[1].hp=9;gBattleMons[1].pp[0]=0;gBattleMons[1].pp[3]=8;
  gBattleMons[0].statStages[STAT_ATK]=5;gBattleMons[1].statStages[STAT_DEF]=7;
  gLastMoves[0]=MOVE_TACKLE;gLastMoves[1]=MOVE_HARDEN;u16 selected=Slot(policy,14);
  for(u32 counter=1;counter<=255;counter++) {
   gBattleMons[who].volatiles.metronomeItemCounter=counter;
   assert(Mask()==14&&Slot(policy,14)==selected);
   assert(Choose(1)==HELIX_OPPONENT_EMITTED&&((emit[3]&255)==selected));
   assert(gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL&&gHelixOpponentView[9]==2);
   assert(gBattleMons[who].volatiles.metronomeItemCounter==counter);
  }
  gBattleMons[who].item=1;assert(Mask()==0&&Choose(1)==HELIX_OPPONENT_FALLBACK);
  gBattleMons[who].item=ITEM_NONE;gBattleMons[who].volatiles.disabledMove=MOVE_TACKLE;
  assert(Mask()==0&&Choose(1)==HELIX_OPPONENT_FALLBACK);
 }
}

static void Remote(void) {
 Fixture();style=2;bridge=1;assert(Choose(1)==HELIX_OPPONENT_WAITING);assert(emits==0&&publishes==1);
 assert(lastTail.style==2&&lastTail.battler==1&&lastTail.playerLegalMask==15&&lastTail.opponentLegalMask==15);
 assert(lastTail.battlers[0].hp==20&&lastTail.battlers[1].moves[2]==MOVE_SWIFT);
 assert(lastRequest.kind==6&&lastRequest.legalMask==0x7800&&lastRequest.fallbackId==13&&lastRequest.stateHash);
 gMain.vblankCounter1=10;assert(Choose(1)==HELIX_OPPONENT_WAITING&&publishes==1&&emits==0);
 response=11;responseSource=2;assert(Choose(1)==HELIX_OPPONENT_EMITTED);assert(emits==1&&emit[3]==0);
 assert(gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_JEV&&cancels==1);
 Fixture();style=2;bridge=1;assert(Choose(1)==2);response=11;responseSource=0;assert(Choose(1)==1);
 assert((emit[3]&255)==2&&gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL);
 Fixture();style=2;bridge=1;assert(Choose(1)==2);response=13;responseSource=0;assert(Choose(1)==1);
 assert((emit[3]&255)==2&&gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL);
 Fixture();bridge=1;assert(Choose(1)==2);response=14;responseSource=1;assert(Choose(1)==1);assert(gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_FIXTURE&&emit[3]==259);
 Fixture();bridge=1;assert(Choose(1)==2);gMain.vblankCounter1=30;assert(Choose(1)==1);assert(gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL&&emits==1);
 Fixture();style=2;bridge=1;assert(Choose(1)==2);response=11;responseSource=2;gBattleMons[0].hp=19;assert(Choose(1)==1);assert((emit[3]&255)==2&&gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL&&publishes==1);
 Fixture();style=2;bridge=1;assert(Choose(1)==2);response=13;responseSource=2;gBattleMons[1].pp[2]=0;assert(Choose(1)==1);assert((emit[3]&255)!=2&&gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL);
 Fixture();bridge=1;assert(Choose(1)==2);response=99;assert(Choose(1)==1);assert(gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL);
 Fixture();bridge=1;assert(Choose(1)==2);gBattleMons[0].status1=1;assert(Choose(1)==0);assert(emits==0&&cancels==1);
 Fixture();bridge=1;assert(Choose(1)==2);active=0;assert(Choose(1)==0);assert(emits==0&&cancels==1);
 Fixture();bridge=1;assert(Choose(1)==2);HelixOpponentReset();assert(cancels==1&&emits==0);
 Fixture();bridge=1;assert(Choose(1)==2);u32 hash=lastRequest.stateHash;gBattleMons[0].volatiles.confusionTimer=3;assert(Choose(1)==1);
 // Distinct private remaining confusion durations share the same public hash.
 Fixture();bridge=1;gBattleMons[0].volatiles.confusionTimer=1;assert(Choose(1)==2);u32 confused=lastRequest.stateHash;assert(confused!=hash);
 gBattleMons[0].volatiles.confusionTimer=4;memset(gRngValue,0,sizeof(gRngValue));memset(gChosenMoveByBattler,0,sizeof(gChosenMoveByBattler));assert(Choose(1)==2);assert(lastRequest.stateHash==confused);
}
static void ConfusionContinuation(void) {
 for(u32 founder=1;founder<=2;founder++)for(u32 who=0;who<2;who++)for(u32 policy=0;policy<4;policy++) {
  Fixture();style=policy;gHelixGenesisResolvedBattlers[0]=founder;gBattleResults.battleTurnCounter=3;
  gBattleMons[who].hp=9;gBattleMons[1].pp[0]=0;
  gBattleMons[who].volatiles.unableToUseMove=1;
  for(u32 duration=0;duration<=4;duration++) {
   gBattleMons[who].volatiles.confusionTimer=duration;
   assert(Mask()==14&&Choose(1)==HELIX_OPPONENT_EMITTED);
   assert(gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL);
   assert(gBattleMons[who].volatiles.unableToUseMove==1);
  }
  gBattleMons[who].volatiles.rampageTurns=1;assert(!Mask()&&Choose(1)==HELIX_OPPONENT_FALLBACK);
  gBattleMons[who].volatiles.rampageTurns=0;gBattleMons[who].volatiles.uproarTurns=1;
  assert(!Mask()&&Choose(1)==HELIX_OPPONENT_FALLBACK);
 }
}
static void InertAffection(void) {
 for(u32 founder=1;founder<=2;founder++)for(u32 policy=0;policy<4;policy++)for(u32 a=0;a<=5;a++)for(u32 b=0;b<=5;b++) {
  Fixture();style=policy;gHelixGenesisResolvedBattlers[0]=founder;gBattleResults.battleTurnCounter=2;
  gBattleMons[0].hp=17;gBattleMons[1].hp=9;gBattleMons[1].pp[0]=0;
  gBattleMons[0].statStages[STAT_ATK]=5;gBattleMons[1].statStages[STAT_DEF]=7;
  u16 expected=Slot(policy,14);gBattleMons[0].affectionHearts=a;gBattleMons[1].affectionHearts=b;
  if(a<3&&b<3) {
   assert(Mask()==14&&Slot(policy,14)==expected&&Choose(1)==HELIX_OPPONENT_EMITTED);
   assert((emit[3]&255)==expected&&gHelixOpponentView[2]==HELIX_OPPONENT_SOURCE_LOCAL);
   gBattleMons[0].status1=1;assert(!Mask()&&Choose(1)==HELIX_OPPONENT_FALLBACK);gBattleMons[0].status1=0;
   gBattleMons[0].item=1;assert(!Mask()&&Choose(1)==HELIX_OPPONENT_FALLBACK);
  } else assert(!Mask()&&Choose(1)==HELIX_OPPONENT_FALLBACK&&emits==0);
  assert(gBattleMons[0].affectionHearts==a&&gBattleMons[1].affectionHearts==b);
 }
 Fixture();gBattleMons[0].affectionHearts=255;assert(!Mask()&&Choose(1)==HELIX_OPPONENT_FALLBACK);
}
int main(int argc,char **argv) {assert(argc==2);if(!strcmp(argv[1],"styles"))Styles();else if(!strcmp(argv[1],"masks"))Masks();else if(!strcmp(argv[1],"gates"))Gates();else if(!strcmp(argv[1],"hidden"))Hidden();else if(!strcmp(argv[1],"remote"))Remote();else if(!strcmp(argv[1],"continuation"))OrdinaryTurnContinuation();else if(!strcmp(argv[1],"confusion"))ConfusionContinuation();else if(!strcmp(argv[1],"affection"))InertAffection();else if(!strcmp(argv[1],"disabled")){Fixture();bridge=1;assert(Choose(1)==0&&emits==0&&publishes==0);}else assert(0);return 0;}
'''

class NativeOpponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which('clang')
        if not compiler:
            raise AssertionError('clang required')
        cls.temp = tempfile.TemporaryDirectory(prefix='jev-opponent-')
        cls.addClassCleanup(cls.temp.cleanup)
        tmp = Path(cls.temp.name)
        (tmp / 'constants').mkdir()
        declaration, _ = _fixture.volatile_cases()
        stub = re.sub(r'struct Volatiles \{[^}]+\};', declaration, _fixture.STUB)
        (tmp / 'global.h').write_text(stub + EXTRA_STUB)
        for name in ('battle.h','battle_controllers.h','battle_setup.h','helix_genesis.h','helix_practice.h','constants/items.h','constants/trainers.h'):
            (tmp / name).write_text('#include "global.h"\n')
        harness = _fixture.HARNESS.split('static void Coherent(void)')[0]
        harness = harness.replace('static void OtherController(u32 battler) {(void)battler;}','')
        (tmp / 'main.c').write_text(harness + MAIN)
        cls.binary = tmp / 'test'
        command = [compiler,'-std=gnu17','-Wall','-Wextra','-Werror','-O1','-fsanitize=undefined',
                                 '-fno-sanitize-recover=all','-I',str(tmp),'-I',str(ROOT/'jev/native'),
                                 str(tmp/'main.c'),str(ROOT/'jev/native/helix_opponent.c'),'-o',str(cls.binary)]
        result = subprocess.run(command,capture_output=True,text=True,timeout=30)
        if result.returncode:
            raise AssertionError(result.stderr)

        cls.disabled = tmp / 'disabled'
        command[-1] = str(cls.disabled)
        result = subprocess.run(command + ['-DHELIX_PRACTICE_STYLES_ENABLED=0'],capture_output=True,text=True,timeout=30)
        if result.returncode:
            raise AssertionError(result.stderr)

    def case(self, name):
        result = subprocess.run([str(self.binary),name],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_four_public_styles_and_reactions(self): self.case('styles')
    def test_all_legal_pp_masks_never_return_illegal(self): self.case('masks')
    def test_opt_in_supported_context_and_revalidation(self): self.case('gates')
    def test_future_choices_rng_and_all_inputs_are_observational(self): self.case('hidden')
    def test_bridge_only_bounded_wait_sources_context_and_timeout(self): self.case('remote')
    def test_all_styles_continue_after_inert_item_counter_with_current_pp_and_stages(self): self.case('continuation')
    def test_confusion_self_hit_bookkeeping_continues_all_styles_but_rampage_uproar_refuse(self): self.case('confusion')
    def test_all_styles_accept_only_inert_affection_without_changing_engine(self): self.case('affection')

    def test_default_disabled_never_intercepts_or_requests(self):
        result = subprocess.run([str(self.disabled),'disabled'],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
