#include "global.h"
#include "battle.h"
#include "battle_controllers.h"
#include "battle_message.h"
#include "battle_setup.h"
#include "helix_decisions.h"
#include "helix_field_decisions.h"
#include "helix_preferences.h"
#include "helix_practice.h"
#include "helix_tactics.h"
#include "helix_tactical_policy.h"
#include "main.h"
#include "move.h"
#include "menu.h"
#include "pokemon.h"
#include "string_util.h"
#include "text.h"
#include "window.h"
#include "constants/moves.h"
#include "constants/trainers.h"

STATIC_ASSERT(sizeof(struct HelixTacticsView) == 40, HelixTacticsViewSize);
STATIC_ASSERT(sizeof(struct HelixTacticsForecastView) == 104, HelixTacticsForecastViewSize);
EWRAM_DATA volatile struct HelixTacticsView gHelixTacticsView = {0};
EWRAM_DATA volatile struct HelixTacticsForecastView gHelixTacticsForecastView = {0};
static EWRAM_DATA u8 sTacticsText[160] = {0};
static EWRAM_DATA bool8 sTacticsPending = FALSE;
static EWRAM_DATA struct HelixFieldDecisionSnapshot sTacticsRequest = {0};

static const u8 sLocalEn[] = _("LOCAL: highest base power\n");
static const u8 sLocalPt[] = _("LOCAL: maior força base\n");
static const u8 sJevEn[] = _("JEV: suggested move\n");
static const u8 sJevPt[] = _("JEV: sugestão de golpe\n");
static const u8 sFixtureEn[] = _("FIXTURE: scripted choice\n");
static const u8 sFixturePt[] = _("FIXTURE: escolha de teste\n");
static const u8 sPendingEn[] = _("Waiting for optional tip\nLocal fallback in 0.5s\nB: return to moves");
static const u8 sPendingPt[] = _("Aguardando dica opcional\nDica local em 0,5s\nB: voltar aos golpes");
static const u8 sPp[] = _(" PP");
static const u8 sPowerEn[] = _(" PWR");
static const u8 sPowerPt[] = _(" FOR");
static const u8 sReturnEn[] = _("\nR: samples  A/B: return");
static const u8 sReturnPt[] = _("\nR: amostras  A/B: voltar");
static const u8 sUnavailableEn[] = _("LOCAL: unavailable\nTurn is not covered.\nA/B: return to moves");
static const u8 sUnavailablePt[] = _("LOCAL: sem conselho\nTurno não coberto.\nA/B: voltar aos golpes");
static const u8 sTacklePt[] = _("INVESTIDA");
static const u8 sWaterGunPt[] = _("JATO D'ÁGUA");
static const u8 sConfusionPt[] = _("CONFUSÃO");
static const u8 sGrowlPt[] = _("ROSNAR");
static const u8 sSwiftPt[] = _("ESTRELAS");
static const u8 sHardenPt[] = _("ENDURECER");
static const u8 sQuickAttackPt[] = _("ATAQUE RÁPIDO");
static const u8 sProtectPt[] = _("PROTEGER");
static const u8 sTrainingGuardEn[] = _("BRISA: Protect. Prepare?\n");
static const u8 sTrainingGuardPt[] = _("BRISA: Protect. Preparar?\n");
static const u8 sTrainingAttackEn[] = _("BRISA: attack. Guard or hit?\n");
static const u8 sTrainingAttackPt[] = _("BRISA: ataca. Cobrir ou agir?\n");
static const u8 sTrainingReturnEn[] = _("\nA/B: return to moves");
static const u8 sTrainingReturnPt[] = _("\nA/B: voltar aos golpes");
static const u8 sMudSlapPt[] = _("TAPA DE LAMA");

