"""Pure-stdlib binding and bounds checks for generated native title sprite patches."""
from hashlib import sha256
import json
from pathlib import Path
import struct

TITLE = Path('assets/helix/generated-title-motion/v1')
BINARY = Path('game/graphics/helix_title_sprite_frames/frames.8bpp')
HEADER = Path('game/src/data/helix_title_sprite_frames.h')
SOURCE_NAMES = ('cleanplate.png', 'dna-sheet.png', 'pokemon-sheet.png')
REGIONS = ((13, 7, 4, 5), (14, 13, 4, 4))
PROTECTED = ((94, 96, 114, 125), (0, 0, 240, 56))
FRAME_COUNT, FRAME_TICKS = 32, 8
FRAME_BYTES = sum(w * h * 64 for x, y, w, h in REGIONS)
SYMBOLS = ('gHelixTitleSpriteFrames', 'gHelixTitleSpriteDescriptor', 'gHelixTitleSpriteRegions')
FILES = (BINARY, HEADER, *(TITLE / name for name in SOURCE_NAMES),
         *(TITLE / name for name in ('source-provenance.json', 'generation-prompts.md', 'contact.png', 'pokemon-contact.png', 'preview.gif', 'native-frame-00.png')))


def protected(x, y):
    return any(left <= x < right and top <= y < bottom for left, top, right, bottom in PROTECTED)


def require(condition, reason):
    if not condition: raise ValueError(reason)


def decode_original(root):
    graphics = Path(root) / 'game/graphics/helix_generated_title'
    tiles, mapped, palette = [(graphics / n).read_bytes() for n in ('night.8bpp', 'night.bin', 'night.gbapal')]
    tilemap = struct.unpack('<1024H', mapped)
    frame = bytes(tiles[tilemap[y // 8 * 32 + x // 8] * 64 + y % 8 * 8 + x % 8]
                  for y in range(160) for x in range(240))
    return frame, palette


def decode_frames(blob, original):
    require(len(blob) == FRAME_COUNT * FRAME_BYTES, 'unexpected sprite binary length')
    frames = []
    for frame in range(FRAME_COUNT):
        canvas = bytearray(original); offset = frame * FRAME_BYTES
        for tx, ty, width, height in REGIONS:
            for dy in range(height):
                for dx in range(width):
                    for py in range(8):
                        start = ((ty + dy) * 8 + py) * 240 + (tx + dx) * 8
                        canvas[start:start + 8] = blob[offset:offset + 8]; offset += 8
        require(offset == (frame + 1) * FRAME_BYTES, 'patch tile packing differs')
        frames.append(bytes(canvas))
    return frames


def verify_assets(root, original_root=None):
    root = Path(root); original_root = Path(original_root) if original_root else root
    report_path = root / TITLE / 'conversion.json'
    report = json.loads(report_path.read_bytes())
    require(report['schema_version'] == 1 and report['generator_tool'] == 'image_gen', 'sprite provenance schema differs')
    require(report['regions_tiles'] == [list(r) for r in REGIONS]
            and report['protected_rectangles_pixels'] == [list(r) for r in PROTECTED]
            and (report['frame_count'], report['frame_ticks'], report['frame_bytes']) == (FRAME_COUNT, FRAME_TICKS, FRAME_BYTES)
            and report['cycle_hardware_frames'] == 256, 'sprite format differs')
    require(all(x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= 30 and y + h <= 20 for x, y, w, h in REGIONS), 'sprite patch exceeds title tiles')
    require(report['pokemon_phase_durations'] == [12, 4, 4, 4, 1, 1, 2, 4] and report['dna_phase'] == '(combined_frame // 2) % 8', 'sprite timing differs')
    require(set(report['files']) == {str(p) for p in FILES}, 'sprite file inventory differs')
    for path, digest in report['files'].items():
        require(sha256((root / path).read_bytes()).hexdigest() == digest, 'sprite asset changed: ' + path)
    require(str(BINARY) in report['files'] and str(HEADER) in report['files'] and
            all(str(TITLE / n) in report['files'] for n in SOURCE_NAMES), 'sprite file inventory incomplete')
    for path, digest in report['base_assets'].items():
        require(sha256((original_root / path).read_bytes()).hexdigest() == digest, 'base title changed: ' + path)
    old_report = json.loads((original_root / 'assets/helix/generated-title/conversion.json').read_bytes())
    require(report['base_source_sha256'] == old_report['source_sha256'] and report['base_conversion_sha256'] == sha256((original_root / 'assets/helix/generated-title/conversion.json').read_bytes()).hexdigest(), 'base title binding differs')
    provenance = json.loads((root / TITLE / 'source-provenance.json').read_bytes())
    require(provenance['generation_prompts']['path'] == str(TITLE / 'generation-prompts.md') and provenance['generation_prompts']['sha256'] == sha256((root / TITLE / 'generation-prompts.md').read_bytes()).hexdigest(), 'exact generation prompts differ')
    for name in SOURCE_NAMES:
        require(provenance['sources'][name]['sha256'] == sha256((root / TITLE / name).read_bytes()).hexdigest(), 'generated source provenance differs')
    binary = (root / BINARY).read_bytes()
    require(len(binary) == FRAME_COUNT * FRAME_BYTES and max(binary) < 224, 'sprite payload exceeds tile or palette budget')
    original, palette = decode_original(original_root)
    frames = decode_frames(binary, original)
    require(len(set(frames)) >= 16, 'sprite sequence lacks distinct animation frames')
    for frame in frames:
        require(all(frame[y * 240 + x] == original[y * 240 + x] for y in range(160) for x in range(240)
                    if protected(x, y) or not any(tx * 8 <= x < (tx + w) * 8 and ty * 8 <= y < (ty + h) * 8 for tx, ty, w, h in REGIONS)), 'protected title pixel changed')
    return {**report, 'conversion_sha256': sha256(report_path.read_bytes()).hexdigest(),
            'binary_sha256': sha256(binary).hexdigest(), 'protected_pixels': 'byte-identical to original title'}


def verify_compiled(root, symbols, rom):
    if not any(name in symbols for name in SYMBOLS): return None
    require(all(name in symbols for name in SYMBOLS), 'incomplete title sprite symbols')
    report = verify_assets(root)
    payloads = ((Path(root) / BINARY).read_bytes(),
                struct.pack('<5I', 1, FRAME_COUNT, FRAME_TICKS, FRAME_BYTES, len(REGIONS)),
                bytes(n for region in REGIONS for n in region))
    for name, expected in zip(SYMBOLS, payloads):
        offset = symbols[name] - 0x08000000
        require(offset >= 0 and rom[offset:offset + len(expected)] == expected, 'compiled sprite payload differs: ' + name)
    return {'conversion_sha256': report['conversion_sha256'], 'binary_sha256': report['binary_sha256'],
            'source_sha256': {n: report['files'][str(TITLE / n)] for n in SOURCE_NAMES},
            'compiled_byte_identity': 'passed', 'cycle_hardware_frames': 256,
            'native_visual_review': 'required separately; conversion and compilation are insufficient'}
