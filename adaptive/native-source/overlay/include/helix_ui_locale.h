#ifndef GUARD_HELIX_UI_LOCALE_H
#define GUARD_HELIX_UI_LOCALE_H

// Pure lookup. The caller owns saved-language and ROM-pointer gating.
const u8 *HelixUiLocalize(const u8 *text);

#endif
