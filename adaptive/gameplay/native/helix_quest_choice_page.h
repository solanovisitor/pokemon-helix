#ifndef HELIX_QUEST_CHOICE_PAGE_H
#define HELIX_QUEST_CHOICE_PAGE_H
#include <stdint.h>
#define HQC_PAGE_CHANGED (-3)
#define HQC_INVALID (-1)
#define HQC_CANCEL 127
struct HqcPage { uint8_t first, choices, previous, next, rows; };
/* Page navigation is presentation only. Returned real choices retain their
 * original local IDs; no node/receipt/effect is touched by these functions. */
int HqcPage(uint32_t count, uint32_t page, struct HqcPage *out);
int HqcSelect(uint32_t count, uint32_t page, int input, uint32_t *nextPage);
#endif
