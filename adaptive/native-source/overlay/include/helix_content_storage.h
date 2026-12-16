#ifndef GUARD_HELIX_CONTENT_STORAGE_H
#define GUARD_HELIX_CONTENT_STORAGE_H

#ifdef HELIX_CONTENT_STORAGE_HOST
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#else
#include "global.h"
#endif

#define HELIX_CONTENT_STORAGE_MAGIC 0x32534348u
#define HELIX_CONTENT_STORAGE_VERSION 5
#define HELIX_CONTENT_STORAGE_BYTES 256
#define HELIX_CONTENT_STORAGE_OFFSET 15568
#define HELIX_CONTENT_STORAGE_SLOTS 2
#define HELIX_CONTENT_STORAGE_MAX_NODES 32
#define HELIX_CONTENT_STORAGE_NO_EFFECT 255

enum HelixContentStorageResult {
    HELIX_STORAGE_OK = 0,
    HELIX_STORAGE_ALREADY = 1,
    HELIX_STORAGE_INVALID = 2,
    HELIX_STORAGE_FULL = 3,
    HELIX_STORAGE_STALE = 4,
    HELIX_STORAGE_EXHAUSTED = 5,
    HELIX_STORAGE_EFFECT_REFUSED = 6,
};
enum HelixContentArchiveOperation {
    HELIX_ARCHIVE_LEGACY = 0, HELIX_ARCHIVE_V4_RETIRE = 1,
    HELIX_ARCHIVE_V4_SUSPEND = 2, HELIX_ARCHIVE_V4_RESTORE = 3,
    HELIX_ARCHIVE_RETIRE = 0x501, HELIX_ARCHIVE_SUSPEND = 0x502,
    HELIX_ARCHIVE_RESTORE = 0x503, HELIX_ARCHIVE_SEGMENT = 0x504,
};
enum HelixContentSlotStatus {
    HELIX_CONTENT_SLOT_FREE = 0,
    HELIX_CONTENT_SLOT_ACTIVE = 1,
    HELIX_CONTENT_SLOT_COMPLETE = 2,
};

struct HelixContentCheckpoint {
    u8 instanceId[16];
    u8 contentHash[32];
    u32 serial;
    u32 programRevision;
    u16 checkpoint;
    u8 status;
    u8 pendingEffect;
    u32 committedEffects[2];
    u32 pendingBinding;
    u32 pendingToken;
    u32 receiptRevision;
    u32 outcome;
    u32 segmentOrdinal;
    u8 reserved[8];
};

struct HelixContentStorage {
    u32 magic;
    u16 version;
    u16 bytes;
    u32 savedGeneration;
    u32 mutationRevision;
    u32 nextSerial;
    u8 storeId[16];
    u32 crc;
    u32 savedMutationRevision;
    u8 archiveHead[16];
    u32 archiveCount;
    struct HelixContentCheckpoint slots[HELIX_CONTENT_STORAGE_SLOTS];
};

struct HelixContentLegacyGeometry {
    u32 saveBlock1Bytes;
    u32 saveBlock2Bytes;
    u32 saveBlock3Bytes;
    u32 pokemonStorageBytes;
    u8 layoutHash[32];
};

/* The callback executes on the native main thread. FALSE requires no mutation;
 * TRUE requires the whole effect. It must not save, yield, or call this API. */
typedef u32 (*HelixContentEffectApply)(void *context);

extern const u8 gHelixContentLegacyLayoutHash[32];
/* version, size, SB1 offset, header size, slot size, CRC offset, slots offset,
 * instance/content/serial/checkpoint/status/pending/mask/receipt field offsets */
extern const u32 gHelixContentStorageLayout[16];

u32 HelixContentStorage_Crc(const struct HelixContentStorage *store);
u32 HelixContentStorage_Validate(const struct HelixContentStorage *store);
/* Read-only save scanner compatibility; no gameplay mutation accepts v2. */
u32 HelixContentStorage_ValidateReadable(const struct HelixContentStorage *store);
u32 HelixContentStorage_UpgradeV2(struct HelixContentStorage *store);
void HelixContentStorage_Sha256(const u8 *bytes, u32 size, u8 digest[32]);
/* Canonical HCA3 link; callers validate completed checkpoint and count first. */
void HelixContentStorage_ArchiveHead(const u8 storeId[16], const u8 previous[16],
    u32 newCount, const struct HelixContentCheckpoint *checkpoint, u8 head[16]);
