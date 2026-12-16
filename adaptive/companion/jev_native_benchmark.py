"""Read-only paired-seed diagnostics for retained native-player-AI probes.

This verifies recorded engine evidence; it never invokes AI or an emulator.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import struct

from .jev_benchmark import evaluate_host_policies, load_verified_corpus
from .jev_evaluation import UTILITY_POLICY, assert_disjoint_corpora
from .jev_snapshot import decode_snapshot


def decode_probe(raw):
    if len(raw) != 124:
        raise ValueError('Native probe size')
    seq, magic, version, size, request, state, turn, status = struct.unpack_from('<IIHHIIHH', raw)
    legal, slot, target, action = raw[24:28]
    if (not seq or seq & 1 or struct.unpack_from('<I', raw, 120)[0] != seq
            or (magic, version, size, status) != (0x3141504a, 1, 124, 1)
            or not request or not 0 < legal < 16 or slot > 3 or not legal & (1 << slot) or target > 1):
        raise ValueError('Native probe publication or legal choice')
    flags = struct.unpack_from('<QQ', raw, 32)
    return dict(request=request, state_hash=state, turn=turn, legal_mask=legal, slot=slot,
                target=target, ai_action=action, limitations=struct.unpack_from('<I', raw, 28)[0],
                player_ai_flags=flags[0], opponent_ai_flags=flags[1],
                rng_before_hex=raw[48:80].hex(), rng_after_hex=raw[80:112].hex(),
                move=struct.unpack_from('<H', raw, 112)[0], should_switch=raw[114],
                scored_mask=raw[115], knowledge_fnv32=struct.unpack_from('<I', raw, 116)[0])


def verify_probes(directory, manifest, samples):
    directory = Path(directory)
    plan = json.loads((directory / 'native-ai-plan.json').read_bytes())
    baseline = json.loads((directory / 'native-player-ai-baseline.json').read_bytes())
    config = plan['config']
    if (plan['schema'] != 'jev-native-player-ai-plan-v1'
            or baseline['schema'] != 'jev-native-player-ai-baseline-v1'
            or plan['engine'] != manifest['engine'] or baseline['engine'] != manifest['engine']
            or baseline['context'] != manifest['context']
            or plan['snapshot_sha256'] != manifest['context']['snapshot_sha256']
            or sha256((directory / 'native-ai-probe.lua').read_bytes()).hexdigest() != plan['script_sha256']
            or baseline['not_a_same_knowledge_comparison'] is not True):
        raise ValueError('Native policy provenance mismatch')
    seeds = config['seeds']
    if (not 1 <= len(seeds) <= 256 or len(set(seeds)) != len(seeds)
            or set(seeds) != {s.seed for s in samples} or len(baseline['probes']) != len(seeds)
            or int((directory / 'native-ai-complete.txt').read_text()) != len(seeds)):
        raise ValueError('Native policy seeds incomplete or repeated')
    descriptor = struct.unpack_from('<16I', Path(manifest['rom']).read_bytes(), config['descriptor_address'] - 0x08000000)
    if list(descriptor) != config['descriptor'] or descriptor[:4] != (0x3141504a, 1, 124, 16):
        raise ValueError('Native probe ROM descriptor mismatch')
    source = decode_snapshot(bytes.fromhex(manifest['wire_hex']))
    audits = config['audit']
    names = ['gAiThinkingStruct', 'gAiLogicData', 'gAiBattleData', 'gBattleHistory', 'gAiPartyData',
             'gBattleStruct', 'gBattleMons', 'gChosenActionByBattler', 'gChosenMoveByBattler']
    if [a['name'] for a in audits] != names or sum(a['size'] for a in audits) > 16384:
        raise ValueError('Native knowledge audit layout mismatch')
    if [a['size'] for a in audits[:7]] != list(descriptor[4:11]):
        raise ValueError('Native knowledge sizes differ from ROM descriptor')
    verified = []
    for index, seed in enumerate(seeds, 1):
        path = directory / f'native-ai-{index:04d}.json'
        record = json.loads(path.read_bytes())
        probe = decode_probe(bytes.fromhex(record['view_hex']))
        if (record['seed'] != seed or record['request'] != index or probe['request'] != index
                or record['pristine_restored'] is not True
                or probe['state_hash'] != config['native_state_hash'] or probe['state_hash'] != source['state_hash']
                or probe['turn'] != source['turn'] or probe['legal_mask'] != source['legal_mask']
                or probe['move'] != source['battlers'][0]['moves'][probe['slot']]):
            raise ValueError('Native probe source/restore binding mismatch')
        before = bytes.fromhex((directory / f'native-ai-{index:04d}-before.hex').read_text().strip())
        after = bytes.fromhex((directory / f'native-ai-{index:04d}-after.hex').read_text().strip())
        if len(before) != sum(a['size'] for a in audits) or len(before) != len(after):
            raise ValueError('Native knowledge buffer truncated')
        knowledge = 2166136261
        for byte in before[:sum(a['size'] for a in audits[:5])]:
            knowledge = ((knowledge ^ byte) * 16777619) & 0xffffffff
        if knowledge != probe['knowledge_fnv32']:
            raise ValueError('Native private knowledge hash mismatch')
        evidence = path.read_bytes() + before + after + (directory / f'screenshots/native-ai-{index:04d}.png').read_bytes()
        row = {**probe, 'seed': seed, 'action_id': f'move:{probe["slot"]}',
               'before_sha256': sha256(before).hexdigest(), 'after_sha256': sha256(after).hexdigest(),
               'evidence_sha256': sha256(evidence).hexdigest(), 'pristine_restored': True}
        actual_samples = [s.model_dump() for s in samples if s.seed == seed and s.action_id == row['action_id']]
        if baseline['probes'][index - 1] != {**row, 'conditional_samples': actual_samples}:
            raise ValueError('Native summary differs from original probe/evidence/turns')
        offset = 0
        changed = {}
        for audit in audits:
            end = offset + audit['size']
            changed[audit['name']] = sum(a != b for a, b in zip(before[offset:end], after[offset:end]))
            offset = end
        verified.append({**row, 'changed_bytes_by_buffer': changed})
    return verified


def compare_conditions(samples, choices):
    """Keep each opposing action separate; seed-varying native choices are paired."""
    if not samples:
        raise ValueError('Samples required')
    first = samples[0]
    seeds = sorted({s.seed for s in samples})
    actions = first.context.legal_action_ids
    opponents = sorted({s.opponent_action_id for s in samples})
    table = {(s.action_id, s.opponent_action_id, s.seed): s for s in samples}
    if (len(table) != len(samples) or len(table) != len(actions) * len(opponents) * len(seeds)
            or any(s.engine != first.engine or s.context != first.context for s in samples)
            or any(set(rows) != set(seeds) or not set(rows.values()) <= set(actions) for rows in choices.values())):
        raise ValueError('Complete paired legal-action evidence required')
    result = []
    for opponent in opponents:
        action_means = {a: sum(table[a, opponent, seed].utility for seed in seeds) / len(seeds) for a in actions}
        best = max(action_means.values())
        policies = {}
        for name, decisions in choices.items():
            selected = [table[decisions[seed], opponent, seed] for seed in seeds]
            mean = sum(s.utility for s in selected) / len(selected)
            policies[name] = {
                'sample_count': len(selected), 'choices_by_seed': {str(seed): decisions[seed] for seed in seeds},
                'mean_utility': mean,
                'outcome_counts': dict(Counter(s.outcome for s in selected)),
                'mean_hp_lost': {side: sum(getattr(s, f'{side}_hp_before') - getattr(s, f'{side}_hp_after') for s in selected) / len(selected)
                                 for side in ('self', 'opponent')},
                # May be negative for a seed-varying policy. Do not clamp or
                # call this expected regret against an optimal adaptive policy.
                'signed_gap_to_best_fixed_action_sample_mean': best - mean,
                'mean_hindsight_seed_oracle_regret': sum(max(table[a, opponent, s.seed].utility for a in actions) - s.utility for s in selected) / len(selected),
                'evidence_sha256': [s.evidence_sha256 for s in selected],
            }
        native = policies['native-player-unmodified-flags']['mean_utility']
        for row in policies.values():
            row['paired_mean_utility_difference_from_native'] = row['mean_utility'] - native
        result.append({'opponent_action_assumption': opponent, 'seeds': seeds,
                       'fixed_action_mean_utilities': action_means,
                       'best_fixed_actions_in_sample': [a for a in actions if action_means[a] == best], 'policies': policies})
    return result


def benchmark(directories):
    if not 1 <= len(directories) <= 8:
        raise ValueError('Use one to eight completed native policy corpora')
    reports, corpora = [], []
    for directory in map(Path, directories):
        manifest, raw, samples = load_verified_corpus(directory)
        probes = verify_probes(directory, manifest, samples)
        corpus, host = evaluate_host_policies(samples, bytes.fromhex(manifest['wire_hex']), raw['split'])
        corpora.append(corpus)
        choices = {d.policy_id: {p['seed']: d.accepted_action_id for p in probes} for d in corpus.decisions}
        choices['native-player-unmodified-flags'] = {p['seed']: p['action_id'] for p in probes}
        reports.append({'directory': str(directory.resolve()), 'engine': manifest['engine'], 'context': manifest['context'],
                        'founder': decode_snapshot(bytes.fromhex(manifest['wire_hex']))['founder'],
                        'split': raw['split'], 'complete_turn_samples': len(samples), 'native_probes': probes,
                        'input_sha256': {name: sha256((directory / name).read_bytes()).hexdigest() for name in
                                         ('manifest.json', 'engine-corpus.json', 'native-ai-plan.json', 'native-player-ai-baseline.json')},
                        'conditional_comparison': compare_conditions(samples, choices), 'host_policy_metrics': host['policies'],
                        'native_policy_metrics': {'observed_choices': len(probes), 'illegal_accepted': 0,
                         'flags_all_zero': all(p['player_ai_flags'] == 0 for p in probes),
                         'switch_or_other_action_requests': sum(p['should_switch'] != 0 or p['ai_action'] != 0 for p in probes),
                         'elapsed_ms': None, 'unsupported_explanation': None, 'style_score': None}})
    for development in (c for c in corpora if c.split == 'development'):
        for evaluation in (c for c in corpora if c.split == 'evaluation'):
            assert_disjoint_corpora(development, evaluation)
    return {'schema_version': 'helix-jev-native-policy-comparison-v1', 'utility_policy': UTILITY_POLICY, 'corpora': reports,
            'same_engine_across_corpora': len({c.samples[0].engine.model_dump_json() for c in corpora}) == 1,
            'generalization_established': False, 'jev_live_executed': False, 'same_information_comparison': False,
            'limits': [
                'Native policy calls ComputeAiBattlerDecisions(B_BATTLER_0) using unmodified existing flags and AI/history/party buffers. Zero flags are not a strong tactical AI baseline.',
                'Same actor and legal move set, different knowledge contracts. Private native buffers remain in local audit files and are not passed to the host decision service.',
                'Each native choice is observed for one seed, then the pristine state is restored before independent complete-turn outcomes. Policy RNG draws do not flow into outcome replays.',
                'Fixture returns the local fallback ID; these are two execution routes of one preference, not two independent policies. Neither is Jev live.',
                'Conditional comparisons remain separate by opponent action. No opponent distribution, battle win probability, calibration, broad quality or generalization is established.',
                'Hindsight seed-oracle regret is a diagnostic upper benchmark using realized random outcomes, not a deployable clairvoyant policy or expected optimal regret.',
                'Native latency, explanation faithfulness and style adherence were not measured. Host p50/p95 reflect one call per state, not emulator-frame or network timing.',
                'Byte/provenance verification does not replace the owning run inspecting the retained screenshots.'
            ]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories', nargs='+', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    result = benchmark(args.directories)
    with args.output.open('x') as stream:
        json.dump(result, stream, indent=2, allow_nan=False); stream.write('\n')
    args.output.chmod(0o600)
    print(args.output)


if __name__ == '__main__':
    main()
