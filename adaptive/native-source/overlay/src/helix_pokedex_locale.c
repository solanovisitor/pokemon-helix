#include "global.h"
#include "fonts.h"
#include "graphics.h"
#include "sprite.h"
#include "helix_preferences.h"
#include "helix_pokedex_locale.h"
#include "constants/characters.h"

struct DexText { const u8 *en; const u8 *pt; };
static const struct DexText sTextPt[] = {
    {COMPOUND_STRING("POKéDEX registration completed."), COMPOUND_STRING("Registro na POKéDEX concluído.")},
    {COMPOUND_STRING("HT"), COMPOUND_STRING("ALT")},
    {COMPOUND_STRING("WT"), COMPOUND_STRING("PESO")},
    {COMPOUND_STRING("CRY OF"), COMPOUND_STRING("SOM DE")},
    {COMPOUND_STRING("SIZE COMPARED TO "), COMPOUND_STRING("PORTE EM RELAÇÃO A ")},
    {COMPOUND_STRING("Searching…\nPlease wait."), COMPOUND_STRING("Buscando…\nAguarde.")},
    {COMPOUND_STRING("Search completed."), COMPOUND_STRING("Busca concluída.")},
    {COMPOUND_STRING("No matching POKéMON were found."), COMPOUND_STRING("Nenhum POKéMON encontrado.")},
    {COMPOUND_STRING("Search for POKéMON based on\nselected parameters."), COMPOUND_STRING("Busque POKéMON com os\nfiltros escolhidos.")},
    {COMPOUND_STRING("Switch POKéDEX listings."), COMPOUND_STRING("Mude a ordem da POKéDEX.")},
    {COMPOUND_STRING("Return to the POKéDEX."), COMPOUND_STRING("Volte à POKéDEX.")},
    {COMPOUND_STRING("Select the POKéDEX mode."), COMPOUND_STRING("Escolha a versão da POKéDEX.")},
    {COMPOUND_STRING("Select the POKéDEX listing mode."), COMPOUND_STRING("Escolha a ordem da lista.")},
    {COMPOUND_STRING("List by the first letter in the name.\nSpotted POKéMON only."), COMPOUND_STRING("Filtre pela primeira letra do nome.\nSó POKéMON já vistos.")},
    {COMPOUND_STRING("List by body color.\nSpotted POKéMON only."), COMPOUND_STRING("Filtre pela cor do corpo.\nSó POKéMON já vistos.")},
    {COMPOUND_STRING("List by type.\nOwned POKéMON only."), COMPOUND_STRING("Filtre pelo tipo.\nSó POKéMON já obtidos.")},
    {COMPOUND_STRING("Execute search/switch."), COMPOUND_STRING("Confirme a busca ou a ordem.")},
    {COMPOUND_STRING("DON'T SPECIFY."), COMPOUND_STRING("SEM FILTRO")},
    {COMPOUND_STRING("NONE"), COMPOUND_STRING("NENHUM")},
    {COMPOUND_STRING("HOENN region's POKéDEX"), COMPOUND_STRING("POKéDEX da região de HOENN")},
    {COMPOUND_STRING("National edition POKéDEX"), COMPOUND_STRING("Edição nacional da POKéDEX")},
    {COMPOUND_STRING("HOENN DEX"), COMPOUND_STRING("DEX HOENN")},
    {COMPOUND_STRING("NATIONAL DEX"), COMPOUND_STRING("DEX NACIONAL")},
    {COMPOUND_STRING("POKéMON are listed according to their\nnumber."), COMPOUND_STRING("Liste os POKéMON pelo número.")},
    {COMPOUND_STRING("Spotted and owned POKéMON are listed\nalphabetically."), COMPOUND_STRING("Liste os POKéMON já vistos\nem ordem alfabética.")},
    {COMPOUND_STRING("Owned POKéMON are listed from the\nheaviest to the lightest."), COMPOUND_STRING("Liste os POKéMON já obtidos: do\nmais pesado ao mais leve.")},
    {COMPOUND_STRING("Owned POKéMON are listed from the\nlightest to the heaviest."), COMPOUND_STRING("Liste os POKéMON já obtidos: do\nmais leve ao mais pesado.")},
    {COMPOUND_STRING("Owned POKéMON are listed from the\ntallest to the smallest."), COMPOUND_STRING("Liste os POKéMON já obtidos: do\nmais alto ao mais baixo.")},
    {COMPOUND_STRING("Owned POKéMON are listed from the\nsmallest to the tallest."), COMPOUND_STRING("Liste os POKéMON já obtidos: do\nmais baixo ao mais alto.")},
    {COMPOUND_STRING("NUMERICAL MODE"), COMPOUND_STRING("NÚMERO")},
    {COMPOUND_STRING("A TO Z MODE"), COMPOUND_STRING("A A Z")},
    {COMPOUND_STRING("HEAVIEST MODE"), COMPOUND_STRING("MAIS PESADO")},
    {COMPOUND_STRING("LIGHTEST MODE"), COMPOUND_STRING("MAIS LEVE")},
    {COMPOUND_STRING("TALLEST MODE"), COMPOUND_STRING("MAIS ALTO")},
    {COMPOUND_STRING("SMALLEST MODE"), COMPOUND_STRING("MAIS BAIXO")},
    {COMPOUND_STRING("RED"), COMPOUND_STRING("VERMELHO")},
    {COMPOUND_STRING("BLUE"), COMPOUND_STRING("AZUL")},
    {COMPOUND_STRING("YELLOW"), COMPOUND_STRING("AMARELO")},
    {COMPOUND_STRING("GREEN"), COMPOUND_STRING("VERDE")},
    {COMPOUND_STRING("BLACK"), COMPOUND_STRING("PRETO")},
    {COMPOUND_STRING("BROWN"), COMPOUND_STRING("MARROM")},
    {COMPOUND_STRING("PURPLE"), COMPOUND_STRING("ROXO")},
    {COMPOUND_STRING("GRAY"), COMPOUND_STRING("CINZA")},
    {COMPOUND_STRING("WHITE"), COMPOUND_STRING("BRANCO")},
    {COMPOUND_STRING("PINK"), COMPOUND_STRING("ROSA")},
    {COMPOUND_STRING("None"), COMPOUND_STRING("Nenhum")},
    {COMPOUND_STRING("Normal"), COMPOUND_STRING("Normal")},
    {COMPOUND_STRING("Fighting"), COMPOUND_STRING("Lutador")},
    {COMPOUND_STRING("Flying"), COMPOUND_STRING("Voador")},
    {COMPOUND_STRING("Poison"), COMPOUND_STRING("Venenoso")},
    {COMPOUND_STRING("Ground"), COMPOUND_STRING("Terra")},
    {COMPOUND_STRING("Rock"), COMPOUND_STRING("Pedra")},
    {COMPOUND_STRING("Bug"), COMPOUND_STRING("Inseto")},
    {COMPOUND_STRING("Ghost"), COMPOUND_STRING("Fantasma")},
    {COMPOUND_STRING("Steel"), COMPOUND_STRING("Aço")},
    {COMPOUND_STRING("Fire"), COMPOUND_STRING("Fogo")},
    {COMPOUND_STRING("Water"), COMPOUND_STRING("Água")},
    {COMPOUND_STRING("Grass"), COMPOUND_STRING("Planta")},
    {COMPOUND_STRING("Electric"), COMPOUND_STRING("Elétrico")},
    {COMPOUND_STRING("Psychic"), COMPOUND_STRING("Psíquico")},
    {COMPOUND_STRING("Ice"), COMPOUND_STRING("Gelo")},
    {COMPOUND_STRING("Dragon"), COMPOUND_STRING("Dragão")},
    {COMPOUND_STRING("Dark"), COMPOUND_STRING("Sombrio")},
    {COMPOUND_STRING("Fairy"), COMPOUND_STRING("Fada")},
};

