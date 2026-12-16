#include "helix_content_storage.h"
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const u8 instance[16] = {1};
static const u8 pin[32] = {2};
static const u8 branch[16] = {3};
static const u8 zeros[256] = {0};
static struct HelixContentLegacyGeometry geometry;
static u32 callbackCalls;
static u32 resources;

static void Initialize(struct HelixContentStorage *s)
{
    geometry.saveBlock1Bytes = 15568;
    geometry.saveBlock2Bytes = 3884;
    geometry.saveBlock3Bytes = 1624;
    geometry.pokemonStorageBytes = 34144;
    memcpy(geometry.layoutHash, gHelixContentLegacyLayoutHash, 32);
    assert(HelixContentStorage_Migrate(s, zeros, sizeof(zeros), &geometry, branch, 7) == HELIX_STORAGE_OK);
    assert(HelixContentStorage_Validate(s) == HELIX_STORAGE_OK);
}

static u32 Admit(struct HelixContentStorage *s)
{
    u32 slot = 88;
    assert(HelixContentStorage_Admit(s, 1, instance, pin, 1, &slot) == HELIX_STORAGE_OK);
    assert(slot < 2);
    return slot;
}

static u32 Effect(void *context)
{
    u32 *cost = context;
    ++callbackCalls;
    if (resources < *cost) return 0;
    resources -= *cost;
    return 1;
}

static void Migrate(void)
{
    struct HelixContentStorage s, original;
    u8 unknown[256] = {0};
    u32 i;
    Initialize(&s);
    original = s;
    for (i = 0; i < sizeof(unknown); ++i) {
        unknown[i] = 1;
        assert(HelixContentStorage_Migrate(&s, unknown, sizeof(unknown), &geometry, branch, 7) == HELIX_STORAGE_INVALID);
        assert(!memcmp(&s, &original, sizeof(s)));
        unknown[i] = 0;
    }
    geometry.layoutHash[8] ^= 1;
    assert(HelixContentStorage_Migrate(&s, zeros, sizeof(zeros), &geometry, branch, 7) == HELIX_STORAGE_INVALID);
    geometry.layoutHash[8] ^= 1;
    ++geometry.saveBlock1Bytes;
    assert(HelixContentStorage_Migrate(&s, zeros, sizeof(zeros), &geometry, branch, 7) == HELIX_STORAGE_INVALID);
    assert(!memcmp(&s, &original, sizeof(s)));
}

static void Corruption(void)
{
    struct HelixContentStorage s, valid;
    u32 i, bit;
    Initialize(&valid);
    Admit(&valid);
    for (i = 0; i < sizeof(valid); ++i) {
        for (bit = 0; bit < 8; ++bit) {
            s = valid;
            ((u8 *)&s)[i] ^= 1u << bit;
            assert(HelixContentStorage_Validate(&s) == HELIX_STORAGE_INVALID);
        }
    }
    s = valid;
    s.version = 6;
    s.crc = HelixContentStorage_Crc(&s);
    assert(HelixContentStorage_Validate(&s) == HELIX_STORAGE_INVALID);
    s = valid;
    s.archiveHead[8] = 1;
    s.crc = HelixContentStorage_Crc(&s);
    assert(HelixContentStorage_Validate(&s) == HELIX_STORAGE_INVALID);
}

static void Admission(void)
{
    struct HelixContentStorage s, before;
    u32 slot, again;
    u8 other[16] = {4}, otherPin[32] = {5};
    Initialize(&s);
    slot = Admit(&s);
    before = s;
    assert(HelixContentStorage_Admit(&s, 1, instance, pin, 1, &again) == HELIX_STORAGE_ALREADY);
    assert(again == slot && !memcmp(&s, &before, sizeof(s)));
    assert(HelixContentStorage_Admit(&s, 1, instance, otherPin, 1, &again) == HELIX_STORAGE_STALE);
    assert(HelixContentStorage_Admit(&s, 2, instance, pin, 1, &again) == HELIX_STORAGE_STALE);
    assert(HelixContentStorage_Admit(&s, 2, other, pin, 1, &again) == HELIX_STORAGE_OK);
    assert(again != slot);
    other[0] = 6;
    before = s;
    assert(HelixContentStorage_Admit(&s, 3, other, pin, 1, &again) == HELIX_STORAGE_FULL);
    assert(!memcmp(&s, &before, sizeof(s)));
}

