#ifndef GUARD_HELIX_JEV_PROJECTS_H
#define GUARD_HELIX_JEV_PROJECTS_H
struct HelixJevProjectsSave {
    u16 magic;
    u8 version, flags;
    u8 scoutPair, scoutGoal, offer, definitionVersion;
    u16 revision, offerGardenRaw, offerExpeditionRevision, reserved;
    u8 packagePin[12];
    u32 crc;
};
struct HelixJevProjectsView {
    u16 valid, scoutPair, scoutGoal, eligiblePairs, gardenEligible, expeditionEligible;
    u16 recommended, cooldown, prepared, action, phase, revision;
};
extern struct HelixJevProjectsView gHelixJevProjectsView;
extern const volatile u32 gHelixJevProjectsSaveLayout[4];
void GetHelixJevProjectsState(void);
void ClearHelixJevProjectsPreview(void);
void PrepareHelixJevProjectsAction(void);
void CommitHelixJevProjectsAction(void);
void ShowHelixJevProjectsMenu(void);
void BufferHelixJevProjectsText(void);
#endif