static bool32 CoveredMove(u16 move)
{
    return move == MOVE_TACKLE || move == MOVE_WATER_GUN || move == MOVE_CONFUSION
        || move == MOVE_GROWL || move == MOVE_SWIFT || move == MOVE_HARDEN
        || move == MOVE_QUICK_ATTACK || move == MOVE_MUD_SLAP || move == MOVE_PROTECT;
}

static const u8 *MoveName(u16 move, bool32 portuguese)
{
    if (!portuguese) return GetMoveName(move);
    switch (move)
    {
    case MOVE_TACKLE: return sTacklePt;
    case MOVE_WATER_GUN: return sWaterGunPt;
    case MOVE_CONFUSION: return sConfusionPt;
    case MOVE_GROWL: return sGrowlPt;
    case MOVE_SWIFT: return sSwiftPt;
    case MOVE_HARDEN: return sHardenPt;
    case MOVE_QUICK_ATTACK: return sQuickAttackPt;
    case MOVE_MUD_SLAP: return sMudSlapPt;
    case MOVE_PROTECT: return sProtectPt;
    default: return sUnavailablePt; // Not reachable after validated coverage.
    }
}

static bool32 AtNoaMoveMenu(u32 battler)
{
    return battler == 0 && gMain.inBattle && gBattleStruct != NULL && !gBattleOutcome
        && (TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_NOA
            || (TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_PRACTICE && HelixPractice_IsActive()))
        && gBattlerControllerFuncs[0] == HandleInputChooseMove
        && (gBattleControllerExecFlags & 1u);
}

static bool32 Snapshot(struct HelixDecisionSnapshot *out)
{
    u32 seq = gHelixDecisionSnapshot.sequence;
    u32 hash = 2166136261u, i;
    const u8 *bytes = (const u8 *)out;
    if (!seq || (seq & 1u)) return FALSE;
    *out = gHelixDecisionSnapshot;
    if (seq != gHelixDecisionSnapshot.sequence || seq != out->sequenceEnd
        || out->magic != HELIX_DECISION_MAGIC || out->version != HELIX_DECISION_VERSION
        || out->size != sizeof(*out) || out->frame != gMain.vblankCounter1
        || out->status != HELIX_DECISION_READY || out->unsupported || out->menu != 2
        || !out->battleEpoch || !out->revision
        || !HELIX_DECISION_PUBLIC_IDENTITY(out->knowledgePolicy, out->battlers[1].resolved)
        || out->battlerCount != 2 || (out->founder != 1 && out->founder != 2)
        || out->battlers[0].resolved != out->founder
        || !out->legalMask || (out->legalMask & ~15u) || !out->opponentLegalMask
        || (out->opponentLegalMask & ~15u)) return FALSE;
    for (i = 28; i < 192; i++) hash = (hash ^ bytes[i]) * 16777619u;
    if (out->stateHash != hash) return FALSE;
    for (i = 0; i < 2; i++)
    {
        u32 mask = 0, slot;
        const struct HelixDecisionBattler *mon = &out->battlers[i];
        if (!mon->hp || mon->hp != gBattleMons[i].hp || mon->status != gBattleMons[i].status1)
            return FALSE;
        for (slot = 0; slot < 4; slot++)
        {
            if (mon->moves[slot] != gBattleMons[i].moves[slot] || mon->pp[slot] != gBattleMons[i].pp[slot])
                return FALSE;
            if (mon->moves[slot] && mon->pp[slot])
            {
                if (!CoveredMove(mon->moves[slot])) return FALSE;
                mask |= 1u << slot;
            }
        }
        if (mask != mon->legalMask || mask != (i ? out->opponentLegalMask : out->legalMask)) return FALSE;
    }
    return TRUE;
}

