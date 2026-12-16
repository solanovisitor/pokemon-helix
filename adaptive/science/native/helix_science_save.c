#include "helix_science_save.h"
#include <stddef.h>
#include <string.h>

_Static_assert(sizeof(struct HelixScienceProgress) == HELIX_SCIENCE_SAVE_BYTES, "StudyProgress size");
_Static_assert(_Alignof(struct HelixScienceProgress) == 4, "StudyProgress alignment");
_Static_assert(offsetof(struct HelixScienceProgress, crc) == 8, "StudyProgress CRC offset");
_Static_assert(offsetof(struct HelixScienceProgress, hypotheses) == 16, "StudyProgress hypothesis offset");
_Static_assert(offsetof(struct HelixScienceProgress, conclusions) == 22, "StudyProgress conclusion offset");
_Static_assert(offsetof(struct HelixScienceProgress, completionReceipts) == 28, "StudyProgress receipts offset");
_Static_assert(offsetof(struct HelixScienceProgress, exhibitionReceipt) == 40, "StudyProgress exhibit receipt offset");
_Static_assert(offsetof(struct HelixScienceProgress, reserved) == 43, "StudyProgress reserved offset");

u32 HelixScienceSaveCrc(const struct HelixScienceProgress *record)
{
    const u8 *bytes = (const u8 *)record;
    u32 crc = 0xFFFFFFFF, i, bit;
    if (record == NULL)
        return 0;
    for (i = 0; i < sizeof(*record); i++)
    {
        crc ^= (i >= 8 && i < 12) ? 0 : bytes[i];
        for (bit = 0; bit < 8; bit++)
            crc = (crc >> 1) ^ ((crc & 1) ? 0xEDB88320 : 0);
    }
    return ~crc;
}

static bool8 ValidChoice(u8 choice)
{
    return choice >= HELIX_SCIENCE_CHOICE_SPECIES && choice <= HELIX_SCIENCE_CHOICE_INSUFFICIENT;
}

bool8 HelixScienceSaveUpgrade(struct HelixScienceProgress *record)
{
    if (HelixScienceSaveInspect(record, 1) != HELIX_SCIENCE_OK
        || record->seenMask != 1 || record->evidenceMask != 1
        || record->completedMask != 1 || record->exhibitionLocation
        || record->exhibitionReceipt || record->exhibitionCard)
        return FALSE;
    // Inspect guarantees all unvisited slots are zero and the sole receipt is 1.
    record->catalogEdition = 2;
    record->crc = HelixScienceSaveCrc(record);
    return TRUE;
}

static u8 CompletedCount(const struct HelixScienceProgress *record)
{
    u8 i, count = 0;
    for (i = 0; i < HELIX_SCIENCE_CASE_COUNT; i++)
        if (record->completedMask & (1 << i))
            count++;
    return count;
}

u8 HelixScienceSaveInspect(const struct HelixScienceProgress *record, u16 edition)
{
    const u8 *bytes = (const u8 *)record;
    u32 i, j, nonzero = 0;
    u8 count;
    if (record == NULL || edition == 0)
        return HELIX_SCIENCE_BAD_ARGUMENT;
    for (i = 0; i < sizeof(*record); i++)
        nonzero |= bytes[i];
    if (!nonzero)
        return HELIX_SCIENCE_EMPTY;
    if (record->magic != HELIX_SCIENCE_SAVE_MAGIC || record->schema != HELIX_SCIENCE_SAVE_SCHEMA)
        return HELIX_SCIENCE_UNKNOWN;
    if (record->crc != HelixScienceSaveCrc(record) || record->catalogEdition == 0
        || (record->seenMask & ~0x3F) || record->seenMask == 0
        || (record->evidenceMask & ~record->seenMask)
        || (record->completedMask & ~record->evidenceMask))
        return HELIX_SCIENCE_CORRUPT;
    for (i = 0; i < sizeof(record->reserved); i++)
        if (record->reserved[i])
            return HELIX_SCIENCE_CORRUPT;
    count = CompletedCount(record);
    for (i = 0; i < HELIX_SCIENCE_CASE_COUNT; i++)
    {
        u8 mask = 1 << i;
        if (record->hypotheses[i] && (!(record->seenMask & mask) || !ValidChoice(record->hypotheses[i])))
            return HELIX_SCIENCE_CORRUPT;
        if ((record->evidenceMask & mask) && !record->hypotheses[i])
            return HELIX_SCIENCE_CORRUPT;
        if (record->completedMask & mask)
        {
            if (!ValidChoice(record->conclusions[i]) || !record->completionReceipts[i]
                || record->completionReceipts[i] > count)
                return HELIX_SCIENCE_CORRUPT;
            for (j = 0; j < i; j++)
                if (record->completionReceipts[i] == record->completionReceipts[j])
                    return HELIX_SCIENCE_CORRUPT;
        }
        else if (record->conclusions[i] || record->completionReceipts[i])
            return HELIX_SCIENCE_CORRUPT;
    }
    if (record->exhibitionLocation == 0)
    {
        if (record->exhibitionCard || record->exhibitionReceipt)
            return HELIX_SCIENCE_CORRUPT;
    }
    else if (record->exhibitionLocation > HELIX_SCIENCE_SITE_COUNT
        || !record->exhibitionCard || record->exhibitionCard > HELIX_SCIENCE_CASE_COUNT
        || !(record->completedMask & (1 << (record->exhibitionCard - 1)))
        || !record->exhibitionReceipt)
        return HELIX_SCIENCE_CORRUPT;
    if (record->catalogEdition != edition)
        return HELIX_SCIENCE_EDITION_MISMATCH;
    return HELIX_SCIENCE_OK;
}

