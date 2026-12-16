#include "helix_content_storage.h"
#include <stddef.h>
#include <string.h>

#define MAX_U32 0xffffffffu
typedef char SegmentOffsetCheck[offsetof(struct HelixContentCheckpoint,segmentOrdinal)==84?1:-1];
typedef char StorageSizeCheck[sizeof(struct HelixContentStorage) == 256 ? 1 : -1];
typedef char CheckpointSizeCheck[sizeof(struct HelixContentCheckpoint) == 96 ? 1 : -1];
typedef char StorageOffsetCheck[offsetof(struct HelixContentStorage, slots) == 64 ? 1 : -1];
typedef char ArchiveHeadOffsetCheck[offsetof(struct HelixContentStorage, archiveHead) == 44 ? 1 : -1];
typedef char ArchiveCountOffsetCheck[offsetof(struct HelixContentStorage, archiveCount) == 60 ? 1 : -1];

const u8 gHelixContentLegacyLayoutHash[32] = {
    0x9b,0x3e,0xea,0x0b,0xb6,0x33,0x54,0x63,0x07,0x14,0x7e,0xed,0xab,0x39,0x45,0xb2,
    0xb9,0xdd,0xcc,0x95,0xf6,0xfd,0xbb,0x82,0xb2,0x99,0x26,0x41,0x17,0xf4,0xb1,0xd6
};
const u32 gHelixContentStorageLayout[16] = {
    HELIX_CONTENT_STORAGE_VERSION, sizeof(struct HelixContentStorage),
    HELIX_CONTENT_STORAGE_OFFSET, offsetof(struct HelixContentStorage, slots),
    sizeof(struct HelixContentCheckpoint), offsetof(struct HelixContentStorage, crc),
    offsetof(struct HelixContentStorage, slots),
    offsetof(struct HelixContentCheckpoint, instanceId),
    offsetof(struct HelixContentCheckpoint, contentHash),
    offsetof(struct HelixContentCheckpoint, serial),
    offsetof(struct HelixContentCheckpoint, checkpoint),
    offsetof(struct HelixContentCheckpoint, status),
    offsetof(struct HelixContentCheckpoint, pendingEffect),
    offsetof(struct HelixContentCheckpoint, committedEffects),
    offsetof(struct HelixContentCheckpoint, receiptRevision),
    offsetof(struct HelixContentStorage, savedMutationRevision)
};

static u32 Zero(const void *bytes, u32 size)
{
    const u8 *p = bytes;
    u32 i;
    for (i = 0; i < size; ++i)
        if (p[i] != 0) return 0;
    return 1;
}

/* SHA-256 (FIPS 180-4), bounded automatic storage. No mutable global state.
 * The rolling sixteen-word schedule avoids a 256-byte expansion on the GBA. */