static void Hide(u16 exit)
{
    HelixForecastCancel();
    memset((void *)&gHelixTacticsForecastView, 0, sizeof(gHelixTacticsForecastView));
    if (sTacticsPending) HelixFieldCancelExternal(&sTacticsRequest);
    sTacticsPending = FALSE;
    if (gHelixTacticsView.active)
    {
        FillWindowPixelBuffer(B_WIN_MOVE_DESCRIPTION, PIXEL_FILL(0));
        ClearStdWindowAndFrame(B_WIN_MOVE_DESCRIPTION, FALSE);
        CopyWindowToVram(B_WIN_MOVE_DESCRIPTION, COPYWIN_FULL);
    }
    gHelixTacticsView.active = FALSE;
    gHelixTacticsView.available = FALSE;
    gHelixTacticsView.lastExit = exit;
}

void HelixTacticsReset(void)
{
    Hide(HELIX_TACTICS_EXIT_STALE);
    memset((void *)&gHelixTacticsView, 0, sizeof(gHelixTacticsView));
    memset(sTacticsText, 0, sizeof(sTacticsText));
    memset(&sTacticsRequest, 0, sizeof(sTacticsRequest));
}

static u16 LocalSlot(const struct HelixDecisionSnapshot *snapshot)
{
    u32 slot, power = 0;
    u16 best = 65535;
    if (snapshot->knowledgePolicy == HELIX_DECISION_TRAINING_POLICY)
    {
        const struct HelixDecisionBattler *self = &snapshot->battlers[0];
        bool32 guard = HelixTacticalGuardTurn(snapshot->turn, &snapshot->battlers[1], snapshot->opponentLegalMask);
        u16 wanted = guard && self->stages[2] < 12 ? MOVE_HARDEN
            : !guard && !self->lastResultingWasProtect ? MOVE_PROTECT : MOVE_NONE;
        for (slot = 0; slot < 4; slot++)
            if ((snapshot->legalMask & (1u << slot)) && self->moves[slot] == wanted) return slot;
        return HelixTacticalPressureSlot(self, &snapshot->battlers[1], snapshot->legalMask);
    }
    for (slot = 0; slot < 4; slot++)
        if (snapshot->legalMask & (1u << slot))
        {
            u32 candidatePower = GetMovePower(snapshot->battlers[0].moves[slot]);
            if (candidatePower > 999) return 65535;
            if (best == 65535 || candidatePower > power) { best = slot; power = candidatePower; }
        }
    return best;
}

