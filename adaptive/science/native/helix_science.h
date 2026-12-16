#ifndef GUARD_HELIX_SCIENCE_H
#define GUARD_HELIX_SCIENCE_H

struct HelixScienceView
{
    u16 state, stage, phase, menu, pending, hypothesis, conclusion, result;
    u16 caseIndex;
};
extern struct HelixScienceView gHelixScienceView;
u16 HelixScienceEdition(void);
const u8 *HelixScienceCaseTitle(u8 index, u8 pt);
u8 HelixScienceRead(struct HelixScienceProgress *out);
void SelectHelixScienceCase(void);
void GetHelixScienceState(void);
void BufferHelixScienceText(void);
void ShowHelixScienceMenu(void);
void BeginHelixScience(void);
void CommitHelixScienceChoice(void);
void ClearHelixSciencePreview(void);

#endif