static void Effects(void)
{
    struct HelixContentStorage s, before;
    u32 slot, cost = 2;
    Initialize(&s);
    slot = Admit(&s);
    resources = 4;
    callbackCalls = 0;
    assert(HelixContentStorage_CommitEffect(&s, slot, 1, 31, 11, 12, Effect, &cost) == HELIX_STORAGE_STALE);
    assert(callbackCalls == 0 && resources == 4);
    assert(HelixContentStorage_StageEffect(&s, slot, 1, 31, 11, 0) == HELIX_STORAGE_INVALID);
    assert(HelixContentStorage_StageEffect(&s, slot, 1, 32, 11, 12) == HELIX_STORAGE_INVALID);
    assert(HelixContentStorage_StageEffect(&s, slot, 1, 31, 11, 12) == HELIX_STORAGE_OK);
    assert(HelixContentStorage_CommitEffect(&s, slot, 1, 31, 99, 12, Effect, &cost) == HELIX_STORAGE_STALE);
    assert(HelixContentStorage_CommitEffect(&s, slot, 1, 31, 11, 99, Effect, &cost) == HELIX_STORAGE_STALE);
    assert(callbackCalls == 0 && resources == 4);
    assert(HelixContentStorage_CommitEffect(&s, slot, 1, 31, 11, 12, Effect, &cost) == HELIX_STORAGE_OK);
    assert(callbackCalls == 1 && resources == 2);
    before = s;
    assert(HelixContentStorage_CommitEffect(&s, slot, 1, 31, 11, 12, Effect, &cost) == HELIX_STORAGE_ALREADY);
    assert(callbackCalls == 1 && resources == 2 && !memcmp(&s, &before, sizeof(s)));
    assert(HelixContentStorage_Validate(&s) == HELIX_STORAGE_OK);
}

static void Depleted(void)
{
    struct HelixContentStorage s, before;
    u32 slot, cost = 2;
    Initialize(&s);
    slot = Admit(&s);
    resources = 1;
    assert(HelixContentStorage_StageEffect(&s, slot, 1, 0, 11, 12) == HELIX_STORAGE_OK);
    before = s;
    assert(HelixContentStorage_CommitEffect(&s, slot, 1, 0, 11, 12, Effect, &cost) == HELIX_STORAGE_EFFECT_REFUSED);
    assert(resources == 1 && !memcmp(&s, &before, sizeof(s)));
    assert(HelixContentStorage_CancelPending(&s) == HELIX_STORAGE_OK);
    assert(HelixContentStorage_CommitEffect(&s, slot, 1, 0, 11, 12, Effect, &cost) == HELIX_STORAGE_STALE);
}

static void Crash(void)
{
    struct HelixContentStorage s, saved;
    u32 slot, cost = 1;
    Initialize(&s);
    slot = Admit(&s);
    resources = 3;
    callbackCalls = 0;
    assert(HelixContentStorage_StageEffect(&s, slot, 1, 2, 3, 4) == HELIX_STORAGE_OK);
    assert(HelixContentStorage_BindSave(&s, 8) == HELIX_STORAGE_OK);
    saved = s; /* Crash before effect: restore ordinary-save snapshot, discard consent. */
    assert(HelixContentStorage_CancelPending(&saved) == HELIX_STORAGE_OK);
    assert(HelixContentStorage_CommitEffect(&saved, slot, 1, 2, 3, 4, Effect, &cost) == HELIX_STORAGE_STALE);
    assert(callbackCalls == 0 && resources == 3);
    assert(HelixContentStorage_StageEffect(&saved, slot, 1, 2, 3, 5) == HELIX_STORAGE_OK);
    assert(HelixContentStorage_CommitEffect(&saved, slot, 1, 2, 3, 5, Effect, &cost) == HELIX_STORAGE_OK);
    assert(HelixContentStorage_BindSave(&saved, 9) == HELIX_STORAGE_OK);
    s = saved; /* Lost host acknowledgement after saved effect. */
    assert(HelixContentStorage_CancelPending(&s) == HELIX_STORAGE_ALREADY);
    assert(HelixContentStorage_CommitEffect(&s, slot, 1, 2, 3, 5, Effect, &cost) == HELIX_STORAGE_ALREADY);
    assert(callbackCalls == 1 && resources == 2);
}

