#!/usr/bin/env python3
"""Bounded host-only installed catalog demonstration; never reads player saves."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_agents.expansion_pipeline import (
    Capabilities, ExpansionManifest, InstalledCatalog, InstalledOpportunityStore,
    load_catalog, require, validate_manifest,
)
from game_agents.installed_director import POLICY, select_installed_opportunity
from genetics.adventure_package import publish
from genetics.primers import canonical


def demonstrate(before, after, output):
    """Two isolated demo worlds and logical time; no native offer/consent claim."""
    before.recheck(); after.recheck()
    old = {item.expansion_id: item.manifest_sha256 for item in before.definitions}
    new = {item.expansion_id: item.manifest_sha256 for item in after.definitions}
    require(old.items() <= new.items(), 'Later installed catalog rewrote a retained definition')
    added = sorted(new.keys()-old.keys())
    require(added, 'Demonstration requires an actual later installed content definition')
    content = sorted(old)[0]
    absent = 'helix:uninstalled:demo'
    require(absent not in new, 'Reserved negative-test content ID was installed')
    output = Path(output)
    require(not output.exists(), 'Use a new isolated directory for this bounded demonstration')
    output.mkdir(parents=True)
    started = time.monotonic()
    records, stores = [], []

    def rejected(name, phrase, action):
        try:
            action()
        except ValueError as error:
            require(phrase in str(error), 'Unexpected refusal for '+name+': '+str(error))
            records.append({'check': name, 'result': 'refused-as-required', 'reason': str(error)})
        else:
            raise ValueError('Expected refusal was accepted: '+name)

    try:
        one = InstalledOpportunityStore(output/'world-one.sqlite3', world_id='demo-world-one')
        two = InstalledOpportunityStore(output/'world-two.sqlite3', world_id='demo-world-two')
        stores.extend((one, two))
        first = one.offer(before, request_id='first', history_id='history', content_id=content, now=100, cooldown_seconds=10)
        require(one.offer(before, request_id='first', history_id='history', content_id=content, now=105) == first,
                'Same request replay changed its original offer')
        records.append({'check': 'offer-idempotence', 'result': 'passed', 'content_id': content})
        rejected('cooldown', 'cooldown', lambda: one.offer(before, request_id='too-soon', history_id='history',
            content_id=content, now=109))
        second = one.offer(before, request_id='expired-cooldown', history_id='history', content_id=content,
                           now=110, cooldown_seconds=10)
        pinned = one.start(request_id='expired-cooldown', adventure_id='host-reference')
        require(one.start(request_id='expired-cooldown', adventure_id='host-reference') == pinned,
                'Explicit host pin replay changed its definition')
        records.append({'check': 'pin-idempotence', 'result': 'passed'})
        rejected('active-pin-resume', 'original definition', lambda: one.offer(after, request_id='replacement',
            history_id='history', content_id=content, now=100000))
        rejected('request-definition-immutable', 'Immutable opportunity', lambda: one.offer(after, request_id='first',
            history_id='history', content_id=content, now=100001))
        rejected('uninstalled-content', 'absent from the compiled ROM', lambda: one.offer(after, request_id='absent',
            history_id='history', content_id=absent, now=100002))
        rejected('later-content-absent-from-earlier-rom', 'absent from the compiled ROM', lambda: one.offer(before,
            request_id='not-yet-installed', history_id='history', content_id=added[0], now=100003))
        later = one.offer(after, request_id='later-installed', history_id='another-history', content_id=added[0], now=100004)
        independent = two.offer(before, request_id='first', history_id='history', content_id=content, now=100, cooldown_seconds=10)
        require(independent['world_id'] != first['world_id'] and independent['offered_at'] == first['offered_at'],
                'Two world ledgers share offer history')
        require(one.adventure('host-reference') == pinned and pinned['catalog']['rom_sha256'] == before.rom_sha256,
                'Installing later catalog rewrote an existing host pin')
        records.append({'check': 'independent-worlds-and-retained-pin', 'result': 'passed'})
        offers = [first, second, later, independent]
        # Unlike the caller-selected gate checks above, the director receives no
        # content ID. Every selected ID comes from the byte-verified inventory.
        selected = []
        for index in range(len(new)):
            selection = select_installed_opportunity(two, after, request_id='selected-'+str(index),
                history_id='director-history', now=1000+index, cooldown_seconds=300)
            require(selection['status'] == 'offered', 'Director failed to select installed eligible content')
            selected.append(selection)
        require({item['offer']['content_id'] for item in selected} == set(new),
                'Director did not cover the installed inventory before repeating content')
        no_offer = select_installed_opportunity(two, after, request_id='none-during-cooldown',
            history_id='director-history', now=1000+len(new), cooldown_seconds=300)
        require(no_offer['status'] == 'none' and no_offer['offer'] is None,
                'Director offered content when every installed definition was cooling down')
        replay = select_installed_opportunity(two, after, request_id='selected-0',
            history_id='director-history', now=1000+len(new), cooldown_seconds=300)
        require(replay['status'] == 'replayed' and replay['offer'] == selected[0]['offer'],
                'Director replay changed its previous offer')
        after_cooldown = select_installed_opportunity(two, after, request_id='after-director-cooldown',
            history_id='director-history', now=1300, cooldown_seconds=300)
        require(after_cooldown['status'] == 'offered'
                and after_cooldown['offer']['content_id'] == selected[0]['offer']['content_id'],
                'Director did not select the oldest eligible offer at the cooldown boundary')
        offers.extend(item['offer'] for item in selected)
        offers.append(after_cooldown['offer'])
        records.append({'check': 'deterministic-installed-selection-cooldown-none-replay', 'result': 'passed',
                        'policy': POLICY, 'selected_content_ids': [item['offer']['content_id'] for item in selected]})
        require(all(item['authority'] == 'host_proposal_only' and item['runtime_action'] == 'none' for item in offers)
                and pinned['native_acceptance_observed'] is False and pinned['native_effect_observed'] is False,
                'Host proposal unexpectedly acquired native authority')
        counts = [{'world': store.world_id,
                   'offers': store.db.execute('SELECT COUNT(*) FROM installed_offers').fetchone()[0],
                   'pins': store.db.execute('SELECT COUNT(*) FROM installed_adventures').fetchone()[0]} for store in stores]
    finally:
        for store in stores:
            store.close()
    reopened = InstalledOpportunityStore(output/'world-one.sqlite3', world_id='demo-world-one')
    try:
        require(reopened.adventure('host-reference') == pinned, 'Host pin failed close/reopen persistence')
    finally:
        reopened.close()
    records.append({'check': 'host-ledger-close-reopen', 'result': 'passed'})
    result = {'schema_version': 1, 'status': 'passed-host-only-installed-selector',
        'before': before.model_dump(mode='json'), 'after': after.model_dump(mode='json'),
        'checks': records, 'ledgers': counts, 'offers': offers, 'retained_host_pin': pinned,
        'director_selection': {'policy': POLICY, 'selections': selected, 'none_during_cooldown': no_offer,
                               'replay': replay, 'after_cooldown': after_cooldown},
        'logical_clock': {'start': 100, 'cooldown_seconds': 10, 'purpose': 'host demonstration only'},
        'elapsed_ms': round((time.monotonic()-started)*1000, 3), 'provider_requests': 0, 'cost_microusd': 0,
        'native_effects': 0, 'native_acceptances': 0, 'player_saves_read_or_written': 0,
        'accepted': False, 'default_promoted': False, 'limits': {'worlds': 2, 'offers': 4+len(new)+1, 'pins': 1},
        'boundary': 'Actual installed ROM descriptors with isolated host proposals; no native director gameplay or consent telemetry.'}
    publish(output/'report.json', canonical(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('before-manifest', 'after-manifest', 'capabilities', 'catalog', 'before-candidate', 'after-candidate', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    require(args.output.resolve().is_relative_to(ROOT), 'Retain host demo inside the workspace')
    capabilities = Capabilities.read(args.capabilities)
    catalog = load_catalog(args.catalog)
    installed = []
    for manifest_path, candidate in ((args.before_manifest, args.before_candidate), (args.after_manifest, args.after_candidate)):
        manifest = ExpansionManifest.read(manifest_path)
        validation = validate_manifest(manifest, capabilities, catalog)
        installed.append(InstalledCatalog.read_build(candidate/'build.json', manifest, validation))
    result = demonstrate(*installed, args.output)
    print(json.dumps({'status': result['status'], 'report': str(args.output/'report.json'), 'ledgers': result['ledgers'],
        'roms': [item.rom_sha256 for item in installed], 'native_effects': 0}, indent=2))


if __name__ == '__main__':
    main()
