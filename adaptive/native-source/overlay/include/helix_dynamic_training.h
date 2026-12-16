#ifndef GUARD_HELIX_DYNAMIC_TRAINING_H
#define GUARD_HELIX_DYNAMIC_TRAINING_H
#include "global.h"
bool32 HelixDynamicTrainingAvailable(void);
void BeginHelixDynamicTraining(void);
void FinishHelixDynamicTraining(void);
void HelixDynamicTrainingReset(void);
u32 HelixDynamicTrainingCommit(void);
void GetHelixDynamicActionCapability(void);
u32 HelixDynamicResidentNode(void);
bool32 HelixDynamicProgramBound(void);
#endif
