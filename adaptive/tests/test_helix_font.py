"""Real retained Latin assets through the bounded native tilde composer."""
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

from genetics.roster import decode_png

ROOT = Path(__file__).resolve().parents[1]
FONTS = {
    "Normal": "normal", "Small": "small", "Short": "short", "Narrow": "narrow",
    "SmallNarrow": "small_narrow", "Narrower": "narrower",
    "SmallNarrower": "small_narrower", "ShortNarrow": "short_narrow",
    "ShortNarrower": "short_narrower",
}
LETTERS = {0x0A: ("Ã", 0xBB, 0x14, 3), 0x18: ("ã", 0xD5, 0x29, 6),
           0x1F: ("Õ", 0xC9, 0x14, 3), 0x2F: ("õ", 0xE3, 0x29, 6)}


def apply_native_latin_width_remap(widths):
    """Read the actual native switch; old blank slots have misleading widths."""
    constants = {name: int(code, 16) for name, code in re.findall(
        r"^#define\s+(CHAR_\w+)\s+0x([0-9A-Fa-f]+)\b",
        (ROOT / "game/include/constants/characters.h").read_text(), re.M)}
    source = (ROOT / "game/src/helix_font.c").read_text()
    switch = source[source.index("u16 HelixLatinBaseGlyph"):source.index("const u16 *HelixLatinGlyph")]
    pairs = re.findall(r"case\s+(CHAR_\w+):\s*return\s+(CHAR_\w+);", switch)
    assert len(pairs) == 4
    for glyph, base in pairs:
        widths[constants[glyph]] = widths[constants[base]]
    return widths


def font_pixels(name):
    width, height, bits, color, _, rows = decode_png(
        (ROOT / "game/graphics/fonts" / ("latin_" + name + ".png")).read_bytes())
    assert (width, height, bits, color) == (256, 512, 8, 3)
    assert all(value <= 3 for row in rows for value in row)
    return rows