void HelixContentStorage_OperationHead(const u8 storeId[16], const u8 previous[16],
    u32 ordinal, u32 operation, const struct HelixContentCheckpoint *checkpoint, u8 head[16]);
u32 HelixContentStorage_CheckArchived(const struct HelixContentStorage *store,
    const struct HelixContentCheckpoint *checkpoint, u32 operation);
/* The native history controller alone supplies the verified latest-link proof.
 * These primitives never accept host pointers as authority or execute effects. */
u32 HelixContentStorage_Suspend(struct HelixContentStorage *store, u32 slot);
u32 HelixContentStorage_Restore(struct HelixContentStorage *store, u32 slot,
    const struct HelixContentCheckpoint *checkpoint);
u32 HelixContentStorage_Migrate(struct HelixContentStorage *store,
    const u8 *oldExtension, u32 oldExtensionBytes,
    const struct HelixContentLegacyGeometry *geometry,
    const u8 storeId[16], u32 savedGeneration);
u32 HelixContentStorage_Admit(struct HelixContentStorage *store,
    u32 expectedSerial, const u8 instanceId[16], const u8 contentHash[32],
    u32 programRevision, u32 *slotOut);
u32 HelixContentStorage_AdmitAt(struct HelixContentStorage *store,
    u32 preferredSlot, u32 expectedSerial, const u8 instanceId[16], const u8 contentHash[32],
    u32 programRevision, u32 *slotOut);
u32 HelixContentStorage_SetCheckpoint(struct HelixContentStorage *store,
    u32 slot, u32 serial, u32 checkpoint);
u32 HelixContentStorage_StageEffect(struct HelixContentStorage *store,
    u32 slot, u32 serial, u32 effect, u32 binding, u32 consentToken);
u32 HelixContentStorage_CommitEffect(struct HelixContentStorage *store,
    u32 slot, u32 serial, u32 effect, u32 binding, u32 consentToken,
    HelixContentEffectApply apply, void *context);
/* Call after load/reconnect and B. Pending consent never survives that boundary. */
u32 HelixContentStorage_CancelPending(struct HelixContentStorage *store);
u32 HelixContentStorage_Complete(struct HelixContentStorage *store,
    u32 slot, u32 serial, u32 outcome);
/* Call when composing an ordinary save, before computing its checksums. */
u32 HelixContentStorage_BindSave(struct HelixContentStorage *store, u32 generation);
/* Host ACK must follow durable archive and matching observed ordinary save.
 * Only complete instances can retire. Serial numbers can never be reused. */
u32 HelixContentStorage_Retire(struct HelixContentStorage *store,
    u32 slot, u32 serial, const u8 instanceId[16], const u8 contentHash[32],
    u32 receiptRevision, u32 savedGeneration, u32 archiveAcknowledged);


u32 HelixContentStorage_AdmitSegmentAt(struct HelixContentStorage *,u32 slot,u32 serial,
    const u8 instance[16],const u8 package[32],u32 revision,u32 segment,u32 *slotOut);
u32 HelixContentStorage_StageSegmentEffect(struct HelixContentStorage *,u32 slot,u32 serial,
    u32 segment,u32 effect,u32 binding,u32 token);
u32 HelixContentStorage_CommitSegmentEffect(struct HelixContentStorage *,u32 slot,u32 serial,
    u32 segment,u32 effect,u32 binding,u32 token,HelixContentEffectApply,void *);
/* Trusted native boundary controller only: exact saved checkpoint and durable
 * archive ACK. This primitive does not execute an effect or write a save. */
u32 HelixContentStorage_AdvanceSegment(struct HelixContentStorage *,u32 slot,
    const struct HelixContentCheckpoint *expected,const u8 package[32],u32 revision,u32 segment,u32 archiveAck);
#endif
