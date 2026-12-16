#ifndef GUARD_HELIX_EXHIBITION_H
#define GUARD_HELIX_EXHIBITION_H
struct HelixExhibitionView
{
    u16 state, phase, menu, pending, location, card, result, companion;
};
extern struct HelixExhibitionView gHelixExhibitionView;
u8 HelixExhibitionGraphicsIndex(void);
void GetHelixExhibitionState(void);
void ShowHelixExhibitionMenu(void);
void BufferHelixExhibitionText(void);
void BeginHelixExhibition(void);
void ChooseHelixExhibition(void);
void CommitHelixExhibition(void);
void ClearHelixExhibition(void);
void ProjectHelixExhibition(void);
void ReadHelixExhibition(void);
#endif