static void Show(const struct HelixDecisionSnapshot *snapshot, bool32 available, u16 best, u16 source)
{
    u32 power = 0;
    bool32 portuguese = gSaveBlock3Ptr != NULL && HelixPreferences_LoadLanguage() == 1;
    u32 shown = gHelixTacticsView.shown;
    memset((void *)&gHelixTacticsView, 0, sizeof(gHelixTacticsView));
    gHelixTacticsView.magic = HELIX_TACTICS_MAGIC;
    gHelixTacticsView.version = HELIX_TACTICS_VERSION;
    gHelixTacticsView.active = TRUE;
    gHelixTacticsView.source = source;
    gHelixTacticsView.language = portuguese;
    gHelixTacticsView.shown = shown + 1;
    if (available)
    {
        available = best < 4 && (snapshot->legalMask & (1u << best));
        if (available) { power = GetMovePower(snapshot->battlers[0].moves[best]); available = power <= 999; }
    }
    gHelixTacticsView.available = available;
    if (available)
    {
        u8 number[4];
        u16 move = snapshot->battlers[0].moves[best];
        u16 pp = snapshot->battlers[0].pp[best];
        gHelixTacticsView.selectedSlot = best;
        gHelixTacticsView.move = move;
        gHelixTacticsView.pp = pp;
        gHelixTacticsView.power = power;
        gHelixTacticsView.battleEpoch = snapshot->battleEpoch;
        gHelixTacticsView.revision = snapshot->revision;
        gHelixTacticsView.stateHash = snapshot->stateHash;
        StringCopy(sTacticsText, source == HELIX_TACTICS_SOURCE_JEV ? (portuguese ? sJevPt : sJevEn)
            : source == HELIX_TACTICS_SOURCE_FIXTURE ? (portuguese ? sFixturePt : sFixtureEn)
            : (portuguese ? sLocalPt : sLocalEn));
        if (snapshot->knowledgePolicy == HELIX_DECISION_TRAINING_POLICY)
        {
            bool32 guard = HelixTacticalGuardTurn(snapshot->turn, &snapshot->battlers[1], snapshot->opponentLegalMask);
            StringCopy(sTacticsText, guard ? (portuguese ? sTrainingGuardPt : sTrainingGuardEn)
                : (portuguese ? sTrainingAttackPt : sTrainingAttackEn));
        }
        StringAppend(sTacticsText, snapshot->knowledgePolicy == HELIX_DECISION_TRAINING_POLICY ? GetMoveName(move) : MoveName(move, portuguese));
        StringAppend(sTacticsText, sPp);
        ConvertIntToDecimalStringN(number, pp, STR_CONV_MODE_LEFT_ALIGN, 3);
        StringAppend(sTacticsText, number);
        StringAppend(sTacticsText, portuguese ? sPowerPt : sPowerEn);
        ConvertIntToDecimalStringN(number, power, STR_CONV_MODE_LEFT_ALIGN, 3);
        StringAppend(sTacticsText, number);
        StringAppend(sTacticsText, snapshot->knowledgePolicy == HELIX_DECISION_TRAINING_POLICY
            ? (portuguese ? sTrainingReturnPt : sTrainingReturnEn) : (portuguese ? sReturnPt : sReturnEn));
    }
    else StringCopy(sTacticsText, portuguese ? sUnavailablePt : sUnavailableEn);
    if (source == HELIX_TACTICS_SOURCE_PENDING)
    {
        gHelixTacticsView.available = FALSE;
        StringCopy(sTacticsText, portuguese ? sPendingPt : sPendingEn);
    }
    LoadMessageBoxAndBorderGfx();
    DrawStdWindowFrame(B_WIN_MOVE_DESCRIPTION, FALSE);
    BattlePutTextOnWindow(sTacticsText, B_WIN_MOVE_DESCRIPTION);
    CopyWindowToVram(B_WIN_MOVE_DESCRIPTION, COPYWIN_FULL);
}

static bool32 Request(const struct HelixDecisionSnapshot *snapshot, u16 fallback)
{
    struct HelixFieldBattleTail tail = {0};
    struct HelixFieldDecisionSnapshot request = {0};
    u32 who;
    // Public field tail lacks the v3 type/ability/Protect facts. Keep it closed.
    if (snapshot->knowledgePolicy == HELIX_DECISION_TRAINING_POLICY) return FALSE;
    tail.battler = 0; tail.style = 0; tail.turn = snapshot->turn;
    tail.playerLegalMask = snapshot->legalMask; tail.opponentLegalMask = snapshot->opponentLegalMask;
    for (who = 0; who < 2; who++)
    {
        const struct HelixDecisionBattler *mon = &snapshot->battlers[who];
        struct HelixFieldBattleMon *public = &tail.battlers[who];
        public->hp = mon->hp; public->maxHp = mon->maxHp; public->lastMove = mon->lastMove;
        memcpy(public->moves, mon->moves, sizeof(public->moves));
        memcpy(public->pp, mon->pp, sizeof(public->pp));
        memcpy(public->stages, mon->stages, sizeof(public->stages));
    }
    request.kind = 7; request.policyVersion = snapshot->knowledgePolicy;
    tail.reserved = snapshot->knowledgePolicy == HELIX_DECISION_CATALOG_POLICY ? snapshot->battlers[1].resolved : 0;
    request.legalMask = snapshot->legalMask << 11; request.fallbackId = fallback + 11;
    request.recipe = snapshot->founder; request.stateHash = snapshot->stateHash;
    if (!HelixFieldPublishExternal(&request, &tail, 30)) return FALSE;
    sTacticsRequest = request; sTacticsPending = TRUE;
    return TRUE;
}

