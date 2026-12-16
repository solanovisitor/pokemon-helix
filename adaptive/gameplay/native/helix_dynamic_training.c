#include "global.h"
#include "helix_dynamic.h"
#include "helix_dynamic_successor.h"
#include "helix_dynamic_training.h"
#include "helix_dynamic_history.h"
#include "helix_practice.h"
#include "helix_tactical_training.h"
#include "helix_genesis.h"
#include "helix_signal.h"
#include "event_data.h"
#include "main.h"
#include "pokemon.h"
#include "save.h"
#include "constants/battle.h"
static EWRAM_DATA struct {
    u32 phase,slot,node,serial,programCrc,token,mutation,generation;
    u8 storeId[16],instance[16],package[32];
} sTraining={0};
static struct HelixContentStorage *Store(void)
{ return (struct HelixContentStorage *)gSaveBlock1Ptr->helixContentStorage; }
static bool32 Bound(void)
{
    const struct HqpProgram *program=HelixDynamicResident();
    const struct HelixContentCheckpoint *slot;
    if(!sTraining.phase || !HelixDynamicProgramBound() || HelixContentStorage_Validate(Store())!=HELIX_STORAGE_OK
        || sTraining.slot!=HelixDynamicResidentSlot() || sTraining.node!=HelixDynamicResidentNode()
        || sTraining.serial!=program->serial || sTraining.programCrc!=program->crc
        || sTraining.token!=gHelixDynamicMailbox.sequence || sTraining.mutation!=Store()->mutationRevision
        || sTraining.generation!=gSaveCounter || memcmp(sTraining.storeId,Store()->storeId,16)
        || memcmp(sTraining.instance,program->instance,16) || memcmp(sTraining.package,program->package,32)) return FALSE;
    slot=&Store()->slots[sTraining.slot];
    return slot->pendingEffect==sTraining.node && slot->pendingBinding==sTraining.programCrc
        && slot->pendingToken==sTraining.token;
}
void HelixDynamicTrainingReset(void) { memset(&sTraining,0,sizeof(sTraining)); }
bool32 HelixDynamicTrainingAvailable(void)
{
    struct BoxPokemon founder;u32 i;u8 trial=0,field=0;u16 previous=gSpecialVar_Result;
    bool32 available;
    if(sTraining.phase==2) return Bound();
    if(sTraining.phase || gMain.inBattle || !HelixGenesisCanContinue() || gPartiesCount[B_TRAINER_PLAYER]!=1
        || HelixSignalInspect(&founder)!=HELIX_SIGNAL_READY
        || memcmp(&founder,&gParties[B_TRAINER_PLAYER][0].box,sizeof(founder))) return FALSE;
    for(i=0;i<8;i++) {if(FlagGet(0x8f0+i)) trial|=1u<<i;if(FlagGet(0x8f8+i)) field|=1u<<i;}
    if(!(trial==0 || trial==0xa1 || trial==0xa3 || trial==0xa5 || trial==0xa7)
        || !(field==0 || (field>=0xb1 && field<=0xb6))) return FALSE;
    GetHelixPracticeState();available=gSpecialVar_Result==1;
    gSpecialVar_Result=previous;return available;
}
void GetHelixDynamicActionCapability(void)
{
    const struct HqpProgram *program=HelixDynamicResident();u32 node=HelixDynamicResidentNode();
    gSpecialVar_Result=HelixDynamicProgramBound() && program->nodes[node].op==HQP_ACTION
        ?program->nodes[node].capability:0;
}
void BeginHelixDynamicTraining(void)
{
    const struct HqpProgram *program=HelixDynamicResident();u32 slot=HelixDynamicResidentSlot(),node=HelixDynamicResidentNode(),result;
    u16 previous=gSpecialVar_0x8004;
    gSpecialVar_Result=0;
    if(!HelixDynamicProgramBound() || program->nodes[node].op!=HQP_ACTION || program->nodes[node].capability!=9
        || program->nodes[node].argument || program->nodes[node].condition || sTraining.phase) return;
    if(Store()->slots[slot].committedEffects[0]&(1u<<node)) {gSpecialVar_Result=2;return;}
    if(Store()->mutationRevision>0xfffffffbu || !HelixDynamicTrainingAvailable()) return;
    result=HelixContentStorage_StageSegmentEffect(Store(),slot,program->serial,HqpSegment(program),node,program->crc,gHelixDynamicMailbox.sequence);
    if(result!=HELIX_STORAGE_OK) return;
    sTraining.phase=1;sTraining.slot=slot;sTraining.node=node;sTraining.serial=program->serial;
    sTraining.programCrc=program->crc;sTraining.token=gHelixDynamicMailbox.sequence;
    sTraining.mutation=Store()->mutationRevision;sTraining.generation=gSaveCounter;
    memcpy(sTraining.storeId,Store()->storeId,16);memcpy(sTraining.instance,program->instance,16);memcpy(sTraining.package,program->package,32);
    gSpecialVar_0x8004=HELIX_TRAINING_STYLE_REQUEST;PrepareHelixPractice();gSpecialVar_0x8004=previous;
    if(gSpecialVar_Result!=1) {
        HelixContentStorage_CancelPending(Store());HelixDynamicTrainingReset();gSpecialVar_Result=0;return;
    }
    HelixHistoryRecord(Store(),gSaveCounter,gMain.vblankCounter1,slot,node,HELIX_HISTORY_ATTEMPT,0,HELIX_HISTORY_NONE,1,node);
}
void FinishHelixDynamicTraining(void)
{
    bool32 active=sTraining.phase==1 && HelixTrainingIsActive();
    u32 receipt,outcome;
    /* Authored finish authenticates its private native run and restores the
     * entire party/bag/money before exposing a receipt. Training has no old
     * practice-counter increment; that counter must not be fabricated. */
    FinishHelixPractice();receipt=gSpecialVar_Result;outcome=gHelixPracticeView.outcome;
    if(!active || !receipt || outcome!=B_OUTCOME_WON || gMain.inBattle || !Bound()) {
        if(HelixContentStorage_Validate(Store())==HELIX_STORAGE_OK) HelixContentStorage_CancelPending(Store());
        HelixDynamicTrainingReset();gSpecialVar_Result=0;return;
    }
    sTraining.phase=2;gSpecialVar_Result=1;
}
u32 HelixDynamicTrainingCommit(void)
{
    if(sTraining.phase!=2 || gMain.inBattle || !Bound()) return 0;
    HelixDynamicTrainingReset();return 1;
}
