#include "global.h"
#include "fonts.h"
#include "helix_preferences.h"
#include "helix_trainer_card_locale.h"
#include "constants/characters.h"

static const u8 sBadgesPt[] = _("MEDALHAS");
static const u8 sTitlePt[] = _("TREINADOR");

static u32 PixelOffset(u32 x, u32 y)
{
    return ((y / 8) * 16 + x / 8) * 32 + (y % 8) * 4 + (x % 8) / 2;
}

static u32 ReadPixel(const u8 *tiles, u32 x, u32 y)
{
    return (tiles[PixelOffset(x, y)] >> ((x & 1) * 4)) & 15;
}

static void WritePixel(u8 *tiles, u32 x, u32 y, u32 ink)
{
    u32 offset = PixelOffset(x, y);
    u32 shift = (x & 1) * 4;
    tiles[offset] = (tiles[offset] & ~(15 << shift)) | (ink << shift);
}

static u32 LabelWidth(const u8 *text)
{
    u32 width = 0;
    while (*text != EOS)
        width += gFontSmallLatinGlyphWidths[*text++];
    return width;
}

static void DrawLabel(u8 *tiles, const u8 *text, u32 left, u32 top, u32 foreground, u32 shadow)
{
    for (; *text != EOS; text++)
    {
        const u16 *glyph = gFontSmallLatinGlyphs + *text * 32;
        u32 advance = gFontSmallLatinGlyphWidths[*text];
        u32 x, y;
        for (y = 4; y <= 11; y++)
            for (x = 0; x < advance; x++)
            {
                u32 tile = (y / 8) * 2 + x / 8;
                u32 ink = (glyph[tile * 8 + y % 8] >> (14 - 2 * (x % 8))) & 3;
                if (ink == 1 || (ink == 2 && shadow != 0))
                    WritePixel(tiles, left + x, top + y - 4, ink == 1 ? foreground : shadow);
            }
        left += advance;
    }
}

void HelixTrainerCardLocale_Apply(u8 *tiles, u32 size)
{
    u32 x, y;
    u32 titleWidth = LabelWidth(sTitlePt);

    // The caller supplies the decompressed, local Hoenn card's RAM buffer.
    // ROM art, FRLG/link cards, badge numbers, stars and frame tiles stay intact.
    if (tiles == NULL || size < 128 * 80 / 2 || gSaveBlock3Ptr == NULL
        || HelixPreferences_LoadLanguage() != 1
        || LabelWidth(sBadgesPt) > 46 || titleWidth > 86)
        return;
    // Row zero contains the original green fill/gradient, without badge ink.
    for (x = 48; x < 96; x++)
        for (y = 1; y < 8; y++)
            if (ReadPixel(tiles, x, y) == 1)
                WritePixel(tiles, x, y, ReadPixel(tiles, x, 0));
    // Only the old black title and its shadow are removed, within its blue fill.
    // The shared left/right edge tiles (139/155) are deliberately excluded.
    for (y = 67; y <= 76; y++)
        for (x = 0; x < 88; x++)
            if (ReadPixel(tiles, x, y) == 15 || ReadPixel(tiles, x, y) == 8)
                WritePixel(tiles, x, y, 13);
    DrawLabel(tiles, sBadgesPt, 49, 1, 1, 0);
    DrawLabel(tiles, sTitlePt, (88 - titleWidth) / 2, 68, 15, 8);
}