static const u8 sEngineEn[] = _("ENGINE samples n=");
static const u8 sEnginePt[] = _("MOTOR amostras n=");
static const u8 sSampleNextEn[] = _(" R:page");
static const u8 sSampleNextPt[] = _(" R:pag");
static const u8 sSelfEn[] = _("\nYou: ");
static const u8 sSelfPt[] = _("\nVocê: ");
static const u8 sAssumeEn[] = _("\nIf foe: ");
static const u8 sAssumePt[] = _("\nSe oponente: ");
static const u8 sLossEn[] = _("HP loss / n=");
static const u8 sLossPt[] = _("Perda de HP / n=");
static const u8 sPlayerEn[] = _("\nPlayer: ");
static const u8 sPlayerPt[] = _("\nVocê: ");
static const u8 sOpponentEn[] = _("\nOpponent: ");
static const u8 sOpponentPt[] = _("\nOponente: ");
static const u8 sCountsEn[] = _("KO counts / n=");
static const u8 sCountsPt[] = _("Contagens KO / n=");
static const u8 sNeitherEn[] = _("\nNeither: ");
static const u8 sNeitherPt[] = _("\nNinguém: ");
static const u8 sSelfOnlyEn[] = _("\nPlayer only: ");
static const u8 sSelfOnlyPt[] = _("\nSó você: ");
static const u8 sOpponentOnlyEn[] = _("\nOpponent only: ");
static const u8 sOpponentOnlyPt[] = _("\nSó oponente: ");
static const u8 sBothEn[] = _("\nBoth: ");
static const u8 sBothPt[] = _("\nAmbos: ");
static const u8 sRange[] = _("-");
static const u8 sSampleControlsEn[] = _("Assumed foe move only\nR: page  Left/right: foe\nA/B: return to tip");
static const u8 sSampleControlsPt[] = _("Golpe oponente suposto\nR: página  Esq/dir: rival\nA/B: voltar à dica");
static const u8 sSamplePendingEn[] = _("ENGINE samples\nWaiting for exact state\nA/B: return to tip");
static const u8 sSamplePendingPt[] = _("Amostras do MOTOR\nAguardando estado exato\nA/B: voltar à dica");
static const u8 sSampleMissingEn[] = _("ENGINE: no exact sample");
static const u8 sSampleMissingPt[] = _("MOTOR: sem amostra exata");
static const u8 sSampleBackEn[] = _("\nA/B: tip  Left/right: foe");
static const u8 sSampleBackPt[] = _("\nA/B: dica  Esq/dir: rival");