static void Retirement(void)
{
    struct HelixContentStorage s, before;
    u32 slot, revision, again;
    Initialize(&s);
    slot = Admit(&s);
    assert(HelixContentStorage_Complete(&s, slot, 1, 42) == HELIX_STORAGE_OK);
    revision = s.slots[slot].receiptRevision;
    before = s;
    assert(HelixContentStorage_Retire(&s, slot, 1, instance, pin, revision, 7, 1) == HELIX_STORAGE_STALE);
    assert(!memcmp(&s, &before, sizeof(s)));
    assert(HelixContentStorage_BindSave(&s, 8) == HELIX_STORAGE_OK);
    assert(HelixContentStorage_Retire(&s, slot, 1, instance, pin, revision, 8, 0) == HELIX_STORAGE_INVALID);
    assert(HelixContentStorage_Retire(&s, slot, 1, instance, pin, revision - 1, 8, 1) == HELIX_STORAGE_STALE);
    assert(HelixContentStorage_Retire(&s, slot, 1, instance, pin, revision, 7, 1) == HELIX_STORAGE_STALE);
    assert(HelixContentStorage_Retire(&s, slot, 1, instance, pin, revision, 8, 1) == HELIX_STORAGE_OK);
    assert(HelixContentStorage_Admit(&s, 1, instance, pin, 1, &again) == HELIX_STORAGE_STALE);
    assert(HelixContentStorage_Validate(&s) == HELIX_STORAGE_OK && s.nextSerial == 2);
}

static void Exhaustion(void)
{
    struct HelixContentStorage s, before;
    u32 slot;
    Initialize(&s);
    s.nextSerial = 0xffffffffu;
    s.crc = HelixContentStorage_Crc(&s);
    before = s;
    assert(HelixContentStorage_Admit(&s, 0xffffffffu, instance, pin, 1, &slot) == HELIX_STORAGE_EXHAUSTED);
    assert(!memcmp(&s, &before, sizeof(s)));
    Initialize(&s);
    slot = Admit(&s);
    s.mutationRevision = 0xffffffffu;
    s.crc = HelixContentStorage_Crc(&s);
    before = s;
    assert(HelixContentStorage_SetCheckpoint(&s, slot, 1, 1) == HELIX_STORAGE_EXHAUSTED);
    assert(!memcmp(&s, &before, sizeof(s)));
}

static void Campaign(void)
{
    struct HelixContentStorage s;
    u32 i, slot, otherSlot, cost = 1;
    u8 id[16] = {7}, other[16] = {8};
    Initialize(&s);
    assert(HelixContentStorage_Admit(&s, 1, other, pin, 1, &otherSlot) == HELIX_STORAGE_OK);
    resources = 64;
    callbackCalls = 0;
    for (i = 0; i < 64; ++i) {
        u32 serial = s.nextSerial;
        id[1] = i;
        assert(HelixContentStorage_Admit(&s, serial, id, pin, 1, &slot) == HELIX_STORAGE_OK);
        assert(slot != otherSlot);
        assert(HelixContentStorage_SetCheckpoint(&s, slot, serial, 1) == HELIX_STORAGE_OK);
        assert(HelixContentStorage_StageEffect(&s, slot, serial, 1, 11, 12) == HELIX_STORAGE_OK);
        assert(HelixContentStorage_CommitEffect(&s, slot, serial, 1, 11, 12, Effect, &cost) == HELIX_STORAGE_OK);
        assert(HelixContentStorage_CommitEffect(&s, slot, serial, 1, 11, 12, Effect, &cost) == HELIX_STORAGE_ALREADY);
        assert(HelixContentStorage_Complete(&s, slot, serial, i) == HELIX_STORAGE_OK);
        assert(HelixContentStorage_BindSave(&s, i + 8) == HELIX_STORAGE_OK);
        assert(HelixContentStorage_Retire(&s, slot, serial, id, pin, s.slots[slot].receiptRevision, i + 8, 1) == HELIX_STORAGE_OK);
        assert(s.slots[otherSlot].serial == 1 && HelixContentStorage_Validate(&s) == HELIX_STORAGE_OK);
    }
    assert(resources == 0 && callbackCalls == 64 && s.nextSerial == 66);
}

