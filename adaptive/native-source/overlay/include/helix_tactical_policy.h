#ifndef GUARD_HELIX_TACTICAL_POLICY_H
#define GUARD_HELIX_TACTICAL_POLICY_H
#include "helix_decisions.h"
// Authored public-fact preference, never a damage/KO forecast.
u16 HelixTacticalPressureSlot(const struct HelixDecisionBattler *self,
    const struct HelixDecisionBattler *opponent, u16 mask);
bool32 HelixTacticalAccuracySetupUseful(const struct HelixDecisionBattler *opponent);
bool32 HelixTacticalGuardTurn(u16 turn, const struct HelixDecisionBattler *opponent, u16 mask);
#endif
