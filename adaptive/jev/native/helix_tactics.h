#ifndef GUARD_HELIX_TACTICS_H
#define GUARD_HELIX_TACTICS_H
#include "helix_forecast.h"

#define HELIX_TACTICS_MAGIC 0x31544148
#define HELIX_TACTICS_VERSION 1
#define HELIX_TACTICS_SOURCE_LOCAL 1
#define HELIX_TACTICS_SOURCE_JEV 2
#define HELIX_TACTICS_SOURCE_FIXTURE 3
#define HELIX_TACTICS_SOURCE_PENDING 4
#define HELIX_TACTICS_EXIT_NONE 0
#define HELIX_TACTICS_EXIT_ACCEPT 1
#define HELIX_TACTICS_EXIT_DECLINE 2
#define HELIX_TACTICS_EXIT_STALE 3

// Ephemeral observation only. No mailbox status accepts host writes or actions.
struct HelixTacticsView
{
    u32 magic;
    u16 version, active, available, source;
    u16 selectedSlot, move, pp, power;
    u32 battleEpoch, revision, stateHash, shown;
    u16 language, lastExit;
};
extern volatile struct HelixTacticsView gHelixTacticsView;
// Ephemeral exact-engine sample display; it cannot submit a battle action.
struct HelixTacticsForecastView
{
    u16 active, status, page, opponentSlot;
    struct HelixForecastReply sample;
};
extern volatile struct HelixTacticsForecastView gHelixTacticsForecastView;

// Call at the beginning of HandleInputChooseMove, after HelixDecisionsPublish.
// TRUE consumes this input frame only. It never submits or selects a move.
bool32 HelixTacticsHandleInput(u32 battler);
// Reset on startup and battle teardown, while existing battle windows still exist.
void HelixTacticsReset(void);

#endif