static void ExactSlot(void)
{
    struct HelixContentStorage s, before;
    u8 other[16]={7}, newer[16]={8};
    u32 slot=44;
    Initialize(&s);
    before=s;
    assert(HelixContentStorage_AdmitAt(&s,2,1,instance,pin,1,&slot)==HELIX_STORAGE_INVALID);
    assert(!memcmp(&s,&before,sizeof(s)) && slot==44);
    assert(HelixContentStorage_AdmitAt(&s,1,1,instance,pin,1,&slot)==HELIX_STORAGE_OK && slot==1);
    before=s;
    assert(HelixContentStorage_AdmitAt(&s,0,1,instance,pin,1,&slot)==HELIX_STORAGE_STALE);
    assert(!memcmp(&s,&before,sizeof(s)));
    assert(HelixContentStorage_AdmitAt(&s,1,2,other,pin,1,&slot)==HELIX_STORAGE_FULL);
    assert(HelixContentStorage_AdmitAt(&s,1,1,instance,pin,1,&slot)==HELIX_STORAGE_ALREADY && slot==1);
    assert(HelixContentStorage_AdmitAt(&s,0,2,other,pin,1,&slot)==HELIX_STORAGE_OK && slot==0);
    assert(HelixContentStorage_Complete(&s,1,1,1)==HELIX_STORAGE_OK);
    assert(HelixContentStorage_BindSave(&s,8)==HELIX_STORAGE_OK);
    assert(HelixContentStorage_Retire(&s,1,1,instance,pin,s.slots[1].receiptRevision,8,1)==HELIX_STORAGE_OK);
    assert(HelixContentStorage_AdmitAt(&s,1,3,newer,pin,1,&slot)==HELIX_STORAGE_OK && slot==1);
    assert(s.slots[0].serial==2 && HelixContentStorage_Validate(&s)==HELIX_STORAGE_OK);
}


