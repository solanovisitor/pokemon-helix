#ifndef GUARD_HELIX_DYNAMIC_H
#define GUARD_HELIX_DYNAMIC_H
#include "global.h"
#include "helix_quest_program.h"

/* Stable integer arrays avoid bitfields/pointers in the read-only snapshot. */
struct HelixTrainerSnapshot {
    u32 header[32];
    u32 party[6][20];
    u16 inventory[256][4];
    u8 storage[256];
};
struct HelixDynamicMailbox {
    u32 magic, version, state, sequence, selectedSlot, storageRevision;
    struct HqpProgram program;
};
extern volatile struct HelixDynamicMailbox gHelixDynamicMailbox;
extern struct HelixTrainerSnapshot gHelixTrainerSnapshot;
extern const u32 gHelixDynamicDescriptor[12];
void BeginHelixDynamic(void);
/* Explicit interaction only: may initialize validated legacy metadata in RAM. */
bool32 HelixDynamicEnsureStorage(void);
bool32 HelixDynamicTrainingAvailable(void);
void GetHelixDynamicActive(void);
void ShowHelixDynamicSlots(void);
void BufferHelixDynamicResume(void);
void ShowHelixDynamicStep(void);
void ResolveHelixDynamicChoice(void);
void AdvanceHelixDynamicStep(void);
void CancelHelixDynamic(void);
void HelixDynamicAfterLoad(void);
void HelixDynamicAfterSave(void);
void HelixDynamicPollHistory(void);
void BufferHelixDynamicUnavailable(void);
void RecordHelixDynamicCancel(void);
void HelixDynamicBeforeSave(u32 generation);
bool32 HelixDynamicRequiresFullSave(void);
bool32 HelixDynamicSavedStateIsCurrent(u32 generation);
bool32 HelixDynamicSectorValid(const u8 *extension, u32 generation);
#endif
