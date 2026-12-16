#include "global.h"
#include "fonts.h"
#include "helix_preferences.h"
#include "helix_summary_locale.h"
#include "constants/characters.h"

// These tile runs contain only Summary headings. Their palette indices 2/6
// are letters/shadows; 7 is the bar fill. Other colors (including edges) stay.
struct SummaryLabel
{
    u16 tile;
    u8 tiles;
    u8 inset;
    const u8 *text;
};

static const struct SummaryLabel sLabelsPt[] = {
    {128, 9, 2, COMPOUND_STRING("PERFIL")},
    {144, 9, 2, COMPOUND_STRING("HABIL.")},
    {153, 7, 2, COMPOUND_STRING("FITAS")},
    {169, 7, 10, COMPOUND_STRING("ATRIB.")},
    {176, 9, 2, COMPOUND_STRING("ESTADO")},
    {192, 9, 2, COMPOUND_STRING("GOLPES")},
    {202, 6, 2, COMPOUND_STRING("EFEITO")},
    {208, 10, 2, COMPOUND_STRING("DETALHES")},
    {224, 9, 2, COMPOUND_STRING("TREINADOR")},
};

static u32 PixelOffset(u32 x, u32 y)
{
    return (x / 8) * 32 + y * 4 + (x % 8) / 2;
}

static void WritePixel(u8 *tiles, u32 x, u32 y, u32 color)
{
    u32 offset = PixelOffset(x, y);
    u32 shift = (x & 1) * 4;
    tiles[offset] = (tiles[offset] & ~(15 << shift)) | (color << shift);
}

static void DrawLabel(u8 *tiles, const struct SummaryLabel *label)
{
    const u8 *letter;
    u32 x, y, pen = label->inset, width = 0;

    for (letter = label->text; *letter != EOS; letter++)
        width += gFontSmallLatinGlyphWidths[*letter];
    if (label->tiles > 10 || width + pen > label->tiles * 8 - 2)
        return;
    for (y = 0; y < 8; y++)
        for (x = 0; x < label->tiles * 8; x++)
        {
            u32 ink = (tiles[PixelOffset(x, y)] >> ((x & 1) * 4)) & 15;
            if (ink == 2 || ink == 6)
                WritePixel(tiles, x, y, 7);
        }
    for (letter = label->text; *letter != EOS; letter++)
    {
        const u16 *glyph = gFontSmallLatinGlyphs + *letter * 32;
        u32 advance = gFontSmallLatinGlyphWidths[*letter];
        // These uppercase words/dots fit the retained font's rows 4..11.
        for (y = 4; y <= 11; y++)
            for (x = 0; x < advance; x++)
            {
                u32 tile = (y / 8) * 2 + x / 8;
                u32 ink = (glyph[tile * 8 + y % 8] >> (14 - 2 * (x % 8))) & 3;
                if (ink == 1 || ink == 2)
                    WritePixel(tiles, pen + x, y - 4, ink == 1 ? 2 : 6);
            }
        pen += advance;
    }
}

void HelixSummaryLocale_Apply(void)
{
    u16 scratch[10 * 32 / sizeof(u16)];
    u32 i;

    if (gSaveBlock3Ptr == NULL || HelixPreferences_LoadLanguage() != 1)
        return;
    // Called only after Summary's original BG graphics DMA has completed.
    // Its three page backgrounds all use character base 2. Never byte-write VRAM.
    for (i = 0; i < ARRAY_COUNT(sLabelsPt); i++)
    {
        const struct SummaryLabel *label = &sLabelsPt[i];
        u8 *destination = (u8 *)BG_CHAR_ADDR(2) + label->tile * 32;
        CpuCopy16(destination, scratch, label->tiles * 32);
        DrawLabel((u8 *)scratch, label);
        CpuCopy16(scratch, destination, label->tiles * 32);
    }
}