static bool32 IsPortuguese(void)
{
    return gSaveBlock3Ptr != NULL && HelixPreferences_LoadLanguage() == 1;
}

const u8 *HelixPokedexLocale_Text(const u8 *text)
{
    u32 i, j;
    if (text == NULL || !IsPortuguese())
        return text;
    for (i = 0; i < ARRAY_COUNT(sTextPt); i++)
    {
        for (j = 0; text[j] == sTextPt[i].en[j]; j++)
            if (text[j] == EOS)
                return sTextPt[i].pt;
    }
    return text;
}

// Coordinates refer to the unchanged source tile sheet, not a screen map.
// Only each label's existing ink/shadow colors are cleared; edges stay intact.
struct DexLabel
{
    u8 x, y, width, height, ink, shadow, fill;
    const u8 *text;
};
static const struct DexLabel sMenuPt[] = {
    {16, 16, 24, 16, 15, 13, 12, COMPOUND_STRING("MAPA")},
    {48, 16, 40, 16, 15, 13, 12, COMPOUND_STRING("SOM")},
    {88, 16, 40, 16, 15, 13, 12, COMPOUND_STRING("PORTE")},
    {16, 32, 40, 16, 9, 5, 7, COMPOUND_STRING("SAIR")},
    {64, 32, 40, 16, 15, 2, 11, COMPOUND_STRING("SAIR")},
    {0, 48, 72, 16, 9, 5, 13, COMPOUND_STRING("VOLTAR LISTA")},
    {0, 64, 72, 16, 9, 5, 13, COMPOUND_STRING("TOPO")},
    {0, 80, 72, 16, 9, 5, 13, COMPOUND_STRING("FIM")},
    {0, 96, 88, 16, 9, 5, 13, COMPOUND_STRING("VOLTAR DEX")},
    {0, 112, 88, 16, 9, 5, 13, COMPOUND_STRING("FECHAR DEX")},
};
static const struct DexLabel sSearchPt[] = {
    {4, 16, 32, 16, 4, 11, 10, COMPOUND_STRING("MODO")},
    {44, 16, 32, 16, 4, 11, 10, COMPOUND_STRING("ORDEM")},
    {84, 16, 32, 16, 4, 11, 10, COMPOUND_STRING("NOME")},
    {4, 32, 32, 16, 4, 11, 10, COMPOUND_STRING("COR")},
    {44, 32, 32, 16, 4, 11, 10, COMPOUND_STRING("TIPO")},
    {84, 32, 32, 16, 4, 9, 8, COMPOUND_STRING("SAIR")},
    {44, 48, 32, 16, 4, 9, 8, COMPOUND_STRING("TROCAR")},
    {84, 48, 32, 16, 4, 9, 8, COMPOUND_STRING("BUSCAR")},
};

