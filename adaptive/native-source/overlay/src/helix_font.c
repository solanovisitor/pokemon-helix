#include "global.h"
#include "helix_font.h"
#include "constants/characters.h"

u16 HelixLatinBaseGlyph(u16 glyphId)
{
    switch (glyphId)
    {
    case CHAR_A_TILDE: return CHAR_A;
    case CHAR_a_TILDE: return CHAR_a;
    case CHAR_O_TILDE: return CHAR_O;
    case CHAR_o_TILDE: return CHAR_o;
    default: return glyphId;
    }
}

const u16 *HelixLatinGlyph(const u16 *font, u16 glyphId, u16 scratch[32])
{
    u16 base = HelixLatinBaseGlyph(glyphId);
    u32 i, rows;
    const u16 *letter = font + 32 * base;
    const u16 *tilde;

    if (base == glyphId)
        return letter;

    // Each Latin glyph has four 8x8 tiles (32 u16 rows). All nine fonts
    // leave rows 0..2 above capitals and 0..5 above lowercase letters free.
    // Borrow only the matching N/n tilde, never any part of its letter body.
    // Existing PNGs, ordinary glyphs, Japanese glyphs and color lookup remain
    // unchanged. The caller uses the base letter's width and font height.
    rows = (base == CHAR_A || base == CHAR_O) ? 3 : 6;
    tilde = font + 32 * (rows == 3 ? CHAR_N_TILDE : CHAR_n_TILDE);
    for (i = 0; i < 32; i++)
        scratch[i] = letter[i];
    for (i = 0; i < rows; i++)
        scratch[i] = tilde[i];
    return scratch;
}