static void SampleNumber(u16 value)
{
    u8 number[4];
    ConvertIntToDecimalStringN(number, value, STR_CONV_MODE_LEFT_ALIGN, 3);
    StringAppend(sTacticsText, number);
}
static void SampleRange(u16 min, u16 max)
{
    SampleNumber(min); StringAppend(sTacticsText, sRange); SampleNumber(max);
}
static void DrawForecast(const struct HelixDecisionSnapshot *snapshot)
{
    bool32 pt = gHelixTacticsView.language;
    struct HelixForecastReply sample = gHelixTacticsForecastView.sample;
    u16 page = gHelixTacticsForecastView.page;
    if (gHelixTacticsForecastView.status == HELIX_FORECAST_PENDING)
        StringCopy(sTacticsText, pt ? sSamplePendingPt : sSamplePendingEn);
    else if (gHelixTacticsForecastView.status != HELIX_FORECAST_READY)
    {
        StringCopy(sTacticsText, pt ? sSampleMissingPt : sSampleMissingEn);
        StringAppend(sTacticsText, pt ? sAssumePt : sAssumeEn);
        StringAppend(sTacticsText, MoveName(snapshot->battlers[1].moves[gHelixTacticsForecastView.opponentSlot], pt));
        StringAppend(sTacticsText, pt ? sSampleBackPt : sSampleBackEn);
    }
    else if (page == 0)
    {
        StringCopy(sTacticsText, pt ? sEnginePt : sEngineEn); SampleNumber(sample.n);
        StringAppend(sTacticsText, pt ? sSampleNextPt : sSampleNextEn);
        StringAppend(sTacticsText, pt ? sSelfPt : sSelfEn);
        StringAppend(sTacticsText, MoveName(snapshot->battlers[0].moves[sample.selfSlot], pt));
        StringAppend(sTacticsText, pt ? sAssumePt : sAssumeEn);
        StringAppend(sTacticsText, MoveName(snapshot->battlers[1].moves[sample.opponentSlot], pt));
    }
    else if (page == 1)
    {
        StringCopy(sTacticsText, pt ? sLossPt : sLossEn); SampleNumber(sample.n);
        StringAppend(sTacticsText, pt ? sSampleNextPt : sSampleNextEn);
        StringAppend(sTacticsText, pt ? sPlayerPt : sPlayerEn); SampleRange(sample.selfLossMin, sample.selfLossMax);
        StringAppend(sTacticsText, pt ? sOpponentPt : sOpponentEn); SampleRange(sample.opponentLossMin, sample.opponentLossMax);
    }
    else if (page == 2 || page == 3)
    {
        StringCopy(sTacticsText, pt ? sCountsPt : sCountsEn); SampleNumber(sample.n);
        StringAppend(sTacticsText, pt ? sSampleNextPt : sSampleNextEn);
        StringAppend(sTacticsText, page == 2 ? (pt ? sNeitherPt : sNeitherEn) : (pt ? sOpponentOnlyPt : sOpponentOnlyEn));
        SampleNumber(sample.counts[page == 2 ? 0 : 2]);
        StringAppend(sTacticsText, page == 2 ? (pt ? sSelfOnlyPt : sSelfOnlyEn) : (pt ? sBothPt : sBothEn));
        SampleNumber(sample.counts[page == 2 ? 1 : 3]);
    }
    else StringCopy(sTacticsText, pt ? sSampleControlsPt : sSampleControlsEn);
    FillWindowPixelBuffer(B_WIN_MOVE_DESCRIPTION, PIXEL_FILL(0));
    BattlePutTextOnWindow(sTacticsText, B_WIN_MOVE_DESCRIPTION);
    CopyWindowToVram(B_WIN_MOVE_DESCRIPTION, COPYWIN_FULL);
}
static void BeginForecast(const struct HelixDecisionSnapshot *snapshot, u16 opponent)
{
    memset((void *)&gHelixTacticsForecastView, 0, sizeof(gHelixTacticsForecastView));
    gHelixTacticsForecastView.active = TRUE;
    gHelixTacticsForecastView.opponentSlot = opponent;
    gHelixTacticsForecastView.status = HelixForecastBegin(snapshot, gHelixTacticsView.selectedSlot, opponent)
        ? HELIX_FORECAST_PENDING : HELIX_FORECAST_UNAVAILABLE;
    DrawForecast(snapshot);
}
static void ForecastInput(const struct HelixDecisionSnapshot *snapshot)
{
    if (JOY_NEW(A_BUTTON) || JOY_NEW(B_BUTTON))
    {
        u16 slot = gHelixTacticsView.selectedSlot, source = gHelixTacticsView.source;
        HelixForecastCancel();
        memset((void *)&gHelixTacticsForecastView, 0, sizeof(gHelixTacticsForecastView));
        Show(snapshot, TRUE, slot, source);
    }
    else if (JOY_NEW(DPAD_LEFT) || JOY_NEW(DPAD_RIGHT))
    {
        u16 i, slot = gHelixTacticsForecastView.opponentSlot;
        for (i = 0; i < 4; i++)
        {
            slot = (slot + (JOY_NEW(DPAD_LEFT) ? 3 : 1)) % 4;
            if (snapshot->opponentLegalMask & (1u << slot)) break;
        }
        BeginForecast(snapshot, slot);
    }
    else if (gHelixTacticsForecastView.status == HELIX_FORECAST_PENDING)
    {
        struct HelixForecastReply sample;
        u16 status = HelixForecastPoll(snapshot, &sample);
        if (status != HELIX_FORECAST_PENDING)
        {
            gHelixTacticsForecastView.status = status;
            if (status == HELIX_FORECAST_READY) gHelixTacticsForecastView.sample = sample;
            DrawForecast(snapshot);
        }
    }
    else if (JOY_NEW(R_BUTTON) && gHelixTacticsForecastView.status == HELIX_FORECAST_READY)
    {
        gHelixTacticsForecastView.page = (gHelixTacticsForecastView.page + 1) % 5;
        DrawForecast(snapshot);
    }
}

