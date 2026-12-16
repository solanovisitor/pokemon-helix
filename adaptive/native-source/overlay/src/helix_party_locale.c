#include "global.h"
#include "helix_party_locale.h"
#include "helix_preferences.h"

// Five-pixel lettering matches the retained party health bar's scale. P is
// the original P shape; V keeps its two-pixel stems and narrows at the bottom.
static const u8 sPvRows[2][5] = {
    {0x1F, 0x19, 0x1F, 0x18, 0x18},
    {0x1B, 0x1B, 0x1B, 0x0E, 0x04},
};

static void WritePixel(u8 *tiles, u32 x, u32 y, u32 ink)
{
    u32 offset = ((y / 8) * 8 + x / 8) * 32 + (y % 8) * 4 + (x % 8) / 2;
    u32 shift = (x & 1) * 4;
    tiles[offset] = (tiles[offset] & ~(15 << shift)) | (ink << shift);
}

static void DrawPv(u8 *tiles, u32 left, u32 top)
{
    u32 letter, x, y;
    for (letter = 0; letter < 2; letter++)
        for (y = 0; y < 5; y++)
            for (x = 0; x < 5; x++)
            {
                u32 ink = (sPvRows[letter][y] & (1 << (4 - x)))
                    ? (y < 2 ? 14 : 15) : 13;
                WritePixel(tiles, left + letter * 6 + x, top + y, ink);
            }
}

void HelixPartyLocale_Apply(u8 *tiles, u32 size)
{
    if (tiles == NULL || size < 62 * 32 || gSaveBlock3Ptr == NULL
        || HelixPreferences_LoadLanguage() != 1)
        return;
    // The same RAM graphics feed all wide and main party-window layouts.
    // Patch only their two lettering interiors, never frame or live bar fill.
    DrawPv(tiles, 35, 49); // tile pair 52/53, wide slots
    DrawPv(tiles, 27, 58); // tile pair 59/60, main slots
}
