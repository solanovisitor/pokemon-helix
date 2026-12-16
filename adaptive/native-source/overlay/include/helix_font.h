#ifndef GUARD_HELIX_FONT_H
#define GUARD_HELIX_FONT_H

// Only the four previously unused Latin Portuguese-tilde slots are remapped.
u16 HelixLatinBaseGlyph(u16 glyphId);
const u16 *HelixLatinGlyph(const u16 *font, u16 glyphId, u16 scratch[32]);

#endif // GUARD_HELIX_FONT_H
