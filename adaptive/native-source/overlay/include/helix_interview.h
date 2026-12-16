#ifndef GUARD_HELIX_INTERVIEW_H
#define GUARD_HELIX_INTERVIEW_H
#define HELIX_INTERVIEW_SIGNATURE 0x5101
struct HelixInterviewView
{
    u16 choice, phase, menu, pending, result;
};
extern struct HelixInterviewView gHelixInterviewView;
extern const volatile u16 gHelixInterviewSaveLayout[4];
void GetHelixInterviewState(void);
void BufferHelixInterviewText(void);
void AskHelixInterviewQuestion(void);
void CommitHelixInterviewChoice(void);
void ClearHelixInterviewQuestion(void);
#endif