static const struct { u16 tile; u8 stride, rows; struct DexLabel label; } sSpritePt[] = {
        {40, 32, 16, {0, 2, 32, 12, 1, 15, 0, COMPOUND_STRING("BUSCAR")}},
        {64, 64, 32, {5, 6, 54, 8, 1, 15, 0, COMPOUND_STRING("VISTOS")}},
        {96, 64, 32, {5, 6, 54, 8, 1, 15, 0, COMPOUND_STRING("OBTIDOS")}},
        {168, 32, 16, {0, 4, 32, 8, 1, 15, 0, COMPOUND_STRING("NAC.")}},
    };

static u32 PixelOffset(u32 stride, u32 x, u32 y)
{
    return ((y / 8) * (stride / 8) + x / 8) * 32 + (y % 8) * 4 + (x % 8) / 2;
}

static void WritePixel(u8 *tiles, u32 stride, u32 x, u32 y, u32 color)
{
    u32 offset = PixelOffset(stride, x, y), shift = (x & 1) * 4;
    tiles[offset] = (tiles[offset] & ~(15 << shift)) | (color << shift);
}

static void DrawLabel(u8 *tiles, u32 stride, const struct DexLabel *label)
{
    const u8 *letter;
    u32 x, y, width = 0, pen;
    for (letter = label->text; *letter != EOS; letter++)
        width += gFontSmallLatinGlyphWidths[*letter];
    if (width > label->width - 2 || label->height < 8)
        return;
    for (y = label->y; y < label->y + label->height; y++)
        for (x = label->x; x < label->x + label->width; x++)
        {
            u32 ink = (tiles[PixelOffset(stride, x, y)] >> ((x & 1) * 4)) & 15;
            if (ink == label->ink || ink == label->shadow)
                WritePixel(tiles, stride, x, y, label->fill);
        }
    pen = label->x + (label->width - width) / 2;
    for (letter = label->text; *letter != EOS; letter++)
    {
        const u16 *glyph = gFontSmallLatinGlyphs + *letter * 32;
        u32 advance = gFontSmallLatinGlyphWidths[*letter];
        // All graphic labels are uppercase words with complete ink in 4..11.
        for (y = 4; y <= 11; y++)
            for (x = 0; x < advance; x++)
            {
                u32 tile = (y / 8) * 2 + x / 8;
                u32 ink = (glyph[tile * 8 + y % 8] >> (14 - 2 * (x % 8))) & 3;
                if (ink == 1 || ink == 2)
                    WritePixel(tiles, stride, pen + x, label->y + (label->height - 8) / 2 + y - 4,
                               ink == 1 ? label->ink : label->shadow);
            }
        pen += advance;
    }
}

void HelixPokedexLocale_ApplyBg(const void *asset, u8 *tiles, u32 size)
{
    const struct DexLabel *labels;
    u32 count, i;
    if (tiles == NULL || !IsPortuguese())
        return;
    if (asset == gPokedexMenu_Gfx && size >= 256 * 32)
    {
        labels = sMenuPt;
        count = ARRAY_COUNT(sMenuPt);
    }
    else if (asset == gPokedexSearchMenu_Gfx && size >= 128 * 32)
    {
        labels = sSearchPt;
        count = ARRAY_COUNT(sSearchPt);
    }
    else
        return;
    for (i = 0; i < count; i++)
        DrawLabel(tiles, 128, &labels[i]);
}

void HelixPokedexLocale_ApplySprites(u16 tag)
{
    u16 scratch[64 * 32 / 2 / sizeof(u16)];
    u32 i, start, size;
    if (!IsPortuguese())
        return;
    start = GetSpriteTileStartByTag(tag);
    if (start == TAG_NONE || (start + 256) * 32 > OBJ_VRAM0_SIZE)
        return;
    for (i = 0; i < ARRAY_COUNT(sSpritePt); i++)
    {
        u8 *destination = (u8 *)OBJ_VRAM0 + (start + sSpritePt[i].tile) * 32;
        size = sSpritePt[i].stride * sSpritePt[i].rows / 2;
        CpuCopy16(destination, scratch, size);
        DrawLabel((u8 *)scratch, sSpritePt[i].stride, &sSpritePt[i].label);
        CpuCopy16(scratch, destination, size);
    }
}