static void ShaVectors(void)
{
    const u32 sizes[]={0,3,55,56,63,64,65,136,447,448,511,512};
    u8 input[512],digest[32],*million;u32 i,j;
    for(i=0;i<512;i++) input[i]=(u8)i;
    for(i=0;i<sizeof(sizes)/sizeof(sizes[0]);i++) {
        HelixContentStorage_Sha256(input,sizes[i],digest);
        printf("sha%u=",sizes[i]);for(j=0;j<32;j++) printf("%02x",digest[j]);puts("");
    }
    HelixContentStorage_Sha256((const u8 *)"abc",3,digest);
    printf("abc=");for(j=0;j<32;j++)printf("%02x",digest[j]);puts("");
    million=malloc(1000000);assert(million);memset(million,'a',1000000);
    HelixContentStorage_Sha256(million,1000000,digest);free(million);
    printf("million=");for(j=0;j<32;j++)printf("%02x",digest[j]);puts("");
}
static void ArchiveChain(void)
{
    const u8 expected[16]={0xd5,0x77,0x5b,0xd0,0xe9,0xda,0x29,0xfa,0xf2,0xa0,0xc1,0xe1,0x9a,0xd9,0x46,0x2c};
    struct HelixContentCheckpoint cp;struct HelixContentStorage s,before,first;
    u8 id[16],previous[16]={0},head[16];u32 slot,receipt;
    memset(id,'s',16);memset(&cp,0,sizeof(cp));memset(cp.instanceId,'i',16);memset(cp.contentHash,'p',32);
    cp.serial=1;cp.programRevision=2;cp.checkpoint=6;cp.status=2;cp.pendingEffect=255;
    cp.committedEffects[0]=28;cp.receiptRevision=11;cp.outcome=1;
    HelixContentStorage_ArchiveHead(id,previous,1,&cp,head);assert(!memcmp(head,expected,16));
    Initialize(&s);slot=Admit(&s);assert(!HelixContentStorage_Complete(&s,slot,1,1));
    receipt=s.slots[slot].receiptRevision;assert(!HelixContentStorage_BindSave(&s,8));before=s;
    HelixContentStorage_OperationHead(s.storeId,s.archiveHead,1,HELIX_ARCHIVE_RETIRE,&s.slots[slot],head);
    assert(HelixContentStorage_Retire(&s,slot,1,instance,pin,receipt,8,0)==HELIX_STORAGE_INVALID);
    assert(!memcmp(&s,&before,sizeof(s)));
    assert(!HelixContentStorage_Retire(&s,slot,1,instance,pin,receipt,8,1));
    assert(s.archiveCount==1 && !memcmp(s.archiveHead,head,16));first=s;
    assert(HelixContentStorage_Retire(&s,slot,1,instance,pin,receipt,8,1)==HELIX_STORAGE_STALE);
    assert(!memcmp(&s,&first,sizeof(s)));
    s=before;assert(!s.archiveCount); /* Ordinary rollback selects the old anchor. */
    assert(!HelixContentStorage_Retire(&s,slot,1,instance,pin,receipt,8,1));assert(!memcmp(&s,&first,sizeof(s)));
    assert(!HelixContentStorage_Admit(&s,2,instance,pin,1,&slot));assert(!HelixContentStorage_Complete(&s,slot,2,2));
    assert(!HelixContentStorage_BindSave(&s,9));receipt=s.slots[slot].receiptRevision;
    HelixContentStorage_OperationHead(s.storeId,s.archiveHead,2,HELIX_ARCHIVE_RETIRE,&s.slots[slot],head);
    assert(!HelixContentStorage_Retire(&s,slot,2,instance,pin,receipt,9,1));
    assert(s.archiveCount==2 && !memcmp(s.archiveHead,head,16) && memcmp(s.archiveHead,first.archiveHead,16));
    s.archiveCount=s.mutationRevision;s.crc=HelixContentStorage_Crc(&s);assert(HelixContentStorage_Validate(&s)==HELIX_STORAGE_INVALID);
}
static void V2Upgrade(void)
{
    struct HelixContentStorage s,before,invalid;u32 slot,i;
    Initialize(&s);slot=Admit(&s);
    assert(!HelixContentStorage_StageEffect(&s,slot,1,3,11,22));
    s.nextSerial=8; /* Previously retired v2 serials stay explicitly unaccounted. */
    s.crc=HelixContentStorage_Crc(&s);
    assert(!HelixContentStorage_BindSave(&s,8));s.version=2;s.crc=HelixContentStorage_Crc(&s);before=s;
    assert(HelixContentStorage_Validate(&s)==HELIX_STORAGE_INVALID && !HelixContentStorage_ValidateReadable(&s));
    assert(HelixContentStorage_CommitEffect(&s,slot,1,3,11,22,Effect,&slot)==HELIX_STORAGE_INVALID);
    assert(!memcmp(&s,&before,sizeof(s)));
    for(i=0;i<256;i++) {invalid=before;((u8 *)&invalid)[i]^=1;assert(HelixContentStorage_UpgradeV2(&invalid)==HELIX_STORAGE_INVALID);}
    invalid=before;invalid.archiveHead[0]=1;invalid.crc=HelixContentStorage_Crc(&invalid);
    assert(HelixContentStorage_UpgradeV2(&invalid)==HELIX_STORAGE_INVALID);
    invalid=before;invalid.version=6;invalid.crc=HelixContentStorage_Crc(&invalid);
    assert(HelixContentStorage_UpgradeV2(&invalid)==HELIX_STORAGE_INVALID);
    invalid=before;invalid.mutationRevision=0xfffffffeu;invalid.crc=HelixContentStorage_Crc(&invalid);
    assert(HelixContentStorage_UpgradeV2(&invalid)==HELIX_STORAGE_EXHAUSTED && invalid.version==2);
    assert(!HelixContentStorage_UpgradeV2(&s));assert(s.version==5 && s.mutationRevision==before.mutationRevision+2);
    before.slots[slot].pendingEffect=255;before.slots[slot].pendingBinding=before.slots[slot].pendingToken=0;
    before.slots[slot].receiptRevision=before.mutationRevision+2;
    assert(!memcmp(s.slots,before.slots,sizeof(s.slots)) && s.nextSerial==8 && !s.archiveCount);
    assert(s.savedGeneration==8 && s.savedMutationRevision==before.savedMutationRevision);
    before=s;assert(HelixContentStorage_UpgradeV2(&s)==HELIX_STORAGE_ALREADY && !memcmp(&s,&before,sizeof(s)));
    assert(HelixContentStorage_CancelPending(&s)==HELIX_STORAGE_ALREADY);assert(s.slots[slot].pendingEffect==255);
    assert(!s.slots[slot].pendingBinding && !s.slots[slot].pendingToken);
    assert(s.slots[slot].checkpoint==before.slots[slot].checkpoint && !memcmp(s.slots[slot].contentHash,before.slots[slot].contentHash,32));
}

int main(int argc, char **argv)
{
    static void (*cases[])(void) = {Migrate, Corruption, Admission, Effects, Depleted, Crash, Retirement, Exhaustion, Campaign, ExactSlot, ShaVectors, ArchiveChain, V2Upgrade};
    assert(argc == 2);
    assert(sizeof(struct HelixContentStorage) == 256);
    assert(sizeof(struct HelixContentCheckpoint) == 96);
    assert(offsetof(struct HelixContentStorage, slots) == 64);
    cases[atoi(argv[1])]();
    puts("storage case passed");
    return 0;
}
