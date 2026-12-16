#ifndef GUARD_HELIX_CONTENT_EXPANSION_H
#define GUARD_HELIX_CONTENT_EXPANSION_H
// Reserved permanent flags 0x8F0..0x8FF, audited before allocation. No SB3 growth.
#define HELIX_CONTENT_EXPANSION_FIRST_FLAG 0x8F0
struct Pokemon;
struct BattlePokemon;
bool32 HelixExpansionBattleIsActive(void);
u16 HelixExpansionOpponentIdentity(void);
u16 HelixExpansionOpponentStyle(void);
u8 HelixExpansionBaseStat(const struct Pokemon *, u32, u8);
void HelixExpansionApplyTypes(const struct Pokemon *, struct BattlePokemon *);
bool32 HelixExpansionCreateOpponent(struct Pokemon *, u16);
u16 HelixExpansionProfile(const struct Pokemon *);
void HelixExpansionRecordWin(u16);
u16 HelixPractice_ExpansionKit(void);
void GetHelixContentExpansionState(void);
void ShowHelixContentExpansionMenu(void);
void BufferHelixContentExpansionText(void);
void AcceptHelixExpansionTrial(void);
void PrepareHelixExpansionField(void);
void CommitHelixExpansionField(void);
void ClearHelixContentExpansionPreview(void);
#endif
