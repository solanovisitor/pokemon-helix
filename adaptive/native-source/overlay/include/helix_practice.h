#ifndef GUARD_HELIX_PRACTICE_H
#define GUARD_HELIX_PRACTICE_H

// Activation belongs to the separately verified candidate build.
#ifndef HELIX_PRACTICE_STYLES_ENABLED
#define HELIX_PRACTICE_STYLES_ENABLED 1
#endif
#define HELIX_PRACTICE_VERSION 1
#define HELIX_PRACTICE_MAGIC 0x4850
#define HELIX_PRACTICE_TUTOR 0
#define HELIX_PRACTICE_CAUTIOUS 1
#define HELIX_PRACTICE_AGGRESSIVE 2
#define HELIX_PRACTICE_TACTICAL 3

// Append only after the projects record. All zero means no completed practice.
struct HelixPracticeSave
{
    u16 magic;
    u8 version, style;
    u16 completed, wins, losses, draws;
    u8 outcome, reserved[3];
    u8 packagePin[12];
    u32 ownerTag[2];
    u32 crc;
};
struct HelixPracticeView
{
    u16 version, phase, style, outcome;
    u16 valid, eligible, completed, wins, losses, draws;
};
struct Pokemon;
extern const volatile u32 gHelixPracticeSaveLayout[4];
extern volatile struct HelixPracticeView gHelixPracticeView;
bool32 HelixPractice_IsActive(void);
u16 HelixPractice_Style(void);
bool32 HelixPractice_CreateTrainerParty(struct Pokemon *party, u16 trainer);
void HelixPractice_CaptureOutcome(void);
void HelixPracticeBeforeChoice(u32 battler, u32 slot);
// Startup only: battle teardown must leave the backup alive for Finish.
void HelixPractice_Reset(void);
void GetHelixPracticeState(void);
void PrepareHelixPractice(void);
void FinishHelixPractice(void);
void ShowHelixPracticeMenu(void);
void BufferHelixPracticeText(void);

#endif
