"""Compile the production observer against deterministic battle fixtures.

This checks read-only behavior and lifecycle, not native battle mechanics.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
STUB = r'''
#ifndef JEV_HOST_STUB
#define JEV_HOST_STUB
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;typedef int8_t s8;typedef uint16_t u16;typedef uint32_t u32;typedef u8 bool8;typedef u32 bool32;
#define EWRAM_DATA
#define STATIC_ASSERT(a,b) _Static_assert(a,#b)
#define TRUE 1
#define FALSE 0
#define NUM_BATTLE_STATS 8
#define ITEM_NONE 0
#define ABILITY_ILLUMINATE 35
#define AFFECTION_THREE_HEARTS 3
#define MOVE_NONE 0
#define MOVE_TACKLE 33
#define MOVE_GROWL 45
#define MOVE_WATER_GUN 55
#define MOVE_CONFUSION 93
#define MOVE_HARDEN 106
#define MOVE_SWIFT 129
#define MOVE_QUICK_ATTACK 98
#define MOVE_MUD_SLAP 189
#define TRAINER_HELIX_NOA 123
#define TRAINER_HELIX_PRACTICE 856
#define BATTLE_TYPE_TRAINER 8
#define BATTLE_TYPE_LINK 4
#define BATTLE_TYPE_RECORDED 16
#define BATTLE_TYPE_DOUBLE 1
#define GIMMICK_NONE 0
struct Volatiles {u32 unsupportedEffect;u16 disabledMove,encoredMove;u8 confusionTimer,usedMoves,weatherAbilityDone,terrainAbilityDone,tauntTimer,encoreTimer,throatChopTimer;};
struct BattlePokemon {u16 species,hp,maxHP,attack,defense,speed,spAttack,spDefense,moves[4],item,ability;u32 status1;u8 types[3],level,pp[4],affectionHearts;s8 statStages[8];struct Volatiles volatiles;};
struct FieldTimer {u8 mudSportTimer,waterSportTimer,wonderRoomTimer,magicRoomTimer,trickRoomTimer,terrain,terrainTimer,gravityTimer,fairyLockTimer;};
struct BattleGimmickData {u8 activeGimmick[4][6],playerSelect,toActivate;};
struct BattleStruct {u16 choicedMove[4];struct BattleGimmickData gimmick;};
struct BattleResults {u8 battleTurnCounter;};
struct Main {u32 vblankCounter1;u8 inBattle;u8 unknownMain[32];};
struct Trainer {u16 opponentA;};
extern struct Main gMain;
extern struct Trainer gTrainer;
#define TRAINER_BATTLE_PARAM gTrainer
extern struct BattlePokemon gBattleMons[4];
extern struct BattleStruct *gBattleStruct;
extern struct FieldTimer gFieldTimers;
extern struct BattleResults gBattleResults;
extern u16 gHelixGenesisResolvedBattlers[4],gLastMoves[4],gBattleWeather;
extern u32 gBattleTypeFlags,gFieldStatuses,gSideStatuses[2],gBattleControllerExecFlags;
extern u8 gBattlersCount,gBattleOutcome;
extern void (*gBattlerControllerFuncs[4])(u32);
void HandleInputChooseMove(u32 battler);
#endif
'''
HARNESS = r'''
#include "global.h"
#include "helix_decisions.h"
#include <assert.h>
struct Main gMain;
struct Trainer gTrainer;
struct BattlePokemon gBattleMons[4];
static struct BattleStruct battle;
struct BattleStruct *gBattleStruct=&battle;
struct FieldTimer gFieldTimers;
struct BattleResults gBattleResults;
u16 gHelixGenesisResolvedBattlers[4],gLastMoves[4],gBattleWeather;
u32 gBattleTypeFlags,gFieldStatuses,gSideStatuses[2],gBattleControllerExecFlags;
u8 gBattlersCount,gBattleOutcome;
void (*gBattlerControllerFuncs[4])(u32);
void HandleInputChooseMove(u32 battler) {(void)battler;}
static u32 gRngValue[4],gRng2Value[4];
static u16 gChosenMoveByBattler[4];
static u8 gChosenActionByBattler[4],gBattleCommunication[8],gFutureChoice[16];
static u8 inputCanaryBefore[64],inputCanaryAfter[64];
static void OtherController(u32 battler) {(void)battler;}
struct Inputs {
 struct Main main;struct Trainer trainer;struct BattlePokemon mons[4];
 struct BattleStruct battle,*pointer;struct FieldTimer timers;struct BattleResults results;
 u16 resolved[4],lastMoves[4],weather;u32 battleFlags,field,sides[2],exec;
 u8 count,outcome;void (*controllers[4])(u32);
 u32 rng[4],rng2[4];u16 chosenMoves[4];u8 chosenActions[4],communication[8],future[16],before[64],after[64];
};
static void Capture(struct Inputs *out) {
 memset(out,0,sizeof(*out));
 #define COPY(member,value) memcpy(&out->member,&(value),sizeof(out->member))
 COPY(main,gMain);COPY(trainer,gTrainer);COPY(mons,gBattleMons);COPY(battle,battle);COPY(pointer,gBattleStruct);
 COPY(timers,gFieldTimers);COPY(results,gBattleResults);COPY(resolved,gHelixGenesisResolvedBattlers);
 COPY(lastMoves,gLastMoves);COPY(weather,gBattleWeather);COPY(battleFlags,gBattleTypeFlags);COPY(field,gFieldStatuses);
 COPY(sides,gSideStatuses);COPY(exec,gBattleControllerExecFlags);COPY(count,gBattlersCount);COPY(outcome,gBattleOutcome);
 COPY(controllers,gBattlerControllerFuncs);COPY(rng,gRngValue);COPY(rng2,gRng2Value);COPY(chosenMoves,gChosenMoveByBattler);
 COPY(chosenActions,gChosenActionByBattler);COPY(communication,gBattleCommunication);COPY(future,gFutureChoice);
 COPY(before,inputCanaryBefore);COPY(after,inputCanaryAfter);
 #undef COPY
}
static void Coherent(void) {
 const struct HelixDecisionSnapshot snap=gHelixDecisionSnapshot;
 const u32 descriptor[16]={0x3156454A,1,196,64,64,128,192,24,28,32,48,50,12,16,20,1};
 for(u32 i=0;i<16;i++)assert(gHelixDecisionDescriptor[i]==descriptor[i]);
 assert(snap.magic==0x3156454A&&snap.version==1&&snap.size==196);
 assert(snap.sequence&&!(snap.sequence&1)&&snap.sequence==snap.sequenceEnd);
 assert(!snap.reservedLanguage&&!snap.reserved);
 if(snap.status) {
  const u8 *bytes=(const u8*)&snap;u32 hash=2166136261u;
  for(u32 i=28;i<192;i++)hash=(hash^bytes[i])*16777619u;
  assert(snap.stateHash==hash);
 } else assert(!snap.stateHash);
 if(snap.status!=HELIX_DECISION_READY)assert(!snap.legalMask&&!snap.opponentLegalMask&&!snap.battlers[0].legalMask&&!snap.battlers[1].legalMask);
}
static bool32 practiceActive;
bool32 HelixPractice_IsActive(void) { return practiceActive; }
static void Unchanged(const struct Inputs *before) {struct Inputs after;Capture(&after);assert(!memcmp(before,&after,sizeof(after)));Coherent();}
static void CheckedPublish(u32 battler,u32 menu) {struct Inputs before;Capture(&before);HelixDecisionsPublish(battler,menu);Unchanged(&before);}
static void CheckedTick(void) {struct Inputs before;Capture(&before);HelixDecisionsTick();Unchanged(&before);}
static void CheckedInvalidate(void) {struct Inputs before;Capture(&before);HelixDecisionsInvalidate();Unchanged(&before);}
static void CheckedBegin(void) {struct Inputs before;Capture(&before);HelixDecisionsBeginBattle();Unchanged(&before);}
#define HelixDecisionsPublish CheckedPublish
#define HelixDecisionsTick CheckedTick
#define HelixDecisionsInvalidate CheckedInvalidate
#define HelixDecisionsBeginBattle CheckedBegin
static void tick(void) {gMain.vblankCounter1++;HelixDecisionsPublish(0,2);HelixDecisionsTick();}
static void Fixture(void) {
 practiceActive=FALSE;
 memset(gBattleMons,0,sizeof(gBattleMons));memset(&battle,0,sizeof(battle));memset(&gMain,0,sizeof(gMain));
 memset(&gFieldTimers,0,sizeof(gFieldTimers));memset(&gBattleResults,0,sizeof(gBattleResults));
 memset(gLastMoves,0,sizeof(gLastMoves));memset(gSideStatuses,0,sizeof(gSideStatuses));
 gMain.inBattle=1;gMain.vblankCounter1=100;gTrainer.opponentA=TRAINER_HELIX_NOA;gBattleStruct=&battle;
 gBattlersCount=2;gBattleTypeFlags=BATTLE_TYPE_TRAINER;gFieldStatuses=0;gBattleWeather=0;gBattleOutcome=0;
 gHelixGenesisResolvedBattlers[0]=1;gHelixGenesisResolvedBattlers[1]=3;
 gBattleControllerExecFlags=1;gBattlerControllerFuncs[0]=HandleInputChooseMove;
 for(u32 i=0;i<64;i++){inputCanaryBefore[i]=i^0x55;inputCanaryAfter[i]=i^0xaa;}
 for(u32 i=0;i<4;i++){gRngValue[i]=0x11223344u+i;gRng2Value[i]=0xaabbcc00u+i;gChosenMoveByBattler[i]=500+i;gChosenActionByBattler[i]=i;}
 for(u32 i=0;i<8;i++)gBattleCommunication[i]=i^0x42;
 for(u32 i=0;i<16;i++)gFutureChoice[i]=i^0x87;
 for(u32 i=0;i<sizeof(gMain.unknownMain);i++)gMain.unknownMain[i]=i^0x99;
 const u16 moves[4]={MOVE_TACKLE,MOVE_WATER_GUN,MOVE_CONFUSION,MOVE_GROWL};
 for(u32 n=0;n<2;n++) {
  struct BattlePokemon *mon=&gBattleMons[n];mon->species=1600+n;mon->hp=20;mon->maxHP=25;mon->ability=35;mon->level=5;
  mon->attack=13;mon->defense=11;mon->speed=15;mon->spAttack=14;mon->spDefense=12;
  for(u32 i=0;i<4;i++){mon->moves[i]=moves[i];mon->pp[i]=20+i;}
  for(u32 i=0;i<8;i++)mon->statStages[i]=6;
 }
 HelixDecisionsInvalidate();HelixDecisionsBeginBattle();
}
static void ExpectFlag(u32 flag) {tick();assert(gHelixDecisionSnapshot.status==HELIX_DECISION_UNSUPPORTED);assert(gHelixDecisionSnapshot.unsupported&flag);}

static void Lifecycle(void) {
 struct BattlePokemon original[4];struct BattleStruct oldBattle;u32 revision,epoch;
 HelixDecisionsInvalidate();
 assert(gHelixDecisionSnapshot.magic==HELIX_DECISION_MAGIC && gHelixDecisionSnapshot.status==0);
 gMain.inBattle=1;gTrainer.opponentA=TRAINER_HELIX_NOA;gBattlersCount=2;gBattleTypeFlags=BATTLE_TYPE_TRAINER;
 gHelixGenesisResolvedBattlers[0]=1;gHelixGenesisResolvedBattlers[1]=3;
 gBattleControllerExecFlags=1;gBattlerControllerFuncs[0]=HandleInputChooseMove;
 for(u32 n=0;n<2;n++) {gBattleMons[n].hp=20;gBattleMons[n].maxHP=20;gBattleMons[n].ability=35;
  gBattleMons[n].level=5;gBattleMons[n].moves[0]=33;gBattleMons[n].pp[0]=35;gBattleMons[n].moves[1]=55;gBattleMons[n].pp[1]=25;}
 memcpy(original,gBattleMons,sizeof(original));oldBattle=battle;
 HelixDecisionsBeginBattle();tick();
 assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY && gHelixDecisionSnapshot.legalMask==3);
 assert(!memcmp(original,gBattleMons,sizeof(original)) && !memcmp(&oldBattle,&battle,sizeof(battle)));
 assert(gHelixDecisionSnapshot.sequence==gHelixDecisionSnapshot.sequenceEnd && !(gHelixDecisionSnapshot.sequence&1));
 revision=gHelixDecisionSnapshot.revision;epoch=gHelixDecisionSnapshot.battleEpoch;tick();
 assert(gHelixDecisionSnapshot.revision==revision && gHelixDecisionSnapshot.battleEpoch==epoch);
 HelixDecisionsTick();assert(gHelixDecisionSnapshot.status==0);tick();
 assert(gHelixDecisionSnapshot.battleEpoch==epoch);
 gBattleResults.battleTurnCounter++;HelixDecisionsInvalidate();tick();assert(gHelixDecisionSnapshot.battleEpoch==epoch);
 HelixDecisionsBeginBattle();tick();assert(gHelixDecisionSnapshot.battleEpoch==epoch+1);
 gBattleMons[1].volatiles.confusionTimer=4;tick();assert(gHelixDecisionSnapshot.battlers[1].confusionTurns==1);
 assert(gBattleMons[1].volatiles.confusionTimer==4);
 gBattleMons[0].volatiles.unsupportedEffect=1;tick();assert(gHelixDecisionSnapshot.status==2 && !gHelixDecisionSnapshot.legalMask);
 assert(!gHelixDecisionSnapshot.battlers[0].legalMask);gBattleMons[0].volatiles.unsupportedEffect=0;
 gBattleMons[0].pp[0]=0;tick();assert(gHelixDecisionSnapshot.legalMask==2);
 gBattleMons[0].pp[1]=0;tick();assert(gHelixDecisionSnapshot.status==2 && !gHelixDecisionSnapshot.legalMask);
 gBattleMons[0].pp[0]=5;gBattleMons[0].affectionHearts=3;tick();assert(gHelixDecisionSnapshot.unsupported&HELIX_DECISION_STATUS);
 gBattleMons[0].affectionHearts=0;battle.gimmick.playerSelect=1;tick();assert(gHelixDecisionSnapshot.unsupported&HELIX_DECISION_GIMMICK);
 battle.gimmick.playerSelect=0;gBattleControllerExecFlags=0;tick();assert(gHelixDecisionSnapshot.status==0);
 return;
}
'''


EXTRA = r'''
static void AllMasks(void) {
 for(u32 founder=1;founder<=2;founder++)for(u32 own=0;own<16;own++)for(u32 enemy=0;enemy<16;enemy++) {
  Fixture();gHelixGenesisResolvedBattlers[0]=founder;
  for(u32 i=0;i<4;i++){gBattleMons[0].pp[i]=(own&(1u<<i))?20:0;gBattleMons[1].pp[i]=(enemy&(1u<<i))?20:0;}
  tick();
  if(own&&enemy){assert(gHelixDecisionSnapshot.status==1);assert(gHelixDecisionSnapshot.legalMask==own&&gHelixDecisionSnapshot.opponentLegalMask==enemy);}
  else assert(gHelixDecisionSnapshot.status==2&&(gHelixDecisionSnapshot.unsupported&HELIX_DECISION_NO_MOVES));
  for(u32 i=0;i<4;i++)gBattleMons[0].moves[i]=MOVE_NONE;
  ExpectFlag(HELIX_DECISION_NO_MOVES);
 }
}
static void Boundaries(void) {
 for(u32 which=0;which<9;which++) {
  Fixture();tick();u32 epoch=gHelixDecisionSnapshot.battleEpoch;
  if(which==0)gMain.inBattle=0;
  if(which==1)gBattleStruct=0;
  if(which==2)gBattleOutcome=1;
  if(which==3)gTrainer.opponentA=999;
  if(which==4)gBattlerControllerFuncs[0]=OtherController;
  if(which==5)gBattleControllerExecFlags=0;
  if(which==6)HelixDecisionsPublish(0,1);
  if(which==7)HelixDecisionsPublish(1,2);
  if(which==8)HelixDecisionsPublish(0,99);
  if(which<6)HelixDecisionsPublish(0,2); // Even a late publication cannot override native gating.
  HelixDecisionsTick();assert(gHelixDecisionSnapshot.status==0&&gHelixDecisionSnapshot.battleEpoch==epoch);
  HelixDecisionsTick();assert(gHelixDecisionSnapshot.status==0&&gHelixDecisionSnapshot.battleEpoch==epoch);
 }
 for(u32 who=0;who<2;who++){Fixture();gBattleMons[who].hp=0;tick();assert(gHelixDecisionSnapshot.status==HELIX_DECISION_NOT_MENU);}
 Fixture();tick();u32 epoch=gHelixDecisionSnapshot.battleEpoch;
 for(u32 repeat=0;repeat<50;repeat++){HelixDecisionsTick();tick();assert(gHelixDecisionSnapshot.battleEpoch==epoch);gBattleResults.battleTurnCounter++;}
 HelixDecisionsBeginBattle();tick();assert(gHelixDecisionSnapshot.battleEpoch==epoch+1);
}
static void Unsupported(void) {
 for(u32 who=0;who<2;who++) {
  Fixture();gBattleMons[who].ability=36;ExpectFlag(HELIX_DECISION_ITEM_ABILITY);
  Fixture();gBattleMons[who].item=1;ExpectFlag(HELIX_DECISION_ITEM_ABILITY);
  for(u32 bit=0;bit<32;bit++){Fixture();gBattleMons[who].status1=1u<<bit;ExpectFlag(HELIX_DECISION_STATUS);}
  Fixture();gBattleMons[who].affectionHearts=3;ExpectFlag(HELIX_DECISION_STATUS);
  for(u32 slot=0;slot<4;slot++){Fixture();gBattleMons[who].moves[slot]=999;ExpectFlag(HELIX_DECISION_BAD_MOVE);}
  Fixture();gHelixGenesisResolvedBattlers[who]=0;ExpectFlag(HELIX_DECISION_BAD_INDIVIDUAL);
 }
 const u32 badBattle[]={0,BATTLE_TYPE_TRAINER|BATTLE_TYPE_LINK,BATTLE_TYPE_TRAINER|BATTLE_TYPE_DOUBLE,BATTLE_TYPE_TRAINER|BATTLE_TYPE_RECORDED};
 for(u32 i=0;i<4;i++){Fixture();gBattleTypeFlags=badBattle[i];ExpectFlag(HELIX_DECISION_BAD_BATTLE);}
 for(u32 count=0;count<=4;count++)if(count!=2){Fixture();gBattlersCount=count;ExpectFlag(HELIX_DECISION_BAD_BATTLE);}
 for(u32 bit=0;bit<16;bit++){Fixture();gBattleWeather=1u<<bit;ExpectFlag(HELIX_DECISION_FIELD);}
 for(u32 bit=0;bit<32;bit++){
  Fixture();gFieldStatuses=1u<<bit;ExpectFlag(HELIX_DECISION_FIELD);
  for(u32 side=0;side<2;side++){Fixture();gSideStatuses[side]=1u<<bit;ExpectFlag(HELIX_DECISION_FIELD);}
 }
 for(u32 byte=0;byte<sizeof(gFieldTimers);byte++)for(u32 bit=0;bit<8;bit++){
  Fixture();((u8*)&gFieldTimers)[byte]=1u<<bit;ExpectFlag(HELIX_DECISION_FIELD);
 }
 for(u32 byte=0;byte<sizeof(battle.gimmick.activeGimmick);byte++){
  Fixture();((u8*)battle.gimmick.activeGimmick)[byte]=1;ExpectFlag(HELIX_DECISION_GIMMICK);
 }
 Fixture();battle.gimmick.playerSelect=1;ExpectFlag(HELIX_DECISION_GIMMICK);
 Fixture();battle.gimmick.toActivate=1;ExpectFlag(HELIX_DECISION_GIMMICK);
}
static void RevisionAndPublicFacts(void) {
 Fixture();tick();u32 hash=gHelixDecisionSnapshot.stateHash,revision=gHelixDecisionSnapshot.revision;
 for(u32 n=0;n<2;n++) {
  const volatile struct HelixDecisionBattler *out=&gHelixDecisionSnapshot.battlers[n];
  assert(out->species==gBattleMons[n].species&&out->hp==20&&out->maxHp==25&&out->attack==13&&out->speed==15);
  assert(out->ability==35&&out->legalMask==15);
 }
 for(u32 i=0;i<10;i++){tick();assert(gHelixDecisionSnapshot.stateHash==hash&&gHelixDecisionSnapshot.revision==revision);}
 gBattleMons[0].hp--;tick();assert(gHelixDecisionSnapshot.stateHash!=hash&&gHelixDecisionSnapshot.revision==revision+1);
 hash=gHelixDecisionSnapshot.stateHash;revision=gHelixDecisionSnapshot.revision;
 gChosenMoveByBattler[1]=777;gFutureChoice[0]^=0xff;gRngValue[2]^=0xffffffff;gRng2Value[1]^=0xffffffff;
 tick();assert(gHelixDecisionSnapshot.stateHash==hash&&gHelixDecisionSnapshot.revision==revision);
 for(u32 duration=1;duration<=16;duration++) {
  gBattleMons[1].volatiles.confusionTimer=duration;tick();
  assert(gHelixDecisionSnapshot.battlers[1].confusionTurns==1);
  if(duration==1){hash=gHelixDecisionSnapshot.stateHash;revision=gHelixDecisionSnapshot.revision;}
  else assert(gHelixDecisionSnapshot.stateHash==hash&&gHelixDecisionSnapshot.revision==revision);
 }
}
/*VOLATILE_CASES*/

static void CallbackOrder(void) {
 Fixture();struct Inputs before;Capture(&before);
 HelixDecisionsPublish(0,2);Unchanged(&before);
 assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY&&gHelixDecisionSnapshot.frame==gMain.vblankCounter1);
 u32 hash=gHelixDecisionSnapshot.stateHash,revision=gHelixDecisionSnapshot.revision,seq=gHelixDecisionSnapshot.sequence;
 HelixDecisionsTick();Unchanged(&before);
 assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY&&gHelixDecisionSnapshot.stateHash==hash);
 assert(gHelixDecisionSnapshot.revision==revision&&gHelixDecisionSnapshot.sequence==seq+2);
 gMain.vblankCounter1++;Capture(&before);HelixDecisionsPublish(0,2);Unchanged(&before);
 assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY&&gHelixDecisionSnapshot.frame==gMain.vblankCounter1);
 gBattleControllerExecFlags=0;Capture(&before);HelixDecisionsTick();Unchanged(&before);
 assert(gHelixDecisionSnapshot.status==HELIX_DECISION_INACTIVE);
}

static void PracticeScope(void) {
 for(u16 founder=1;founder<=2;founder++) {
  Fixture();gHelixGenesisResolvedBattlers[0]=founder;gTrainer.opponentA=TRAINER_HELIX_PRACTICE;
  tick();assert(!gHelixDecisionSnapshot.status&&!practiceActive);
  practiceActive=TRUE;tick();assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY&&practiceActive);
  assert(gHelixDecisionSnapshot.founder==founder&&gHelixDecisionSnapshot.legalMask==15);
  practiceActive=FALSE;tick();assert(!gHelixDecisionSnapshot.status);
  practiceActive=TRUE;gTrainer.opponentA=857;tick();assert(!gHelixDecisionSnapshot.status&&practiceActive);
  gTrainer.opponentA=TRAINER_HELIX_PRACTICE;gHelixGenesisResolvedBattlers[1]=2;
  ExpectFlag(HELIX_DECISION_BAD_INDIVIDUAL);
  gHelixGenesisResolvedBattlers[1]=3;gBattleMons[0].status1=1;ExpectFlag(HELIX_DECISION_STATUS);
  practiceActive=FALSE;gTrainer.opponentA=TRAINER_HELIX_NOA;gBattleMons[0].status1=0;
  tick();assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY&&!practiceActive);
 }
}
static void OrdinaryTurnContinuation(void) {
 for(u32 founder=1;founder<=2;founder++)for(u32 who=0;who<2;who++) {
  Fixture();gHelixGenesisResolvedBattlers[0]=founder;
  gBattleResults.battleTurnCounter=2;gBattleMons[0].hp=17;gBattleMons[1].hp=9;
  gBattleMons[0].pp[0]=0;gBattleMons[1].pp[3]=8;
  gBattleMons[0].statStages[1]=5;gBattleMons[1].statStages[2]=7;
  gLastMoves[0]=MOVE_TACKLE;gLastMoves[1]=MOVE_HARDEN;
  tick();u32 hash=gHelixDecisionSnapshot.stateHash,revision=gHelixDecisionSnapshot.revision;
  for(u32 counter=1;counter<=255;counter++) {
   gBattleMons[who].volatiles.metronomeItemCounter=counter;tick();
   assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY);
   assert(gHelixDecisionSnapshot.stateHash==hash&&gHelixDecisionSnapshot.revision==revision);
   assert(gHelixDecisionSnapshot.turn==2&&gHelixDecisionSnapshot.legalMask==14&&gHelixDecisionSnapshot.opponentLegalMask==15);
   assert(gHelixDecisionSnapshot.battlers[0].hp==17&&gHelixDecisionSnapshot.battlers[1].hp==9);
   assert(gHelixDecisionSnapshot.battlers[0].stages[1]==5&&gHelixDecisionSnapshot.battlers[1].stages[2]==7);
   assert(gHelixDecisionSnapshot.battlers[1].pp[3]==8&&gBattleMons[who].volatiles.metronomeItemCounter==counter);
  }
  gBattleMons[who].item=1;ExpectFlag(HELIX_DECISION_ITEM_ABILITY);
  gBattleMons[who].item=ITEM_NONE;gBattleMons[who].volatiles.disabledMove=MOVE_TACKLE;
  ExpectFlag(HELIX_DECISION_VOLATILE);
 }
}
static void ConfusionContinuation(void) {
 for(u32 founder=1;founder<=2;founder++)for(u32 who=0;who<2;who++) {
  Fixture();gHelixGenesisResolvedBattlers[0]=founder;gBattleResults.battleTurnCounter=3;
  gBattleMons[who].hp=9;gBattleMons[who].pp[0]=0;
  gBattleMons[who].volatiles.unableToUseMove=1;
  for(u32 duration=0;duration<=4;duration++) {
   gBattleMons[who].volatiles.confusionTimer=duration;tick();
   assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY);
   assert(gHelixDecisionSnapshot.battlers[who].confusionTurns==(duration!=0));
   assert(gHelixDecisionSnapshot.battlers[who].legalMask==14);
   assert(gBattleMons[who].volatiles.unableToUseMove==1);
  }
  gBattleMons[who].volatiles.rampageTurns=1;ExpectFlag(HELIX_DECISION_VOLATILE);
  gBattleMons[who].volatiles.rampageTurns=0;gBattleMons[who].volatiles.uproarTurns=1;
  ExpectFlag(HELIX_DECISION_VOLATILE);
 }
}
static void InertAffection(void) {
 for(u32 founder=1;founder<=2;founder++)for(u32 a=0;a<=5;a++)for(u32 b=0;b<=5;b++) {
  Fixture();gHelixGenesisResolvedBattlers[0]=founder;gBattleResults.battleTurnCounter=2;
  gBattleMons[0].hp=17;gBattleMons[1].hp=9;gBattleMons[0].pp[0]=0;
  gBattleMons[0].statStages[1]=5;gBattleMons[1].statStages[2]=7;tick();
  u32 hash=gHelixDecisionSnapshot.stateHash,revision=gHelixDecisionSnapshot.revision;
  gBattleMons[0].affectionHearts=a;gBattleMons[1].affectionHearts=b;tick();
  if(a<3&&b<3) {
   assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY&&gHelixDecisionSnapshot.legalMask==14);
   assert(gHelixDecisionSnapshot.stateHash==hash&&gHelixDecisionSnapshot.revision==revision);
   assert(gHelixDecisionSnapshot.battlers[0].hp==17&&gHelixDecisionSnapshot.battlers[1].stages[2]==7);
   gBattleMons[0].status1=1;ExpectFlag(HELIX_DECISION_STATUS);gBattleMons[0].status1=0;
   gBattleMons[0].item=1;ExpectFlag(HELIX_DECISION_ITEM_ABILITY);
  } else assert(gHelixDecisionSnapshot.status==HELIX_DECISION_UNSUPPORTED
                &&gHelixDecisionSnapshot.unsupported==HELIX_DECISION_STATUS
                &&!gHelixDecisionSnapshot.legalMask&&!gHelixDecisionSnapshot.opponentLegalMask);
  assert(gBattleMons[0].affectionHearts==a&&gBattleMons[1].affectionHearts==b);
 }
 Fixture();gBattleMons[0].affectionHearts=255;ExpectFlag(HELIX_DECISION_STATUS);
}
int main(int argc,char **argv) {
 assert(argc==2);
 if(!strcmp(argv[1],"lifecycle"))Lifecycle();
 else if(!strcmp(argv[1],"masks"))AllMasks();
 else if(!strcmp(argv[1],"boundaries"))Boundaries();
 else if(!strcmp(argv[1],"unsupported"))Unsupported();
 else if(!strcmp(argv[1],"facts"))RevisionAndPublicFacts();
 else if(!strcmp(argv[1],"volatiles"))VolatileCases();
 else if(!strcmp(argv[1],"practice"))PracticeScope();
 else if(!strcmp(argv[1],"callbacks"))CallbackOrder();
 else if(!strcmp(argv[1],"continuation"))OrdinaryTurnContinuation();
 else if(!strcmp(argv[1],"confusion"))ConfusionContinuation();
 else if(!strcmp(argv[1],"affection"))InertAffection();
 else assert(0);
 return 0;
}
'''


def volatile_cases():
    # Host stubs retain every current volatile name, but use u32 members rather
    # than claiming the host ABI matches the target's packed bitfield layout.
    source = (ROOT / 'game/include/constants/battle.h').read_text()
    fields = re.findall(r'F\(VOLATILE_\w+,\s*(\w+),', source)
    assert len(fields) > 100 and len(fields) == len(set(fields))
    allowed = {'confusionTimer', 'usedMoves', 'metronomeItemCounter', 'unableToUseMove', 'weatherAbilityDone', 'terrainAbilityDone'}
    cases = []
    for field in fields:
        status = 'HELIX_DECISION_READY' if field in allowed else 'HELIX_DECISION_UNSUPPORTED'
        cases.append(f'Fixture();gBattleMons[who].volatiles.{field}=1;tick();assert(gHelixDecisionSnapshot.status=={status});')
    declaration = 'struct Volatiles {' + ''.join(f'u32 {field};' for field in fields) + 'u32 unsupportedEffect;};'
    body = 'static void VolatileCases(void){for(u32 who=0;who<2;who++){' + ''.join(cases) + '}}'
    return declaration, body


class NativeSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("clang")
        if compiler is None:
            raise AssertionError("clang required for native decision checks")
        cls.temp = tempfile.TemporaryDirectory(prefix="jev-native-observer-")
        cls.addClassCleanup(cls.temp.cleanup)
        tmp = Path(cls.temp.name)
        (tmp / "constants").mkdir()
        declaration, cases = volatile_cases()
        stub = re.sub(r"struct Volatiles \{[^}]+\};", declaration, STUB)
        (tmp / "global.h").write_text(stub)
        for name in ("battle.h", "battle_controllers.h", "battle_setup.h", "helix_genesis.h",
                     "constants/items.h", "constants/trainers.h"):
            (tmp / name).write_text('#include "global.h"\n')
        (tmp / "main.c").write_text(HARNESS + EXTRA.replace('/*VOLATILE_CASES*/', cases))
        cls.executable = tmp / "test"
        result = subprocess.run([compiler, "-std=gnu17", "-Wall", "-Wextra", "-Werror", "-O1",
                        "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        "-I", str(tmp), "-I", str(ROOT / "jev/native"), str(tmp / "main.c"),
                        str(ROOT / "jev/native/helix_decisions.c"), "-o", str(cls.executable)],
                       capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise AssertionError(result.stderr)

    def case(self, name):
        result = subprocess.run([str(self.executable), name], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_all_input_globals_rng_and_chosen_actions_remain_unchanged(self): self.case('lifecycle')
    def test_both_founders_every_pair_of_pp_masks_and_native_zero_candidates(self): self.case('masks')
    def test_menu_exit_late_publication_and_begin_battle_only_epoch(self): self.case('boundaries')
    def test_unsupported_mechanics_and_each_field_timer_gimmick_byte_refused(self): self.case('unsupported')
    def test_full_public_facts_hash_sequence_and_no_hidden_rng_or_duration(self): self.case('facts')
    def test_every_declared_volatile_is_supported_or_fail_closed(self): self.case('volatiles')
    def test_cb1_publish_ready_before_input_then_cb2_revalidates_controller(self): self.case('callbacks')
    def test_only_authenticated_practice_or_original_noa_readonly_scope(self): self.case('practice')
    def test_ordinary_later_turn_bookkeeping_preserves_pp_stages_and_item_guards(self): self.case('continuation')
    def test_previous_confusion_self_hit_keeps_public_condition_and_rejects_rampage_uproar(self): self.case('confusion')
    def test_affection_zero_to_two_is_inert_three_to_five_still_fail_closed(self): self.case('affection')


if __name__ == "__main__":
    unittest.main()
