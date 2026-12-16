#include "global.h"
#include <stdint.h>
#include "helix_locale.h"
#include "helix_opening_locale.h"
#include "helix_ui_locale.h"
#include "helix_preferences.h"

const u8 *HelixLocalizeText(const u8 *text)
{
    uintptr_t address = (uintptr_t)text;
    const u8 *localized;

    // Restrict substitution to authored ROM strings. Nicknames, player names,
    // model replies, and already expanded RAM messages retain their exact data.
    if (text == NULL || address < 0x08000000 || address >= 0x0A000000
        || gSaveBlock3Ptr == NULL || HelixPreferences_LoadLanguage() != 1)
        return text;
    localized = HelixOpening_LocalizeText(text);
    if (localized != text)
        return localized;
    return HelixUiLocalize(text);
}