u8 HelixScienceSaveStage(const struct HelixScienceProgress *record, u16 edition, u8 caseIndex)
{
    u8 status = HelixScienceSaveInspect(record, edition), mask;
    if (caseIndex >= HELIX_SCIENCE_CASE_COUNT)
        return HELIX_SCIENCE_STAGE_INVALID;
    if (status == HELIX_SCIENCE_EMPTY)
        return HELIX_SCIENCE_STAGE_UNSEEN;
    if (status != HELIX_SCIENCE_OK)
        return HELIX_SCIENCE_STAGE_INVALID;
    mask = 1 << caseIndex;
    if (record->completedMask & mask)
        return HELIX_SCIENCE_STAGE_CONCLUDED;
    if (record->evidenceMask & mask)
        return HELIX_SCIENCE_STAGE_EVIDENCE;
    if (record->hypotheses[caseIndex])
        return HELIX_SCIENCE_STAGE_HYPOTHESIS;
    return (record->seenMask & mask) ? HELIX_SCIENCE_STAGE_SEEN : HELIX_SCIENCE_STAGE_UNSEEN;
}

bool8 HelixScienceSaveApply(struct HelixScienceProgress *record, u16 edition,
                           u8 action, u8 caseIndex, u8 choice)
{
    struct HelixScienceProgress next;
    u8 status, mask;
    if (record == NULL || edition == 0)
        return FALSE;
    if (action == HELIX_SCIENCE_CANCEL)
        return TRUE;
    if (caseIndex >= HELIX_SCIENCE_CASE_COUNT)
        return FALSE;
    status = HelixScienceSaveInspect(record, edition);
    if (status != HELIX_SCIENCE_OK && !(status == HELIX_SCIENCE_EMPTY && action == HELIX_SCIENCE_VISIT))
        return FALSE;
    next = *record;
    if (status == HELIX_SCIENCE_EMPTY)
    {
        next.magic = HELIX_SCIENCE_SAVE_MAGIC;
        next.schema = HELIX_SCIENCE_SAVE_SCHEMA;
        next.catalogEdition = edition;
    }
    mask = 1 << caseIndex;
    switch (action)
    {
    case HELIX_SCIENCE_VISIT:
        if (choice != 0)
            return FALSE;
        next.seenMask |= mask;
        break;
    case HELIX_SCIENCE_HYPOTHESIS:
        if (!(next.seenMask & mask) || !ValidChoice(choice)
            || ((next.evidenceMask & mask) && next.hypotheses[caseIndex] != choice))
            return FALSE;
        next.hypotheses[caseIndex] = choice;
        break;
    case HELIX_SCIENCE_EVIDENCE:
        if (choice != 0 || !next.hypotheses[caseIndex])
            return FALSE;
        next.evidenceMask |= mask;
        break;
    case HELIX_SCIENCE_CONCLUDE:
        if (!(next.evidenceMask & mask) || !ValidChoice(choice))
            return FALSE;
        if (!(next.completedMask & mask))
            next.completionReceipts[caseIndex] = CompletedCount(&next) + 1;
        next.completedMask |= mask;
        next.conclusions[caseIndex] = choice;
        break;
    case HELIX_SCIENCE_EXHIBITION:
        if (!(next.completedMask & mask) || choice == 0 || choice > HELIX_SCIENCE_SITE_COUNT)
            return FALSE;
        if (next.exhibitionLocation == choice && next.exhibitionCard == caseIndex + 1)
            return TRUE;
        if (next.exhibitionReceipt == 0xFFFF)
            return FALSE;
        next.exhibitionLocation = choice;
        next.exhibitionCard = caseIndex + 1;
        next.exhibitionReceipt++;
        break;
    default:
        return FALSE;
    }
    next.crc = HelixScienceSaveCrc(&next);
    if (HelixScienceSaveInspect(&next, edition) != HELIX_SCIENCE_OK)
        return FALSE;
    *record = next;
    return TRUE;
}
