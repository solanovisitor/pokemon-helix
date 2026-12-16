#ifndef GUARD_HELIX_EXPEDITION_H
#define GUARD_HELIX_EXPEDITION_H

#define HELIX_EXPEDITION_PLANNED 1
#define HELIX_EXPEDITION_WATER 2
#define HELIX_EXPEDITION_SIGNAL 4
#define HELIX_EXPEDITION_CONTROLLED 8
#define HELIX_EXPEDITION_INSTALLED 16
#define HELIX_EXPEDITION_FIELD_USED 32
#define HELIX_EXPEDITION_INCONCLUSIVE 64
#define HELIX_EXPEDITION_STATION_LOCATION 4

// SaveBlock3 append-only extension, 64 bytes. Zero means no expedition.
// Independent of old assay/interview and of projects/practice receipts.
struct HelixExpeditionSave {
    u16 magic;
    u8 version, flags;
    u8 recipe, condition;
    u16 revision;
    u32 personality;
    u8 profileHash[32];
    u8 cooldownPlace, lastHabit;
    u16 control, span;
    u8 sampleAvailable, singleReading;
    // v1: all zero. v2: cargo, source, collected LE16, processed LE16, zero[2].
    // The original prepared sample and controlled result never change meaning.
    u8 reserved[8];
    u32 crc;
};
struct HelixExpeditionView {
    u16 flags, condition, span, control, recipe, inspection, location;
    u16 prepared, action, phase, lastHabit, cooldownPlace, sampleAvailable, revision;
};
extern struct HelixExpeditionView gHelixExpeditionView;
extern const volatile u32 gHelixExpeditionSaveLayout[4];
bool32 HelixExpeditionRead(struct HelixExpeditionSave *record);
void GetHelixExpeditionState(void);
void ClearHelixExpeditionPreview(void);
void PrepareHelixExpeditionAction(void);
void CommitHelixExpeditionAction(void);
void ShowHelixExpeditionMenu(void);
void BufferHelixExpeditionText(void);

#define HELIX_FIELD_RESEARCH_MAGIC 0x31524648u
#define HELIX_FIELD_RESEARCH_COLLECT 11
#define HELIX_FIELD_RESEARCH_PROCESS 12
extern const u32 gHelixFieldResearchDescriptor[12];
void HelixFieldResearchCapture(u32 header[32]);
bool32 HelixFieldResearchAvailable(u16 capability, u16 argument);
bool32 HelixFieldResearchPrepare(u16 capability, u16 argument);
bool32 HelixFieldResearchCommit(u16 capability, u16 argument);
void HelixFieldResearchBuffer(u16 capability, u16 locale);
void HelixFieldResearchBufferUnavailable(u16 capability, u16 locale);
#endif
