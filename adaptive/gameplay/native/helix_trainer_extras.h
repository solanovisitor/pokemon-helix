#ifndef GUARD_HELIX_TRAINER_EXTRAS_H
#define GUARD_HELIX_TRAINER_EXTRAS_H
#include "global.h"
#define HELIX_TRAINER_EXTRAS_MAGIC 0x31585448u
#define HELIX_TRAINER_EXTRAS_PC_SLOTS 50
struct HelixTrainerExtras {
    u32 publication,magic,version,bytes,snapshotSequence,trainerId,saveGeneration,frame;
    u32 soul,coins,pcCount,available;
    u8 storeId[16];
    struct ItemSlot pc[HELIX_TRAINER_EXTRAS_PC_SLOTS];
    u32 publicationEnd;
};
extern volatile struct HelixTrainerExtras gHelixTrainerExtras;
extern const u32 gHelixTrainerExtrasDescriptor[12];
void HelixTrainerExtrasCapture(u32 sequence,u32 trainerId,u32 generation,const u8 *storeId);
#endif
