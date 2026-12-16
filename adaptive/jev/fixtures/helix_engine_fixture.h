#ifndef GUARD_HELIX_ENGINE_FIXTURE_H
#define GUARD_HELIX_ENGINE_FIXTURE_H
#include "constants/helix_engine_fixture_config.h"
#if HELIX_ENGINE_FIXTURE_BUILD != 1
#error "Synthetic engine fixtures require an explicit separate proof build"
#endif
#define HELIX_ENGINE_FIXTURE_MAGIC 0x3154464A
#define HELIX_ENGINE_FIXTURE_VERSION 1
#ifndef HELIX_CATALOG_FIXTURE_BUILD
#define HELIX_CATALOG_FIXTURE_BUILD 0
#endif
#define HELIX_ENGINE_FIXTURE_CASE_COUNT (HELIX_CATALOG_FIXTURE_BUILD ? 12 : 4)
// Bit 0 player fainted; bit 1 opponent fainted. These are observations, not predictions.
struct HelixEngineFixtureView {
    u32 sequence, magic;
    u16 version, size, scenario, phase;
    u32 epoch;
    u16 turnBefore, turnAfter;
    u16 beforeHp[2], afterHp[2], maxHp[2], moves[2];
    u16 completed, faintClass, outcome, reserved;
    u32 sequenceEnd;
};
struct Pokemon;
extern volatile struct HelixEngineFixtureView gHelixEngineFixtureView;
extern const u32 gHelixEngineFixtureDescriptor[8];
void HelixEngineFixtureReset(void);
bool32 HelixEngineFixtureActive(void);
bool32 HelixEngineFixtureCreateParty(struct Pokemon *party, u16 trainer);
void HelixEngineFixtureObserve(u32 battler);
void HelixEngineFixtureFinishTurn(void);
void HelixEngineFixtureCaptureOutcome(void);
void ShowHelixEngineFixtureMenu(void);
void PrepareHelixEngineFixture(void);
void FinishHelixEngineFixture(void);
#endif