def glyph_pixels(rows, code):
    x, y = (code % 16) * 16, (code // 16) * 16
    return [row[x:x + 16] for row in rows[y:y + 16]]


def packed_font(rows):
    # Same four-tile geometry used by gbagfx's Latin converter. Exact bit order
    # is immaterial to row copying, but retain the native 2bpp row arrangement.
    result = []
    for code in range(512):
        glyph = glyph_pixels(rows, code)
        for tile in range(4):
            x, y = (tile & 1) * 8, (tile >> 1) * 8
            for row in glyph[y:y + 8]:
                result.append(sum(value << (14 - 2 * index)
                                  for index, value in enumerate(row[x:x + 8])))
    return result


class HelixPortugueseFontTests(unittest.TestCase):
    def test_four_latin_slots_were_blank_and_accents_do_not_overwrite_letter_bodies(self):
        charmap = (ROOT / "game/charmap.txt").read_text().split("@ Hiragana")[0]
        widths = (ROOT / "game/src/fonts.c").read_text()
        for name, asset in FONTS.items():
            rows = font_pixels(asset)
            table = [int(value) for value in re.findall(r"\d+", re.search(
                rf"gFont{name}LatinGlyphWidths\[\] = \{{(.*?)\}};", widths, re.S)[1])]
            for code, (letter, base, donor, count) in LETTERS.items():
                with self.subTest(font=name, letter=letter):
                    self.assertRegex(charmap, rf"'{letter}'\s*= {code:02X}")
                    self.assertFalse(any(pixel in (1, 2) for row in glyph_pixels(rows, code) for pixel in row))
                    original, accent = glyph_pixels(rows, base), glyph_pixels(rows, donor)
                    self.assertFalse(any(pixel in (1, 2) for row in original[:count] for pixel in row))
                    self.assertTrue(any(pixel == 1 for row in accent[:count] for pixel in row[:table[base]]))
                    # No foreground is cut off by using the base letter width.
                    self.assertFalse(any(pixel == 1 for row in accent[:count] for pixel in row[table[base]:]))
                    self.assertLessEqual(table[base], 6)

    def test_native_composer_under_ubsan_preserves_every_other_glyph_and_buffer_bounds(self):
        compiler = shutil.which("clang") or shutil.which("cc")
        self.assertIsNotNone(compiler, "a C compiler is required for the native font contract")
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "global.h"
#include "helix_font.h"
int main(int argc, char **argv) {
    uint16_t font[512 * 32], saved[512 * 32], storage[34];
    unsigned fontIndex, glyph, i;
    FILE *input = fopen(argv[1], "rb");
    FILE *output = fopen(argv[2], "wb");
    assert(argc == 3 && input && output);
    for (fontIndex = 0; fontIndex < 9; fontIndex++) {
        assert(fread(font, sizeof(font), 1, input) == 1);
        for (i = 0; i < 512 * 32; i++) saved[i] = font[i];
        for (glyph = 0; glyph < 512; glyph++) {
            const uint16_t *result;
            unsigned base = HelixLatinBaseGlyph(glyph);
            for (i = 0; i < 34; i++) storage[i] = 0xA55A;
            result = HelixLatinGlyph(font, glyph, storage + 1);
            assert(storage[0] == 0xA55A && storage[33] == 0xA55A);
            if (glyph != 0x0A && glyph != 0x18 && glyph != 0x1F && glyph != 0x2F) {
                assert(base == glyph && result == font + glyph * 32);
                for (i = 0; i < 34; i++) assert(storage[i] == 0xA55A);
            } else {
                assert(result == storage + 1);
                assert(fwrite(result, 32 * sizeof(uint16_t), 1, output) == 1);
            }
        }
        for (i = 0; i < 512 * 32; i++) assert(font[i] == saved[i]);
    }
    assert(fgetc(input) == EOF);
    fclose(input); fclose(output);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "global.h").write_text("#include <stdint.h>\ntypedef uint16_t u16;\ntypedef uint32_t u32;\n")
            (path / "main.c").write_text(harness)
            expected = []
            raw = bytearray()
            for asset in FONTS.values():
                font = packed_font(font_pixels(asset))
                raw.extend(struct.pack("<16384H", *font))
                for _, base, donor, count in LETTERS.values():
                    expected.extend(font[donor * 32:donor * 32 + count])
                    expected.extend(font[base * 32 + count:(base + 1) * 32])
            (path / "fonts.bin").write_bytes(raw)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
                "-fno-sanitize-recover=all", "-I", str(path), "-I", str(ROOT / "game/include"),
                str(ROOT / "game/src/helix_font.c"), str(path / "main.c"), "-o", str(path / "font-test")],
                check=True, capture_output=True, text=True)
            subprocess.run([str(path / "font-test"), str(path / "fonts.bin"), str(path / "composed.bin")],
                           check=True, capture_output=True, text=True)
            self.assertEqual((path / "composed.bin").read_bytes(), struct.pack("<1152H", *expected))

    def test_all_latin_render_and_width_paths_are_connected_without_japanese_remapping(self):
        source = (ROOT / "game/src/text.c").read_text()
        for name in FONTS:
            render = source.split(f"static void DecompressGlyph_{name}(u16 glyphId, bool32 isJapanese)\n{{", 1)[1].split("\n}\n", 1)[0]
            japanese, latin = render.split("\n    else\n", 1)
            self.assertNotIn("HelixLatin", japanese)
            self.assertIn(f"HelixLatinGlyph(gFont{name}LatinGlyphs, glyphId, portugueseGlyph)", latin)
            self.assertIn(f"gFont{name}LatinGlyphWidths[HelixLatinBaseGlyph(glyphId)]", latin)
            width = source.split(f"static u32 GetGlyphWidth_{name}(u16 glyphId, bool32 isJapanese)\n{{", 1)[1].split("\n}\n", 1)[0]
            self.assertIn(f"gFont{name}LatinGlyphWidths[HelixLatinBaseGlyph(glyphId)]", width)


if __name__ == "__main__":
    unittest.main()
