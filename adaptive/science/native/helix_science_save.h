#ifndef GUARD_HELIX_SCIENCE_SAVE_H
#define GUARD_HELIX_SCIENCE_SAVE_H

#include "gba/types.h"

// Append-only StudyProgress ABI. Catalog editions are immutable, nonzero IDs.
#define HELIX_SCIENCE_SAVE_MAGIC 0x31534348 // HCS1, little endian
#define HELIX_SCIENCE_SAVE_SCHEMA 1
#define HELIX_SCIENCE_SAVE_BYTES 64
#define HELIX_SCIENCE_SAVE_OFFSET 1484
#define HELIX_SCIENCE_CASE_COUNT 6
#define HELIX_SCIENCE_SITE_COUNT 2

#define HELIX_SCIENCE_EMPTY 0
#define HELIX_SCIENCE_OK 1
#define HELIX_SCIENCE_UNKNOWN 2
#define HELIX_SCIENCE_CORRUPT 3
#define HELIX_SCIENCE_EDITION_MISMATCH 4
#define HELIX_SCIENCE_BAD_ARGUMENT 5

#define HELIX_SCIENCE_CHOICE_SPECIES 1
#define HELIX_SCIENCE_CHOICE_GENUS 2
#define HELIX_SCIENCE_CHOICE_INSUFFICIENT 3

#define HELIX_SCIENCE_CANCEL 0
#define HELIX_SCIENCE_VISIT 1
#define HELIX_SCIENCE_HYPOTHESIS 2
#define HELIX_SCIENCE_EVIDENCE 3
#define HELIX_SCIENCE_CONCLUDE 4
#define HELIX_SCIENCE_EXHIBITION 5

#define HELIX_SCIENCE_STAGE_UNSEEN 0
#define HELIX_SCIENCE_STAGE_SEEN 1
#define HELIX_SCIENCE_STAGE_HYPOTHESIS 2
#define HELIX_SCIENCE_STAGE_EVIDENCE 3
#define HELIX_SCIENCE_STAGE_CONCLUDED 4
#define HELIX_SCIENCE_STAGE_INVALID 255

struct HelixScienceProgress
{
    u32 magic;                     // 0
    u16 schema;                    // 4
    u16 catalogEdition;            // 6
    u32 crc;                       // 8: IEEE CRC32 of all 64 bytes; this word zero.
    u8 seenMask;                   // 12: only bits 0..5 are admitted.
    u8 evidenceMask;               // 13: subset of seen, with initial hypothesis.
    u8 completedMask;              // 14: subset of evidence, with conclusion.
    u8 exhibitionLocation;         // 15: 0 absent, 1/2 installed site.
    u8 hypotheses[HELIX_SCIENCE_CASE_COUNT];  // 16: initial choices, frozen at evidence.
    u8 conclusions[HELIX_SCIENCE_CASE_COUNT]; // 22: independently revisable choices.
    u16 completionReceipts[HELIX_SCIENCE_CASE_COUNT]; // 28: unique order 1..count.
    u16 exhibitionReceipt;         // 40: increments on a real change; never wraps.
    u8 exhibitionCard;             // 42: 0 absent, otherwise completed case index + 1.
    u8 reserved[21];               // 43: zero; no hidden migration or expansion.
};

// No IO, globals, item/Pokemon effects or automatic reset of unknown records.
// A null CRC input returns zero; Inspect distinguishes it from an empty record.
u32 HelixScienceSaveCrc(const struct HelixScienceProgress *record);
u8 HelixScienceSaveInspect(const struct HelixScienceProgress *record, u16 edition);
u8 HelixScienceSaveStage(const struct HelixScienceProgress *record, u16 edition, u8 caseIndex);

// Explicit edition-1 -> edition-2 projection, for a caller-owned RAM draft only.
// Accepts only the state reachable in V20 (case 0 concluded, no exhibition).
// Reading callers copy first. The native authority commits only after confirmation.
bool8 HelixScienceSaveUpgrade(struct HelixScienceProgress *record);

// Explicit commits only; previews belong in RAM. TRUE includes an unchanged retry.
// Invalid input/state returns FALSE and preserves every byte. CANCEL is always a
// no-op for a nonnull record and nonzero edition, even if the record is unknown.
// VISIT alone initializes a zero legacy record. Cases are zero-based [0, 5].
// Choice: 1..3 for HYPOTHESIS/CONCLUDE, site 1..2 for EXHIBITION, zero otherwise.
// The caller separately validates package evidence, location and companion before
// physical installation. This function records a choice; it grants no reward.
bool8 HelixScienceSaveApply(struct HelixScienceProgress *record, u16 edition,
                           u8 action, u8 caseIndex, u8 choice);

#endif
