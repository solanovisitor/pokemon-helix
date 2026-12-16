#include "global.h"
#include "fonts.h"
#include "helix_font.h"
#include "helix_preferences.h"
#include "helix_type_locale.h"
#include "sprite.h"
#include "constants/characters.h"
#include "constants/contest.h"
#include "constants/pokemon.h"

#define TYPE_FRAME_BYTES 0x100
#define TYPE_FRAME_TILES 8
#define TYPE_LABEL_FRAMES (NUMBER_OF_MON_TYPES + CONTEST_CATEGORIES_COUNT)

// Full names that exceed this 30-pixel interior use Portuguese abbreviations.
// These are UI labels only: type identities, palettes and combat stay unchanged.
static const u8 *const sTypeLabelsPt[TYPE_LABEL_FRAMES] = {
    [TYPE_NORMAL] = COMPOUND_STRING("NORMAL"),
    [TYPE_FIGHTING] = COMPOUND_STRING("LUTA"),
    [TYPE_FLYING] = COMPOUND_STRING("VOADOR"),
    [TYPE_POISON] = COMPOUND_STRING("VENENO"),
    [TYPE_GROUND] = COMPOUND_STRING("TERRA"),
    [TYPE_ROCK] = COMPOUND_STRING("PEDRA"),
    [TYPE_BUG] = COMPOUND_STRING("INSETO"),
    [TYPE_GHOST] = COMPOUND_STRING("FANT."),
    [TYPE_STEEL] = COMPOUND_STRING("AÇO"),
    [TYPE_FIRE] = COMPOUND_STRING("FOGO"),
    [TYPE_WATER] = COMPOUND_STRING("ÁGUA"),
    [TYPE_GRASS] = COMPOUND_STRING("PLANTA"),
    [TYPE_ELECTRIC] = COMPOUND_STRING("ELÉTR."),
    [TYPE_PSYCHIC] = COMPOUND_STRING("PSÍQ."),
    [TYPE_ICE] = COMPOUND_STRING("GELO"),
    [TYPE_DRAGON] = COMPOUND_STRING("DRAGÃO"),
    [TYPE_DARK] = COMPOUND_STRING("SOMBRIO"),
    [TYPE_FAIRY] = COMPOUND_STRING("FADA"),
    [TYPE_STELLAR] = COMPOUND_STRING("ESTELAR"),
    [NUMBER_OF_MON_TYPES + CONTEST_CATEGORY_COOL] = COMPOUND_STRING("LEGAL"),
    [NUMBER_OF_MON_TYPES + CONTEST_CATEGORY_BEAUTY] = COMPOUND_STRING("BELO"),
    [NUMBER_OF_MON_TYPES + CONTEST_CATEGORY_CUTE] = COMPOUND_STRING("FOFO"),
    [NUMBER_OF_MON_TYPES + CONTEST_CATEGORY_SMART] = COMPOUND_STRING("ESPERTO"),
    [NUMBER_OF_MON_TYPES + CONTEST_CATEGORY_TOUGH] = COMPOUND_STRING("FORTE"),
};

static u32 PixelOffset(u32 x, u32 y)
{
    return ((y / 8) * 4 + x / 8) * 32 + (y % 8) * 4 + (x % 8) / 2;
}

static u8 ReadPixel(const u8 *frame, u32 x, u32 y)
{
    return (frame[PixelOffset(x, y)] >> ((x & 1) * 4)) & 15;
}

static void WritePixel(u8 *frame, u32 x, u32 y, u32 color)
{
    u32 offset = PixelOffset(x, y);
    u32 shift = (x & 1) * 4;
    frame[offset] = (frame[offset] & ~(15 << shift)) | (color << shift);
}

static void DrawLabel(u8 *frame, const u8 *label)
{
    u16 glyphScratch[32];
    const u8 *letter;
    u32 width = 0, x, y, pen;
    u8 background = ReadPixel(frame, 0, 3);

    for (letter = label; *letter != EOS; letter++)
        width += gFontSmallNarrowerLatinGlyphWidths[HelixLatinBaseGlyph(*letter)];
    if (width > 28)
        return;
    // Clear the old letters only. The frame and its original type color remain.
    for (y = 2; y <= 13; y++)
        for (x = 1; x <= 30; x++)
            WritePixel(frame, x, y, background);
    pen = (32 - width) / 2;
    for (letter = label; *letter != EOS; letter++)
    {
        const u16 *glyph = HelixLatinGlyph(gFontSmallNarrowerLatinGlyphs, *letter, glyphScratch);
        u32 advance = gFontSmallNarrowerLatinGlyphWidths[HelixLatinBaseGlyph(*letter)];
        // In this retained font, capital/accent ink fits source rows 1..12.
        for (y = 1; y <= 12; y++)
            for (x = 0; x < advance; x++)
            {
                u32 tile = (y / 8) * 2 + x / 8;
                u32 ink = (glyph[tile * 8 + y % 8] >> (14 - 2 * (x % 8))) & 3;
                if (ink == 1 || ink == 2)
                    WritePixel(frame, pen + x, y + 1, ink == 1 ? 15 : 14);
            }
        pen += advance;
    }
}

void HelixTypeLocale_Apply(u16 tag)
{
    u16 frameScratch[TYPE_FRAME_BYTES / sizeof(u16)];
    u16 tileStart;
    u32 i;
    u8 *tiles;

    if (gSaveBlock3Ptr == NULL || HelixPreferences_LoadLanguage() != 1)
        return;
    tileStart = GetSpriteTileStartByTag(tag);
    if (tileStart == TAG_NONE
        || tileStart > OBJ_VRAM0_SIZE / 32 - TYPE_LABEL_FRAMES * TYPE_FRAME_TILES)
        return;
    tiles = (u8 *)OBJ_VRAM0 + tileStart * 32;
    for (i = 0; i < ARRAY_COUNT(sTypeLabelsPt); i++)
    {
        if (sTypeLabelsPt[i] == NULL)
            continue;
        // VRAM forbids byte writes. Edit aligned RAM, then copy halfwords.
        CpuCopy16(tiles + i * TYPE_FRAME_BYTES, frameScratch, TYPE_FRAME_BYTES);
        DrawLabel((u8 *)frameScratch, sTypeLabelsPt[i]);
        CpuCopy16(frameScratch, tiles + i * TYPE_FRAME_BYTES, TYPE_FRAME_BYTES);
    }
}
