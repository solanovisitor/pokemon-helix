#ifndef GUARD_HELIX_QUEST_SUCCESSOR_H
#define GUARD_HELIX_QUEST_SUCCESSOR_H
#include "helix_content_storage.h"
#include "helix_quest_program.h"
#define HQS_CAPABILITIES 0x1bfeu
#define HQS_MAGIC 0x31534e48u
enum HqsResult { HQS_OK=0,HQS_ALREADY,HQS_INVALID,HQS_STALE,HQS_UNSAFE,HQS_NO_CONSENT,HQS_EXHAUSTED,HQS_PREFIX_CHANGED };
struct HqsBinding {
    u32 slot,mutation,receipt,generation,revision,checkpoint;
    u32 segment,archiveCount,epoch;
    u8 archiveHead[16];
    u8 storeId[16],oldPackage[32],instance[16];
};
/* The host writes proposals only. Actual consent is supplied by the event caller. */
u32 HqsBind(const struct HelixContentStorage *,u32 slot,const struct HqpProgram *,struct HqsBinding *);
u32 HqsCheck(const struct HelixContentStorage *,const struct HqpProgram *,const struct HqpProgram *,const struct HqsBinding *);
u32 HqsApply(struct HelixContentStorage *,struct HqpProgram *,const struct HqpProgram *,const struct HqsBinding *,u32 consent);
u32 HqsCheckGoal(const struct HqpProgram *,const struct HqpProgram *,u32 checkpoint,u32 goal);
u32 HqsFutureInfo(const struct HqpProgram *,u32 checkpoint,u32 *capabilities,u32 *sampleCost);
/* A QPG2 nonfinal preparation present on every remaining path, or zero. */
u32 HqsPreparationMethod(const struct HqpProgram *,u32 checkpoint);
/* NEXT_SEGMENT only: an ordinary successful save is required, and the accepted
 * prefix becomes a raw HCO5 SEGMENT record before replacing the current mask. */
u32 HqtBind(const struct HelixContentStorage *,u32 slot,const struct HqpProgram *,struct HqsBinding *);
u32 HqtCheck(const struct HelixContentStorage *,const struct HqpProgram *,const struct HqpProgram *,const struct HqsBinding *);
u32 HqtApply(struct HelixContentStorage *,struct HqpProgram *,const struct HqpProgram *,const struct HqsBinding *,u32 archiveAck,u32 consent);
#endif