static u32 RotateRight(u32 x,u32 n) { return (x>>n)|(x<<(32-n)); }
static void ShaBlock(u32 h[8],const u8 block[64])
{
    static const u32 k[64]={
        0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
        0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
        0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
        0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
        0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
        0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
        0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
        0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u};
    u32 w[16],a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],hh=h[7],i,t1,t2,x,y;
    for(i=0;i<16;i++) w[i]=((u32)block[i*4]<<24)|((u32)block[i*4+1]<<16)|((u32)block[i*4+2]<<8)|block[i*4+3];
    for(i=0;i<64;i++) {
        if(i>=16) {
            x=w[(i+1)&15];y=w[(i+14)&15];
            w[i&15]+=(RotateRight(x,7)^RotateRight(x,18)^(x>>3))+w[(i+9)&15]
                +(RotateRight(y,17)^RotateRight(y,19)^(y>>10));
        }
        t1=hh+(RotateRight(e,6)^RotateRight(e,11)^RotateRight(e,25))+((e&f)^((~e)&g))+k[i]+w[i&15];
        t2=(RotateRight(a,2)^RotateRight(a,13)^RotateRight(a,22))+((a&b)^(a&c)^(b&c));
        hh=g;g=f;f=e;e=d+t1;d=c;c=b;b=a;a=t1+t2;
    }
    h[0]+=a;h[1]+=b;h[2]+=c;h[3]+=d;h[4]+=e;h[5]+=f;h[6]+=g;h[7]+=hh;
}
void HelixContentStorage_Sha256(const u8 *bytes,u32 size,u8 digest[32])
{
    u32 h[8]={0x6a09e667u,0xbb67ae85u,0x3c6ef372u,0xa54ff53au,0x510e527fu,0x9b05688cu,0x1f83d9abu,0x5be0cd19u};
    u8 block[64];u32 left=size,i,lo=size<<3,hi=size>>29;
    while(left>=64) {ShaBlock(h,bytes);bytes+=64;left-=64;}
    memset(block,0,sizeof(block));if(left) memcpy(block,bytes,left);block[left]=0x80;
    if(left>=56) {ShaBlock(h,block);memset(block,0,sizeof(block));}
    for(i=0;i<4;i++) {block[56+i]=(u8)(hi>>(24-i*8));block[60+i]=(u8)(lo>>(24-i*8));}
    ShaBlock(h,block);
    for(i=0;i<32;i++) digest[i]=(u8)(h[i/4]>>(24-(i%4)*8));
}
static void Put32(u8 *out,u32 value)
{ out[0]=(u8)value;out[1]=(u8)(value>>8);out[2]=(u8)(value>>16);out[3]=(u8)(value>>24); }
void HelixContentStorage_ArchiveHead(const u8 storeId[16],const u8 previous[16],
    u32 newCount,const struct HelixContentCheckpoint *s,u8 head[16])
{
    u8 bytes[136],digest[32],*p=bytes+40;
    memcpy(bytes,"HCA3",4);memcpy(bytes+4,storeId,16);memcpy(bytes+20,previous,16);Put32(bytes+36,newCount);
    memcpy(p,s->instanceId,16);memcpy(p+16,s->contentHash,32);Put32(p+48,s->serial);Put32(p+52,s->programRevision);
    p[56]=(u8)s->checkpoint;p[57]=(u8)(s->checkpoint>>8);p[58]=s->status;p[59]=s->pendingEffect;
    Put32(p+60,s->committedEffects[0]);Put32(p+64,s->committedEffects[1]);Put32(p+68,s->pendingBinding);
    Put32(p+72,s->pendingToken);Put32(p+76,s->receiptRevision);Put32(p+80,s->outcome);Put32(p+84,s->segmentOrdinal);memcpy(p+88,s->reserved,8);
    HelixContentStorage_Sha256(bytes,sizeof(bytes),digest);memcpy(head,digest,16);
}

