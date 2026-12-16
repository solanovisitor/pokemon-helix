"""Build a display-only revision derived from candidate11 with exact v2 gates."""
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
CACHE = ROOT / 'artifacts/helix-expansion/candidate-12'
spec = importlib.util.spec_from_file_location('training_v2_build', ROOT / 'scripts/build-helix-expansion-v2.py')
training = importlib.util.module_from_spec(spec)
spec.loader.exec_module(training)


def main() -> None:
    from game_agents.expansion_pipeline_v4 import (ExpansionManifest, Capabilities, load_catalog, validate_manifest,
        verify_adapter_pins, verify_text_revision, source_derivation)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--capabilities', type=Path, required=True)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cache-from', type=Path, default=CACHE)
    args = parser.parse_args()
    manifest = ExpansionManifest.read(args.manifest)
    caps = Capabilities.read(args.capabilities)
    validation = validate_manifest(manifest, caps, load_catalog(args.catalog))
    legacy.verify_adapter_pins(validation)
    verify_adapter_pins(validation)
    revision = verify_text_revision(validation)
    derivation = source_derivation(validation)
    output = args.output.resolve()
    start = time.monotonic()
    base = legacy.prepare(output)
    legacy.integrate(output / 'game', True, validation['content_definitions'])
    definition = json.loads((ROOT / 'data/expansions/brisa-strategy-v2.json').read_bytes())
    training.integrate_training(output / 'game', definition['opponent'])
    for override in revision['overrides']:
        target = output / 'game' / override['target']
        if sha256(target.read_bytes()).hexdigest() != override['source']['sha256']:
            raise ValueError('Assembled source differs from declared candidate11 display input')
        shutil.copyfile(ROOT / override['replacement']['path'], target)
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
    if verify_text_revision(after) != revision or source_derivation(after) != derivation:
        raise ValueError('Display derivation changed during compilation')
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
    result.update(text_adapter_version=1, source_derivation=derivation)
    hack_common.write_json(output / 'build/build.json', result)
    hack_common.write_json(output / 'capacity.json', inventory)
    receipt = {'schema_version': 1, 'adapter_version': 2, 'text_adapter_version': 1,
        'source_derivation': derivation, 'status': 'built', 'expansion_id': manifest.expansion_id,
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
