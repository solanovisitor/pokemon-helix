#ifndef GUARD_HELIX_TACTICAL_TRAINING_H
#define GUARD_HELIX_TACTICAL_TRAINING_H
// A separate optional practice. No flag, save record, item or owned individual.
#define HELIX_TRAINING_PROFILE 6
#define HELIX_TRAINING_STYLE_REQUEST 7
struct Pokemon;
struct BattlePokemon;
bool32 HelixTrainingIsActive(void);
u16 HelixTrainingOpponentIdentity(void);
u16 HelixTrainingProfile(const struct Pokemon *mon);
u8 HelixTrainingBaseStat(const struct Pokemon *mon, u32 stat, u8 fallback);
void HelixTrainingApplyTypes(const struct Pokemon *mon, struct BattlePokemon *battle);
bool32 HelixTrainingCreateOpponent(struct Pokemon *party);
bool32 HelixTrainingInstallKit(void);
void ShowHelixTrainingMenu(void);
void BufferHelixTrainingText(void);
extern const u32 gHelixTrainingDescriptor[8];
#endif