u32 HelixContentStorage_Crc(const struct HelixContentStorage *store)
{
    const u8 *p = (const u8 *)store;
    u32 crc = MAX_U32, i, bit;
    if (!store) return 0;
    for (i = 0; i < sizeof(*store); ++i) {
        u8 byte = (i >= offsetof(struct HelixContentStorage, crc)
            && i < offsetof(struct HelixContentStorage, crc) + sizeof(store->crc)) ? 0 : p[i];
        crc ^= byte;
        for (bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}

u32 HelixContentStorage_ValidateReadable(const struct HelixContentStorage *store)
{
    u32 i, j, occupied=0;
    if (!store || store->magic != HELIX_CONTENT_STORAGE_MAGIC
        || (store->version != 2 && store->version != 3 && store->version != 4 && store->version != HELIX_CONTENT_STORAGE_VERSION) || store->bytes != sizeof(*store)
        || store->mutationRevision == 0 || store->nextSerial == 0
        || store->savedMutationRevision > store->mutationRevision
        || Zero(store->storeId, sizeof(store->storeId))
        || (store->version == 2 && (!Zero(store->archiveHead,16) || store->archiveCount))
        || (store->version >= 3 && ((store->archiveCount == 0) != Zero(store->archiveHead,16)))
        || store->crc != HelixContentStorage_Crc(store)) return HELIX_STORAGE_INVALID;
    for (i = 0; i < HELIX_CONTENT_STORAGE_SLOTS; ++i) {
        const struct HelixContentCheckpoint *s = &store->slots[i];
        if (s->status == HELIX_CONTENT_SLOT_FREE) {
            if (!Zero(s, sizeof(*s))) return HELIX_STORAGE_INVALID;
            continue;
        }
        ++occupied;
        if ((s->status != HELIX_CONTENT_SLOT_ACTIVE && s->status != HELIX_CONTENT_SLOT_COMPLETE)
            || s->serial == 0 || s->serial >= store->nextSerial || s->programRevision == 0
            || s->receiptRevision == 0 || s->receiptRevision > store->mutationRevision
            || s->checkpoint >= HELIX_CONTENT_STORAGE_MAX_NODES
            || Zero(s->instanceId, sizeof(s->instanceId)) || Zero(s->contentHash, sizeof(s->contentHash))
            || !Zero(s->reserved, sizeof(s->reserved)) || (store->version<5 && s->segmentOrdinal)
            || s->segmentOrdinal>=s->programRevision || s->committedEffects[1] != 0
            || (s->status == HELIX_CONTENT_SLOT_ACTIVE && s->outcome != 0)) return HELIX_STORAGE_INVALID;
        if (s->pendingEffect == HELIX_CONTENT_STORAGE_NO_EFFECT) {
            if (s->pendingBinding || s->pendingToken) return HELIX_STORAGE_INVALID;
        } else if (s->pendingEffect >= HELIX_CONTENT_STORAGE_MAX_NODES
            || s->status != HELIX_CONTENT_SLOT_ACTIVE || !s->pendingBinding || !s->pendingToken
            || (s->committedEffects[0] & (1u << s->pendingEffect))) return HELIX_STORAGE_INVALID;
        for (j = 0; j < i; ++j)
            if (store->slots[j].status != HELIX_CONTENT_SLOT_FREE
                && (s->serial == store->slots[j].serial
                    || !memcmp(s->instanceId, store->slots[j].instanceId, sizeof(s->instanceId))))
                return HELIX_STORAGE_INVALID;
    }
    if (occupied > store->nextSerial-1 || (store->version < 4 &&
        (store->archiveCount > store->nextSerial-1 || occupied > store->nextSerial-1-store->archiveCount))
        || (store->version >= 4 && store->archiveCount >= store->mutationRevision)) return HELIX_STORAGE_INVALID;
    return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_Validate(const struct HelixContentStorage *store)
{
    return store && store->version == HELIX_CONTENT_STORAGE_VERSION
        ? HelixContentStorage_ValidateReadable(store) : HELIX_STORAGE_INVALID;
}

static void Seal(struct HelixContentStorage *store)
{
    store->crc = HelixContentStorage_Crc(store);
}

static u32 Mutable(struct HelixContentStorage *store)
{
    u32 result = HelixContentStorage_Validate(store);
    if (result != HELIX_STORAGE_OK) return result;
    return store->mutationRevision == MAX_U32 ? HELIX_STORAGE_EXHAUSTED : HELIX_STORAGE_OK;
}

static u32 Slot(struct HelixContentStorage *store, u32 slot, u32 serial)
{
    u32 result = Mutable(store);
    if (result != HELIX_STORAGE_OK) return result;
    if (slot >= HELIX_CONTENT_STORAGE_SLOTS || !serial) return HELIX_STORAGE_INVALID;
    if (store->slots[slot].status == HELIX_CONTENT_SLOT_FREE || store->slots[slot].serial != serial)
        return HELIX_STORAGE_STALE;
    return HELIX_STORAGE_OK;
}

static void Changed(struct HelixContentStorage *store, struct HelixContentCheckpoint *slot)
{
    ++store->mutationRevision;
    if (slot) slot->receiptRevision = store->mutationRevision;
    Seal(store);
}

u32 HelixContentStorage_UpgradeV2(struct HelixContentStorage *store)
{
    u32 i, required=1;
    if (HelixContentStorage_ValidateReadable(store)!=HELIX_STORAGE_OK) return HELIX_STORAGE_INVALID;
    if (store->version==HELIX_CONTENT_STORAGE_VERSION) return HELIX_STORAGE_ALREADY;
    for(i=0;i<HELIX_CONTENT_STORAGE_SLOTS;i++)
        if(store->slots[i].status && store->slots[i].pendingEffect!=HELIX_CONTENT_STORAGE_NO_EFFECT) required=2;
    if(store->mutationRevision>MAX_U32-required) return HELIX_STORAGE_EXHAUSTED;
    if(store->archiveCount>store->mutationRevision) return HELIX_STORAGE_INVALID;
    /* Preserve accepted pins, ancestry and saved watermark. Migration clears
     * any transient consent itself; a caller cannot accidentally revive it. */
    store->version=HELIX_CONTENT_STORAGE_VERSION;
    Changed(store,NULL);
    if(required==2) HelixContentStorage_CancelPending(store);
    return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_Migrate(struct HelixContentStorage *store,
    const u8 *oldExtension, u32 oldExtensionBytes,
    const struct HelixContentLegacyGeometry *geometry,
    const u8 storeId[16], u32 savedGeneration)
{
    u8 identity[16];
    if (!store || !oldExtension || !geometry || !storeId
        || oldExtensionBytes != sizeof(*store) || !Zero(oldExtension, oldExtensionBytes)
        || geometry->saveBlock1Bytes != 15568 || geometry->saveBlock2Bytes != 3884
        || geometry->saveBlock3Bytes != 1624 || geometry->pokemonStorageBytes != 34144
        || memcmp(geometry->layoutHash, gHelixContentLegacyLayoutHash, 32)
        || Zero(storeId, 16)) return HELIX_STORAGE_INVALID;
    memcpy(identity, storeId, sizeof(identity));
    memset(store, 0, sizeof(*store));
    store->magic = HELIX_CONTENT_STORAGE_MAGIC;
    store->version = HELIX_CONTENT_STORAGE_VERSION;
    store->bytes = sizeof(*store);
    store->savedGeneration = savedGeneration;
    store->mutationRevision = 1;
    store->nextSerial = 1;
    memcpy(store->storeId, identity, sizeof(identity));
    Seal(store);
    return HELIX_STORAGE_OK;
}

static u32 AdmitInternal(struct HelixContentStorage *store,
    u32 expectedSerial, const u8 instanceId[16], const u8 contentHash[32],
    u32 programRevision, u32 *slotOut, u32 preferredSlot, u32 automatic,u32 segment)
{
    u32 i, freeSlot = HELIX_CONTENT_STORAGE_SLOTS, result = Mutable(store);
    struct HelixContentCheckpoint *s;
    if (result != HELIX_STORAGE_OK) return result;
    if (!instanceId || !contentHash || !slotOut || !programRevision
        || Zero(instanceId, 16) || Zero(contentHash, 32)
        || (!automatic && preferredSlot >= HELIX_CONTENT_STORAGE_SLOTS)) return HELIX_STORAGE_INVALID;
    for (i = 0; i < HELIX_CONTENT_STORAGE_SLOTS; ++i) {
        s = &store->slots[i];
        if (s->status == HELIX_CONTENT_SLOT_FREE) { freeSlot = i; continue; }
        if (s->serial == expectedSerial || !memcmp(s->instanceId, instanceId, 16)) {
            if (s->serial != expectedSerial || memcmp(s->instanceId, instanceId, 16)
                || memcmp(s->contentHash, contentHash, 32) || s->programRevision != programRevision || s->segmentOrdinal!=segment
                || (!automatic && preferredSlot != i))
                return HELIX_STORAGE_STALE;
            *slotOut = i;
            return HELIX_STORAGE_ALREADY;
        }
    }
    if (expectedSerial != store->nextSerial || segment) return HELIX_STORAGE_STALE;
    if (store->nextSerial == MAX_U32) return HELIX_STORAGE_EXHAUSTED;
    if (!automatic) {
        if (store->slots[preferredSlot].status != HELIX_CONTENT_SLOT_FREE) return HELIX_STORAGE_FULL;
        freeSlot = preferredSlot;
    }
    if (freeSlot == HELIX_CONTENT_STORAGE_SLOTS) return HELIX_STORAGE_FULL;
    s = &store->slots[freeSlot];
    memcpy(s->instanceId, instanceId, 16);
    memcpy(s->contentHash, contentHash, 32);
    s->serial = store->nextSerial++;
    s->programRevision = programRevision;
    s->status = HELIX_CONTENT_SLOT_ACTIVE;
    s->pendingEffect = HELIX_CONTENT_STORAGE_NO_EFFECT;
    *slotOut = freeSlot;
    Changed(store, s);
    return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_Admit(struct HelixContentStorage *store,
    u32 expectedSerial, const u8 instanceId[16], const u8 contentHash[32],
    u32 programRevision, u32 *slotOut)
{
    return AdmitInternal(store, expectedSerial, instanceId, contentHash, programRevision, slotOut, 0, 1, 0);
}

u32 HelixContentStorage_AdmitAt(struct HelixContentStorage *store,
    u32 preferredSlot, u32 expectedSerial, const u8 instanceId[16], const u8 contentHash[32],
    u32 programRevision, u32 *slotOut)
{
    return AdmitInternal(store, expectedSerial, instanceId, contentHash, programRevision, slotOut, preferredSlot, 0, 0);
}

u32 HelixContentStorage_SetCheckpoint(struct HelixContentStorage *store,
    u32 slot, u32 serial, u32 checkpoint)
{
    u32 result = Slot(store, slot, serial);
    struct HelixContentCheckpoint *s;
    if (result != HELIX_STORAGE_OK) return result;
    s = &store->slots[slot];
    if (checkpoint >= HELIX_CONTENT_STORAGE_MAX_NODES) return HELIX_STORAGE_INVALID;
    if (s->status != HELIX_CONTENT_SLOT_ACTIVE || s->pendingEffect != HELIX_CONTENT_STORAGE_NO_EFFECT)
        return HELIX_STORAGE_STALE;
    if (s->checkpoint == checkpoint) return HELIX_STORAGE_ALREADY;
    s->checkpoint = checkpoint;
    Changed(store, s);
    return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_StageSegmentEffect(struct HelixContentStorage *store,
    u32 slot, u32 serial,u32 segment, u32 effect, u32 binding, u32 consentToken)
{
    u32 result = Slot(store, slot, serial);
    struct HelixContentCheckpoint *s;
    if (result != HELIX_STORAGE_OK) return result;
    if (effect >= HELIX_CONTENT_STORAGE_MAX_NODES || !binding || !consentToken)
        return HELIX_STORAGE_INVALID;
    s = &store->slots[slot];
    if(s->segmentOrdinal!=segment) return HELIX_STORAGE_STALE;
    if (s->committedEffects[0] & (1u << effect)) return HELIX_STORAGE_ALREADY;
    if (s->status != HELIX_CONTENT_SLOT_ACTIVE) return HELIX_STORAGE_STALE;
    if (s->pendingEffect != HELIX_CONTENT_STORAGE_NO_EFFECT) {
        return s->pendingEffect == effect && s->pendingBinding == binding && s->pendingToken == consentToken
            ? HELIX_STORAGE_ALREADY : HELIX_STORAGE_STALE;
    }
    s->pendingEffect = effect;
    s->pendingBinding = binding;
    s->pendingToken = consentToken;
    Changed(store, s);
    return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_CommitSegmentEffect(struct HelixContentStorage *store,
    u32 slot, u32 serial,u32 segment, u32 effect, u32 binding, u32 consentToken,
    HelixContentEffectApply apply, void *context)
{
    u32 result = Slot(store, slot, serial);
    struct HelixContentCheckpoint *s;
    if (result != HELIX_STORAGE_OK) return result;
    if (effect >= HELIX_CONTENT_STORAGE_MAX_NODES || !apply) return HELIX_STORAGE_INVALID;
    s = &store->slots[slot];
    if(s->segmentOrdinal!=segment) return HELIX_STORAGE_STALE;
    if (s->committedEffects[0] & (1u << effect)) return HELIX_STORAGE_ALREADY;
    if (s->status != HELIX_CONTENT_SLOT_ACTIVE || s->pendingEffect != effect
        || s->pendingBinding != binding || s->pendingToken != consentToken)
        return HELIX_STORAGE_STALE;
    if (!apply(context)) return HELIX_STORAGE_EFFECT_REFUSED;
    s->committedEffects[0] |= 1u << effect;
    s->pendingEffect = HELIX_CONTENT_STORAGE_NO_EFFECT;
    s->pendingBinding = s->pendingToken = 0;
    Changed(store, s);
    return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_CancelPending(struct HelixContentStorage *store)
{
    u32 i, changed = 0, result = Mutable(store);
    if (result != HELIX_STORAGE_OK) return result;
    for (i = 0; i < HELIX_CONTENT_STORAGE_SLOTS; ++i) {
        struct HelixContentCheckpoint *s = &store->slots[i];
        if (s->status != HELIX_CONTENT_SLOT_FREE && s->pendingEffect != HELIX_CONTENT_STORAGE_NO_EFFECT) {
            s->pendingEffect = HELIX_CONTENT_STORAGE_NO_EFFECT;
            s->pendingBinding = s->pendingToken = 0;
            s->receiptRevision = store->mutationRevision + 1;
            changed = 1;
        }
    }
    if (!changed) return HELIX_STORAGE_ALREADY;
    Changed(store, NULL);
    return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_Complete(struct HelixContentStorage *store,
    u32 slot, u32 serial, u32 outcome)
{
    u32 result = Slot(store, slot, serial);
    struct HelixContentCheckpoint *s;
    if (result != HELIX_STORAGE_OK) return result;
    s = &store->slots[slot];
    if (s->status == HELIX_CONTENT_SLOT_COMPLETE)
        return s->outcome == outcome ? HELIX_STORAGE_ALREADY : HELIX_STORAGE_STALE;
    if (s->pendingEffect != HELIX_CONTENT_STORAGE_NO_EFFECT) return HELIX_STORAGE_STALE;
    s->status = HELIX_CONTENT_SLOT_COMPLETE;
    s->outcome = outcome;
    Changed(store, s);
    return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_BindSave(struct HelixContentStorage *store, u32 generation)
{
    u32 result = HelixContentStorage_ValidateReadable(store);
    if (result != HELIX_STORAGE_OK) return result;
    store->savedGeneration = generation;
    store->savedMutationRevision = store->mutationRevision;
    Seal(store);
    return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_Retire(struct HelixContentStorage *store,
    u32 slot, u32 serial, const u8 instanceId[16], const u8 contentHash[32],
    u32 receiptRevision, u32 savedGeneration, u32 archiveAcknowledged)
{
    u32 result = Slot(store, slot, serial);
    struct HelixContentCheckpoint *s;
    u8 head[16];
    if (result != HELIX_STORAGE_OK) return result;
    s = &store->slots[slot];
    if (!instanceId || !contentHash || archiveAcknowledged != 1) return HELIX_STORAGE_INVALID;
    if (s->status != HELIX_CONTENT_SLOT_COMPLETE || memcmp(s->instanceId, instanceId, 16)
        || memcmp(s->contentHash, contentHash, 32) || s->receiptRevision != receiptRevision
        || store->savedGeneration != savedGeneration || store->savedMutationRevision < s->receiptRevision)
        return HELIX_STORAGE_STALE;
    if(store->archiveCount==MAX_U32) return HELIX_STORAGE_EXHAUSTED;
    HelixContentStorage_OperationHead(store->storeId,store->archiveHead,store->archiveCount+1,HELIX_ARCHIVE_RETIRE,s,head);
    if(Zero(head,sizeof(head))) return HELIX_STORAGE_EXHAUSTED;
    memcpy(store->archiveHead,head,sizeof(head));
    ++store->archiveCount;
    memset(s, 0, sizeof(*s));
    Changed(store, NULL);
    return HELIX_STORAGE_OK;
}

/* Public journal commitments are ancestry/corruption checks, not secret MACs. */
void HelixContentStorage_OperationHead(const u8 storeId[16],const u8 previous[16],
    u32 ordinal,u32 operation,const struct HelixContentCheckpoint *checkpoint,u8 head[16])
{
    u8 wire[140],digest[32];
    if(operation==HELIX_ARCHIVE_LEGACY) {
        HelixContentStorage_ArchiveHead(storeId,previous,ordinal,checkpoint,head);return;
    }
    memcpy(wire,operation>=0x500?"HCO5":"HCO4",4);memcpy(wire+4,storeId,16);memcpy(wire+20,previous,16);
    Put32(wire+36,ordinal);Put32(wire+40,operation);
    /* Checkpoint is a specified little-endian wire structure on the target.
     * Encode each integer explicitly so host verification is portable. */
    memcpy(wire+44,checkpoint,96);
    Put32(wire+92,checkpoint->serial);Put32(wire+96,checkpoint->programRevision);
    wire[100]=(u8)checkpoint->checkpoint;wire[101]=(u8)(checkpoint->checkpoint>>8);
    Put32(wire+104,checkpoint->committedEffects[0]);Put32(wire+108,checkpoint->committedEffects[1]);
    Put32(wire+112,checkpoint->pendingBinding);Put32(wire+116,checkpoint->pendingToken);
    Put32(wire+120,checkpoint->receiptRevision);Put32(wire+124,checkpoint->outcome);Put32(wire+128,checkpoint->segmentOrdinal);
    HelixContentStorage_Sha256(wire,sizeof(wire),digest);memcpy(head,digest,16);
}
u32 HelixContentStorage_CheckArchived(const struct HelixContentStorage *store,
    const struct HelixContentCheckpoint *s,u32 operation)
{
    u32 legacy=operation<=HELIX_ARCHIVE_V4_RESTORE;
    if(!store || !s || (!legacy && (operation<HELIX_ARCHIVE_RETIRE || operation>HELIX_ARCHIVE_SEGMENT))
        || !s->serial || s->serial>=store->nextSerial
        || !s->programRevision || !s->receiptRevision || s->receiptRevision>store->mutationRevision
        || s->checkpoint>=32 || Zero(s->instanceId,16) || Zero(s->contentHash,32)
        || s->pendingEffect!=255 || s->pendingBinding || s->pendingToken || s->committedEffects[1]
        || !Zero(s->reserved,8) || (legacy && s->segmentOrdinal)
        || s->segmentOrdinal>=s->programRevision) return HELIX_STORAGE_INVALID;
    if(operation==HELIX_ARCHIVE_LEGACY || operation==HELIX_ARCHIVE_V4_RETIRE || operation==HELIX_ARCHIVE_RETIRE)
        return s->status==HELIX_CONTENT_SLOT_COMPLETE?HELIX_STORAGE_OK:HELIX_STORAGE_INVALID;
    return s->status==HELIX_CONTENT_SLOT_ACTIVE && !s->outcome?HELIX_STORAGE_OK:HELIX_STORAGE_INVALID;
}
static u32 AppendOperation(struct HelixContentStorage *store,u32 operation,
    const struct HelixContentCheckpoint *checkpoint)
{
    u8 head[16];
    if(store->archiveCount==MAX_U32) return HELIX_STORAGE_EXHAUSTED;
    HelixContentStorage_OperationHead(store->storeId,store->archiveHead,store->archiveCount+1,operation,checkpoint,head);
    if(Zero(head,16)) return HELIX_STORAGE_EXHAUSTED;
    memcpy(store->archiveHead,head,16);++store->archiveCount;return HELIX_STORAGE_OK;
}
u32 HelixContentStorage_Suspend(struct HelixContentStorage *store,u32 slot)
{
    u32 result=Mutable(store);
    if(result!=HELIX_STORAGE_OK) return result;
    if(slot>=2 || store->savedMutationRevision!=store->mutationRevision
        || HelixContentStorage_CheckArchived(store,&store->slots[slot],HELIX_ARCHIVE_SUSPEND)!=HELIX_STORAGE_OK)
        return HELIX_STORAGE_STALE;
    result=AppendOperation(store,HELIX_ARCHIVE_SUSPEND,&store->slots[slot]);
    if(result!=HELIX_STORAGE_OK) return result;
    memset(&store->slots[slot],0,96);Changed(store,NULL);return HELIX_STORAGE_OK;
}
u32 HelixContentStorage_Restore(struct HelixContentStorage *store,u32 slot,
    const struct HelixContentCheckpoint *checkpoint)
{
    u32 i,result=Mutable(store);
    if(result!=HELIX_STORAGE_OK) return result;
    if(slot>=2 || store->slots[slot].status || store->savedMutationRevision!=store->mutationRevision
        || HelixContentStorage_CheckArchived(store,checkpoint,HELIX_ARCHIVE_RESTORE)!=HELIX_STORAGE_OK)
        return HELIX_STORAGE_STALE;
    for(i=0;i<2;i++) if(store->slots[i].status && (store->slots[i].serial==checkpoint->serial
        || !memcmp(store->slots[i].instanceId,checkpoint->instanceId,16))) return HELIX_STORAGE_STALE;
    result=AppendOperation(store,HELIX_ARCHIVE_RESTORE,checkpoint);
    if(result!=HELIX_STORAGE_OK) return result;
    memcpy(&store->slots[slot],checkpoint,96);Changed(store,NULL);return HELIX_STORAGE_OK;
}

u32 HelixContentStorage_AdmitSegmentAt(struct HelixContentStorage *store,u32 slot,u32 serial,
    const u8 instance[16],const u8 package[32],u32 revision,u32 segment,u32 *slotOut)
{ return AdmitInternal(store,serial,instance,package,revision,slotOut,slot,0,segment); }
u32 HelixContentStorage_StageEffect(struct HelixContentStorage *store,u32 slot,u32 serial,u32 effect,u32 binding,u32 token)
{ return HelixContentStorage_StageSegmentEffect(store,slot,serial,0,effect,binding,token); }
u32 HelixContentStorage_CommitEffect(struct HelixContentStorage *store,u32 slot,u32 serial,u32 effect,u32 binding,u32 token,
    HelixContentEffectApply apply,void *context)
{ return HelixContentStorage_CommitSegmentEffect(store,slot,serial,0,effect,binding,token,apply,context); }
u32 HelixContentStorage_AdvanceSegment(struct HelixContentStorage *store,u32 slot,
    const struct HelixContentCheckpoint *expected,const u8 package[32],u32 revision,u32 segment,u32 archiveAck)
{
    u32 i,result=Mutable(store);struct HelixContentCheckpoint *s;
    if(result!=HELIX_STORAGE_OK) return result;
    if(slot>=2 || !expected || !package || archiveAck!=1 || Zero(package,32)) return HELIX_STORAGE_INVALID;
    s=&store->slots[slot];
    if(memcmp(s,expected,96) || s->status!=HELIX_CONTENT_SLOT_ACTIVE
        || store->savedMutationRevision!=store->mutationRevision
        || !memcmp(s->contentHash,package,32)) return HELIX_STORAGE_STALE;
    for(i=0;i<2;i++) if(store->slots[i].status && store->slots[i].pendingEffect!=255) return HELIX_STORAGE_STALE;
    if(s->programRevision==MAX_U32 || s->segmentOrdinal==MAX_U32) return HELIX_STORAGE_EXHAUSTED;
    if(revision!=s->programRevision+1 || segment!=s->segmentOrdinal+1) return HELIX_STORAGE_STALE;
    result=AppendOperation(store,HELIX_ARCHIVE_SEGMENT,s);if(result!=HELIX_STORAGE_OK) return result;
    memcpy(s->contentHash,package,32);s->programRevision=revision;s->segmentOrdinal=segment;
    s->checkpoint=0;s->committedEffects[0]=s->committedEffects[1]=0;
    s->pendingEffect=255;s->pendingBinding=s->pendingToken=0;s->outcome=0;
    Changed(store,s);return HELIX_STORAGE_OK;
}
