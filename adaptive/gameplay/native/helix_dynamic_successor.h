#ifndef GUARD_HELIX_DYNAMIC_SUCCESSOR_H
#define GUARD_HELIX_DYNAMIC_SUCCESSOR_H
#include "global.h"
#include "helix_quest_successor.h"
struct HelixSuccessorMailbox {
    u32 magic,version,bytes,state,sequence,slot,goal,checkpoint,mutation,receipt,generation,revision;
    u8 storeId[16],oldPackage[32],instance[16];
    u32 responseCrc,result,resultMutation,reserved; /* HNS2 reserved=old segment; state2/resultMutation=archive ACK for goal4. */
};
extern volatile struct HelixSuccessorMailbox gHelixSuccessorMailbox;
extern const u32 gHelixSuccessorDescriptor[16];
void GetHelixSegmentBoundary(void);
void ShowHelixSegmentMenu(void);
void BufferHelixSegmentNeedsSave(void);
void GetHelixSuccessorAvailable(void);
void ShowHelixSuccessorMenu(void);
void ShowHelixSuccessorGoals(void);
void BeginHelixSuccessor(void);
void BufferHelixSuccessorReview(void);
void AcceptHelixSuccessor(void);
void CancelHelixSuccessor(void);
void HelixSuccessorAfterLoad(void);
bool32 HelixSuccessorBusy(void);
/* Native-only adapter access; none are host mailbox pointers. */
struct HqpProgram *HelixDynamicResident(void);
u32 HelixDynamicResidentSlot(void);
bool32 HelixDynamicCaptureForSuccessor(u32 sequence);
void HelixDynamicSuccessorAccepted(void);
#endif
