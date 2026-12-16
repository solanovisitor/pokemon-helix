#ifndef GUARD_HELIX_DYNAMIC_HISTORY_H
#define GUARD_HELIX_DYNAMIC_HISTORY_H
#include "helix_content_storage.h"

#define HELIX_HISTORY_MAILBOX_MAGIC 0x31524848u
#define HELIX_HISTORY_RING_MAGIC 0x31524548u
#define HELIX_HISTORY_NONE 0xffffffffu
#define HELIX_HISTORY_EVENTS 16
enum HelixHistoryKind {
    HELIX_HISTORY_CHOICE=1, HELIX_HISTORY_ATTEMPT, HELIX_HISTORY_COMMITTED,
    HELIX_HISTORY_CANCEL, HELIX_HISTORY_SAVED, HELIX_HISTORY_LOADED,
    HELIX_HISTORY_ACCEPTED, HELIX_HISTORY_RETIRED, HELIX_HISTORY_PRESENTED,
    HELIX_HISTORY_SUSPENDED, HELIX_HISTORY_RESTORED, HELIX_HISTORY_SEGMENT_SEALED, HELIX_HISTORY_SEGMENT_ACCEPTED
};
enum HelixHistoryResult {
    HELIX_HISTORY_OK=0, HELIX_HISTORY_ALREADY, HELIX_HISTORY_INVALID,
    HELIX_HISTORY_STALE, HELIX_HISTORY_UNSAVED, HELIX_HISTORY_UNAVAILABLE,
    HELIX_HISTORY_EXHAUSTED, HELIX_HISTORY_MISSING, HELIX_HISTORY_MORE, HELIX_HISTORY_CANCELLED
};
struct HelixHistoryMailbox {
    u32 magic,version,bytes,state,sequence,command,expectedMutation,savedGeneration;
    u32 slot,serial,receiptRevision,archiveAck;
    u8 storeId[16],instanceId[16],contentHash[32];
    u32 requestCrc,result,resultMutation,resultGeneration;
    u8 reserved[128];
};
struct HelixHistoryLink {
    u8 parent[16];
    struct HelixContentCheckpoint checkpoint;
    u32 operation,ordinal;
    u8 reserved[8];
};
struct HelixHistoryEvent {
    u32 sequence,frame,mutationRevision,saveGeneration,serial,node,kind,result,choice;
    u8 instanceId[16];
    u32 source,effectIndex,segmentOrdinal;
};
struct HelixHistoryRing {
    u32 magic,version,bytes,publishBegin,count,lastSequence,epoch,dropped,savedGeneration;
    u8 storeId[16];
    u32 publishEnd;
    u8 reserved[8];
    struct HelixHistoryEvent events[HELIX_HISTORY_EVENTS];
};
extern volatile struct HelixHistoryMailbox gHelixDynamicHistoryMailbox;
extern volatile struct HelixHistoryRing gHelixDynamicEventRing;
extern const u32 gHelixDynamicHistoryDescriptor[16];
u32 HelixHistoryFullySaved(const struct HelixContentStorage *,u32 generation);
u32 HelixHistoryRequestCrc(const struct HelixHistoryMailbox *request);
u32 HelixHistoryBindStorage(const struct HelixContentStorage *store,u32 generation);
u32 HelixHistoryBindUpgrade(const struct HelixContentStorage *store,u32 generation);
void HelixHistoryAfterLoad(const struct HelixContentStorage *store,u32 generation,u32 frame);
void HelixHistorySaved(const struct HelixContentStorage *store,u32 generation,u32 frame);
void HelixHistoryRecordSealed(const struct HelixContentStorage *,u32 generation,u32 frame,
    u32 slot,const struct HelixContentCheckpoint *old);
void HelixHistoryRecord(const struct HelixContentStorage *store,u32 generation,u32 frame,
    u32 slot,u32 node,u32 kind,u32 result,u32 choice,u32 source,u32 effectIndex);
u32 HelixHistoryBegin(struct HelixContentStorage *store,u32 generation,u32 frame,
    u32 slot,u32 command,u32 afterSerial);
u32 HelixHistoryConfirm(struct HelixContentStorage *store,u32 generation,u32 frame);
void HelixHistoryCancel(void);
u32 HelixHistoryBusy(void);
u32 HelixHistoryCandidate(void);
void HelixHistoryPoll(struct HelixContentStorage *store,u32 generation,u32 frame,u32 allowed);
#endif
