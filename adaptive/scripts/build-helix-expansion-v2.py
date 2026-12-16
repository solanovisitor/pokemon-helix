"""Build tactical training as an explicit, immutable extension of expansion08."""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
import hack_common

spec = importlib.util.spec_from_file_location('expansion_v1_build', ROOT / 'scripts/build-helix-expansion.py')
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)

PREDECESSOR = ROOT / 'artifacts/helix-expansion/candidate-08'
OVERLAYS = ('jev/r5/native', 'expansion/r5/native')


def integrate_training(game: Path, profile: dict) -> None:
    """Only this reviewed adapter may construct the new temporary profile."""
    expected = {'id': 6, 'name': 'BRISA', 'species': 1580,
                'personality': 1213740038, 'ot_id': 1213741123,
                'stats': [42, 36, 38, 65, 50, 40], 'types': [12, 1],
                'moves': [55, 98, 189, 182],
                'art_reuse': 'helix_founder_two'}
    if json.dumps(profile, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError('Training profile differs from the reviewed constructor')
    for folder in OVERLAYS:
        for source in sorted((ROOT / folder).iterdir()):
            target = {'.c': 'src', '.h': 'include', '.inc': 'data/scripts'}.get(source.suffix)
            if target:
                shutil.copyfile(source, game / target / source.name)
    lines = ['#ifndef GUARD_HELIX_TRAINING_DATA_H', '#define GUARD_HELIX_TRAINING_DATA_H',
             'struct HelixTrainingProfile {u16 species;u32 personality,otId;u8 stats[6],types[2];u16 moves[4];u8 name[11];};',
             'static const struct HelixTrainingProfile sHelixTrainingProfile = {' +
             f'{profile["species"]},{profile["personality"]}u,{profile["ot_id"]}u,' +
             '{' + ','.join(map(str, profile['stats'])) + '},' +
             '{' + ','.join(map(str, profile['types'])) + '},' +
             '{' + ','.join(map(str, profile['moves'])) + '},_("BRISA")};', '#endif']
    (game / 'include/helix_training_data.h').write_text('\n'.join(lines) + '\n')
    replace = legacy.support.replace_once
    genesis = game / 'src/helix_genesis.c'
    replace(genesis, '#include "helix_content_expansion.h"',
            '#include "helix_content_expansion.h"\n#include "helix_tactical_training.h"')
    replace(genesis, 'HelixExpansionBaseStat(mon, stat, fallback);',
            'HelixTrainingBaseStat(mon, stat, HelixExpansionBaseStat(mon, stat, fallback));')
    replace(genesis, '    HelixExpansionApplyTypes(mon, battle);',
            '    HelixExpansionApplyTypes(mon, battle);\n    HelixTrainingApplyTypes(mon, battle);')
    replace(game / 'data/maps/HelixLaboratory/scripts.inc', 'goto HelixContentExpansion_EventScript_Offer',
            'goto HelixTraining_EventScript_Offer')
    with (game / 'data/specials.inc').open('a') as stream:
        stream.write('\n\tdef_special ShowHelixTrainingMenu\n\tdef_special BufferHelixTrainingText\n')
    with (game / 'data/event_scripts.s').open('a') as stream:
        stream.write('\n\t.include "data/scripts/helix_tactical_training.inc"\n')


def main() -> None:
    from game_agents.expansion_pipeline_v2 import ExpansionManifest, Capabilities, load_catalog, validate_manifest, verify_adapter_pins
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--capabilities', type=Path, required=True)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cache-from', type=Path, default=PREDECESSOR)
    args = parser.parse_args()
    manifest = ExpansionManifest.read(args.manifest)
    caps = Capabilities.read(args.capabilities)
    validation = validate_manifest(manifest, caps, load_catalog(args.catalog))
    legacy.verify_adapter_pins(validation)
    verify_adapter_pins(validation)
    output = args.output.resolve()
    start = time.monotonic()
    base = legacy.prepare(output)
    legacy.integrate(output / 'game', True, validation['content_definitions'])
    definition = json.loads((ROOT / 'data/expansions/brisa-strategy-v2.json').read_bytes())
    integrate_training(output / 'game', definition['opponent'])
    result = legacy.compile_build(output, base, args.cache_from.resolve())
    from game_agents.expansion_budget_v2 import resource_inventory
    inventory = resource_inventory(output / 'build')
    baseline = json.loads((PREDECESSOR / 'capacity.json').read_bytes())
    if inventory['save_layout_identity']['sha256'] != baseline['save_layout_identity']['sha256']:
        raise ValueError('Training changed the native save layout')
    for key in ('save_block_1', 'save_block_2', 'save_block_3', 'flags_offset', 'vars_offset', 'storage', 'universal_lifetime_capacity'):
        if inventory['save'][key] != baseline['save'][key]:
            raise ValueError('Training changed save capacity: ' + key)
    # Revalidate the complete closure after compilation, not only the new files.
    after = validate_manifest(manifest, caps, load_catalog(args.catalog))
    if after != validation:
        raise ValueError('Inputs changed while the build was running')
    legacy.verify_adapter_pins(after)
    verify_adapter_pins(after)
    resources = {}
    for name in ('rom_bytes', 'ewram_bytes', 'iwram_bytes', 'saveblock3_bytes'):
        entry = inventory['resources'].get('save_block_3_bytes' if name == 'saveblock3_bytes' else name)
        resources[name] = entry['used'] if isinstance(entry, dict) else entry
    resources['saveblock3_bytes'] = inventory['save']['save_block_3']
    offset = result['symbols']['gHelixExpansionContentDigest'] - 0x08000000
    compiled = (output / 'build/pokeemerald.gba').read_bytes()[offset:offset + 32]
    if compiled.hex() != legacy.contract_digest(validation['content_definitions']):
        raise ValueError('Compiled installed-definition commitment differs')
    result['tactical_training'] = {'version': 1, 'knowledge_policy': 3, 'profile_id': 6,
        'persistent_bytes': 0, 'predecessor_rom_sha256': '5bf74dad19d9ff42a768cbbd80f3af5f4dc02e7e41fabb3785bc9d9ee693eb4d'}
    hack_common.write_json(output / 'build/build.json', result)
    hack_common.write_json(output / 'capacity.json', inventory)
    receipt = {'schema_version': 1, 'adapter_version': 2, 'status': 'built', 'expansion_id': manifest.expansion_id,
        'manifest_sha256': manifest.sha256, 'capabilities_sha256': validation['capabilities_sha256'],
        'rom': {'path': 'build/pokeemerald.gba', 'sha256': result['rom_sha256']},
        'elf': {'path': 'build/pokeemerald.elf', 'sha256': result['elf_sha256']},
        'resources': resources, 'content_definitions': validation['content_definitions'],
        'seconds': round(time.monotonic() - start, 3), 'live_measured': False,
        'product_status': 'candidate_not_accepted',
        'catalog_descriptor': {'rom_offset': offset, 'size': 32, 'sha256': sha256(compiled).hexdigest()},
        'predecessor_build': manifest.predecessor_build.model_dump(mode='json')}
    hack_common.write_json(output / 'build.json', receipt)
    print(output / 'build.json')


if __name__ == '__main__':
    main()
