#ifndef GUARD_HELIX_POKEDEX_LOCALE_H
#define GUARD_HELIX_POKEDEX_LOCALE_H

const u8 *HelixPokedexLocale_Text(const u8 *text);
void HelixPokedexLocale_ApplyBg(const void *asset, u8 *tiles, u32 size);
void HelixPokedexLocale_ApplySprites(u16 tag);

#endif