bool32 HelixTacticsHandleInput(u32 battler)
{
    struct HelixDecisionSnapshot snapshot;
    if (!AtNoaMoveMenu(battler))
    {
        Hide(HELIX_TACTICS_EXIT_STALE);
        return FALSE;
    }
    if (gHelixTacticsView.active)
    {
        if ((gHelixTacticsView.available || sTacticsPending) && (!Snapshot(&snapshot)
            || snapshot.battleEpoch != gHelixTacticsView.battleEpoch
            || snapshot.revision != gHelixTacticsView.revision
            || snapshot.stateHash != gHelixTacticsView.stateHash))
            Hide(HELIX_TACTICS_EXIT_STALE);
        else if (JOY_NEW(SELECT_BUTTON)) Hide(HELIX_TACTICS_EXIT_DECLINE);
        else if (gHelixTacticsForecastView.active) ForecastInput(&snapshot);
        else if (JOY_NEW(B_BUTTON)) Hide(HELIX_TACTICS_EXIT_DECLINE);
        else if (sTacticsPending)
        {
            u16 wireSource = 0, decision = HelixFieldPollExternal(&sTacticsRequest, &wireSource);
            if (decision)
            {
                u16 slot = LocalSlot(&snapshot), source = HELIX_TACTICS_SOURCE_LOCAL;
                HelixFieldCancelExternal(&sTacticsRequest); sTacticsPending = FALSE;
                if (decision >= 11 && decision <= 14 && wireSource <= 2
                    && (wireSource != 0 || decision == slot + 11)
                    && (snapshot.legalMask & (1u << (decision - 11))))
                {
                    slot = decision - 11;
                    source = wireSource == 2 ? HELIX_TACTICS_SOURCE_JEV
                        : wireSource == 1 ? HELIX_TACTICS_SOURCE_FIXTURE : HELIX_TACTICS_SOURCE_LOCAL;
                }
                Show(&snapshot, slot < 4, slot, source);
            }
        }
        else if (JOY_NEW(A_BUTTON)) Hide(HELIX_TACTICS_EXIT_ACCEPT);
        else if (JOY_NEW(R_BUTTON) && gHelixTacticsView.available)
        {
            u16 opponent;
            for (opponent = 0; opponent < 4; opponent++)
                if (snapshot.opponentLegalMask & (1u << opponent)) break;
            BeginForecast(&snapshot, opponent);
        }
        return TRUE; // Closing never falls through to move execution.
    }
    if (!JOY_NEW(SELECT_BUTTON) || gBattleStruct->descriptionSubmenu || gBattleStruct->zmove.viewing)
        return FALSE;
    {
        bool32 available = Snapshot(&snapshot);
        u16 slot = available ? LocalSlot(&snapshot) : 65535;
        u16 source = HELIX_TACTICS_SOURCE_LOCAL;
        available = available && slot < 4;
        if (available && Request(&snapshot, slot)) source = HELIX_TACTICS_SOURCE_PENDING;
        Show(&snapshot, available, slot, source);
    }
    return TRUE;
}
