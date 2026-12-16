"""Plan eight captured gameplay states or evaluate their exact-engine corpora.

This helper never launches or controls an emulator. `prepare` delegates only the
existing source/savestate clone preparation. Observation, engine execution and
visual inspection remain explicit, separate operator steps.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from companion.jev_benchmark import load_verified_corpus, evaluate_host_policies
from companion.jev_snapshot import decode_snapshot, legal_candidates, public_projection, public_state_hash, MOVE_FACTS

SCHEMA = 'helix-content-expansion-evaluation-plan-v1'
REPORT_SCHEMA = 'helix-content-expansion-evaluation-v1'
OPPONENTS = {4: ('talo', 'aggressive', 'development'), 5: ('brisa', 'tactical', 'evaluation')}
FOUNDERS = {1: 'nautil', 2: 'ferro'}
STATE_COUNT = 8
MAX_REPLAYS = 16
MAX_CAPTURE_BYTES = 16 * 1024 * 1024


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def read_json(path, limit):
    path = Path(path)
    if not 0 < path.stat().st_size <= limit:
        raise ValueError('Missing or oversized retained JSON: ' + str(path))
    def constant(value):
        raise ValueError('Nonfinite JSON value: ' + value)
    return json.loads(path.read_bytes(), parse_constant=constant)


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x') as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write('\n')
    path.chmod(0o600)


def verify_build(directory):
    directory = Path(directory).resolve()
    build = read_json(directory / 'build.json', 8 * 1024 * 1024)
    if build.get('exit_code') != 0 or build.get('test_only') is True:
        raise ValueError('A successful actual-gameplay candidate is required; proof ROMs are separate')
    for name, key in [('pokeemerald.gba', 'rom_sha256'), ('pokeemerald.elf', 'elf_sha256')]:
        if digest(build['artifacts'][name]['path']) != build[key]:
            raise ValueError('Candidate artifact changed: ' + name)
    return build


def read_captures(replay_directories, build_id):
    if not 1 <= len(replay_directories) <= MAX_REPLAYS:
        raise ValueError('Use one to sixteen explicit replay directories')
    captures, skipped, commitments = [], [], []
    seen_directories = set()
    for directory in replay_directories:
        directory = Path(directory).resolve()
        if directory in seen_directories:
            raise ValueError('Duplicate replay directory')
        seen_directories.add(directory)
        path = directory / 'replay.json'
        replay = read_json(path, 1024 * 1024)
        if (replay.get('schema_version') != 'helix-jev-replay-v1' or replay.get('build_id') != build_id
                or not re.fullmatch('[a-zA-Z0-9_.:-]{1,128}', replay.get('session', ''))
                or not isinstance(replay.get('captures'), list) or len(replay['captures']) > 8):
            raise ValueError('Replay identity or eight-capture bound differs')
        commitments.append({'path': str(path), 'sha256': digest(path)})
        for item in replay['captures']:
            if not isinstance(item, dict) or not re.fullmatch(r'capture-[0-9]{2}\.ss0', item.get('file', '')):
                raise ValueError('Replay capture must be a bounded local basename')
            capture = directory / item['file']
            if not capture.resolve().is_relative_to(directory) or not 0 < capture.stat().st_size <= MAX_CAPTURE_BYTES:
                raise ValueError('Capture path or size is outside its replay')
            snapshot = decode_snapshot(bytes.fromhex(item['wire_hex']))
            if any(item[key] != snapshot[field] for key, field in (
                    ('battle_epoch', 'battle_epoch'), ('revision', 'revision'), ('state_hash', 'state_hash'))):
                raise ValueError('Replay capture metadata differs from its wire snapshot')
            label = str(capture)
            if snapshot['status'] != 1 or snapshot['knowledge_policy_id'] != 2:
                skipped.append({'path': label, 'reason': 'not_optional_catalogue_ready'});continue
            if any(mon['confused'] for mon in snapshot['battlers']):
                skipped.append({'path': label, 'reason': 'already_confused_duration_unmodeled'});continue
            if any(not snapshot['opponent_legal_mask'] & (1 << slot) for slot in (1, 2)):
                skipped.append({'path': label, 'reason': 'required_quick_attack_or_mud_slap_assumption_illegal'});continue
            if len(legal_candidates(snapshot)) < 2:
                skipped.append({'path': label, 'reason': 'fewer_than_two_player_alternatives'});continue
            identity = snapshot['battlers'][1]['resolved']
            captures.append({'founder': snapshot['founder'], 'opponent': identity,
                'turn': snapshot['turn'], 'battle_epoch': snapshot['battle_epoch'], 'session': replay['session'],
                'snapshot': label, 'snapshot_sha256': digest(capture), 'wire_hex': item['wire_hex'],
                'public_state_sha256': public_state_hash(snapshot), 'replay_path': str(path)})
    return captures, skipped, commitments


def select_states(captures):
    """Retain adjacent turns in one family; never invent eight independent encounters."""
    grouped = defaultdict(list)
    for item in captures:
        grouped[(item['founder'], item['opponent'], item['session'], item['battle_epoch'])].append(item)
    selected, missing = [], []
    for founder in (1, 2):
        for opponent in (4, 5):
            choices = []
            for key, items in grouped.items():
                if key[:2] != (founder, opponent):continue
                initial = sorted((x for x in items if x['turn'] == 0), key=lambda x: x['snapshot'])
                later = sorted((x for x in items if x['turn'] > 0), key=lambda x: (x['turn'], x['snapshot']))
                if initial and later:choices.append((initial[0], later[0]))
            if not choices:
                missing.append(f'{FOUNDERS[founder]}-{OPPONENTS[opponent][0]}: turn0 and later, same session/epoch')
                continue
            initial, later = sorted(choices, key=lambda pair: (pair[1]['turn'], pair[0]['snapshot']))[0]
            for phase, item in [('initial', initial), ('later', later)]:
                name, style, split = OPPONENTS[opponent]
                state_id = f'{FOUNDERS[founder]}-{name}-{phase}'
                selected.append(item | {'state_id': state_id, 'phase': phase, 'style': style, 'split': split,
                    'encounter_id': f'expansion-{FOUNDERS[founder]}-{name}', 'family_id': f'expansion-{name}'})
    if missing:raise ValueError('Actual captured states still missing: ' + '; '.join(missing))
    if len({x['snapshot_sha256'] for x in selected}) != STATE_COUNT or len({x['public_state_sha256'] for x in selected}) != STATE_COUNT:
        raise ValueError('Eight distinct captured/public states are required; repeated files do not add diversity')
    return selected


def prepare_argv(build_dir, state, seed_base):
    return ['uv', 'run', '--offline', 'python', str(ROOT/'scripts/run-jev-engine-corpus.py'), 'prepare',
        '--build-dir', str(build_dir), '--snapshot', state['snapshot'], '--wire-hex', state['wire_hex'],
        '--output-dir', state['corpus_directory'], '--encounter', state['encounter_id'], '--family', state['family_id'],
        '--split', state['split'], '--opponent-slots', '1', '2', '--samples-per-pair', '2', '--seed-base', str(seed_base)]


def make_plan(build_dir, replay_directories, output_dir, seed_base):
    output_dir = Path(output_dir).resolve()
    if not output_dir.is_relative_to(ROOT/'artifacts') or output_dir.exists():
        raise ValueError('Use a fresh ignored artifacts directory for this immutable plan')
    if type(seed_base) is not int or not 0 <= seed_base <= 0xFFFFFFFF:
        raise ValueError('Seed base must be a u32 integer')
    build = verify_build(build_dir)
    captures, skipped, replays = read_captures(replay_directories, build['rom_sha256'])
    states = select_states(captures)
    jobs = 0
    for state in states:
        state['corpus_directory'] = str(output_dir/'corpora'/state['state_id'])
        state['job_count'] = len(legal_candidates(decode_snapshot(bytes.fromhex(state['wire_hex'])))) * 4
        state['prepare_argv'] = prepare_argv(Path(build_dir).resolve(), state, seed_base)
        jobs += state['job_count']
    if not 32 <= jobs <= 128:raise ValueError('Eight-state workload exceeds the 128-turn bound')
    return {'schema_version': SCHEMA, 'build_directory': str(Path(build_dir).resolve()),
        'build_manifest_sha256': digest(Path(build_dir)/'build.json'), 'rom_sha256': build['rom_sha256'],
        'elf_sha256': build['elf_sha256'], 'source_sha256': build['source_identity_sha256'],
        'output_directory': str(output_dir), 'states': states, 'replays': replays, 'skipped_captures': skipped,
        'seed_base': seed_base, 'seeds': random.Random(seed_base).sample(range(2**32), 2),
        'assumed_opponent_slots': [1, 2], 'samples_per_pair': 2, 'bounded_complete_turns': jobs,
        'prepared_by_sha256': digest(__file__), 'corpus_generator_sha256': digest(ROOT/'scripts/run-jev-engine-corpus.py'),
        'capture_scope': 'Four actual encounters, two opponent families, two turns each; eight distinct states are not eight independent encounters.',
        'split_scope': 'TALO development, BRISA evaluation; both founders in each. Adjacent turns remain in the same encounter/family.',
        'execution': 'Preparation only. Root owns separate clone emulator execution, collection and screenshot inspection. No live policy or win-rate estimate.'}


def verify_plan(path):
    path = Path(path).resolve();plan = read_json(path, 2 * 1024 * 1024)
    if (plan.get('schema_version') != SCHEMA or len(plan.get('states', [])) != STATE_COUNT
            or plan.get('assumed_opponent_slots') != [1,2] or plan.get('samples_per_pair') != 2
            or type(plan.get('seed_base')) is not int or not 0 <= plan['seed_base'] <= 0xFFFFFFFF):
        raise ValueError('Eight-state plan schema differs')
    output_directory=Path(plan['output_directory']).resolve()
    if not output_directory.is_relative_to(ROOT/'artifacts') or path.parent != output_directory:
        raise ValueError('Plan outputs must stay in their original ignored directory')
    build = verify_build(plan['build_directory'])
    if digest(Path(plan['build_directory'])/'build.json') != plan['build_manifest_sha256'] or build['rom_sha256'] != plan['rom_sha256']:
        raise ValueError('Plan build changed')
    if (digest(__file__) != plan['prepared_by_sha256']
            or digest(ROOT/'scripts/run-jev-engine-corpus.py') != plan['corpus_generator_sha256']):
        raise ValueError('Plan helpers changed; create a new plan')
    replay_dirs = []
    for retained in plan['replays']:
        if digest(retained['path']) != retained['sha256']:raise ValueError('Replay manifest changed after planning')
        replay_dirs.append(Path(retained['path']).parent)
    captures, _, _ = read_captures(replay_dirs, plan['rom_sha256'])
    selected = select_states(captures)
    expected_jobs=0
    for observed, state in zip(selected, plan['states'], strict=True):
        if any(observed[key] != state.get(key) for key in observed):raise ValueError('Plan capture or grouping changed')
        jobs=len(legal_candidates(decode_snapshot(bytes.fromhex(state['wire_hex']))))*4
        if state['job_count'] != jobs:raise ValueError('Per-state workload changed')
        expected_jobs+=jobs
        expected_directory = Path(plan['output_directory'])/'corpora'/state['state_id']
        if (state['corpus_directory'] != str(expected_directory)
                or state['prepare_argv'] != prepare_argv(plan['build_directory'], state, plan['seed_base'])):
            raise ValueError('Plan command or output scope changed')
    if plan['bounded_complete_turns'] != expected_jobs or not 32 <= expected_jobs <= 128:
        raise ValueError('Total bounded workload changed')
    if plan['seeds'] != random.Random(plan['seed_base']).sample(range(2**32), 2):raise ValueError('Paired seed plan changed')
    return plan


def prepare_plan(path):
    plan = verify_plan(path)
    for state in plan['states']:
        destination = Path(state['corpus_directory'])
        if destination.exists():
            manifest = read_json(destination/'manifest.json', 4 * 1024 * 1024)
            if (manifest['engine']['rom_sha256'] != plan['rom_sha256'] or manifest['wire_hex'] != state['wire_hex']
                    or manifest['context']['snapshot_sha256'] != state['snapshot_sha256']
                    or manifest['context']['encounter_id'] != state['encounter_id']
                    or manifest['context']['scenario_family_id'] != state['family_id']
                    or manifest['split'] != state['split']):
                raise ValueError('Existing prepared corpus differs; preserved without replacing: ' + str(destination))
            if (digest(destination/'source.ss0') != state['snapshot_sha256']
                    or digest(destination/'engine-clone.lua') != manifest['script_sha256']):
                raise ValueError('Existing copied state or instrumentation changed')
            validate_pairing(manifest, decode_snapshot(bytes.fromhex(state['wire_hex'])), plan['seeds'])
            print('Reused immutable preparation: '+str(destination));continue
        subprocess.run(state['prepare_argv'], cwd=ROOT, check=True)


def validate_pairing(manifest, snapshot, seeds):
    if len(seeds) != 2 or len(set(seeds)) != 2:raise ValueError('Two distinct declared seeds required')
    legal = {c['slot'] for c in legal_candidates(snapshot)}
    if len(legal)<2 or snapshot['opponent_legal_mask'] & 6 != 6:
        raise ValueError('Required player alternatives or opposing assumptions are illegal')
    expected = {(own, opposing, seed) for own in legal for opposing in (1, 2) for seed in seeds}
    jobs = [(j['self_slot'], j['opponent_slot'], j['seed']) for j in manifest['config']['jobs']]
    if len(jobs) != len(expected) or set(jobs) != expected:
        raise ValueError('Every legal player action needs both explicit opposing assumptions and the same two seeds')


def style_objective(snapshot):
    """Public authored objective; independent engine outcomes are reported separately."""
    foe, own = snapshot['battlers'][1], snapshot['battlers'][0]
    legal = {i: move for i, move in enumerate(foe['moves']) if snapshot['opponent_legal_mask'] & (1 << i)}
    def find(move):return next((slot for slot, value in legal.items() if value == move), None)
    identity = foe['resolved']
    if identity == 4:
        selected = find(98);objective = 'tempo: prefer a legal priority +1 attack; no KO claim'
    else:
        selected = find(189) if own['stages'][6] >= 6 and 3 not in own['types'] else None
        objective = 'accuracy setup: one visible drop while target Accuracy is neutral or higher and Ground is not type-immune'
        if selected is None:
            if own['last_move'] == 33 and foe['stages'][2] < 7:selected = find(106)
            elif own['stages'][2] <= 6 and foe['stages'][1] >= 6:selected = find(33)
            objective = 'after setup: respond using disclosed move categories/stages, then highest base power'
    if selected is None:selected = max(legal, key=lambda slot: (MOVE_FACTS[legal[slot]]['power'], -slot))
    return {'style': OPPONENTS[identity][1], 'objective': objective, 'expected_opponent_slot': selected,
            'expected_move': legal[selected], 'scope': 'Authored public preference, not optimality or long-term outcome value.'}


def summarize_state(manifest, samples, snapshot):
    context = samples[0].context
    if (public_state_hash(snapshot) != context.public_state_sha256
            or sha256(canonical(legal_candidates(snapshot))).hexdigest() != context.candidate_set_sha256
            or public_projection(snapshot)['knowledge_policy'] != context.knowledge_policy):
        raise ValueError('Corpus public context differs from capture')
    _, diagnostics = evaluate_host_policies(samples, bytes.fromhex(manifest['wire_hex']), manifest['split'])
    groups = defaultdict(list)
    for sample in samples:groups[(sample.opponent_action_id, sample.action_id)].append(sample)
    alternatives = []
    for (opposing, action), values in sorted(groups.items()):
        alternatives.append({'opponent_assumption': opposing, 'player_action': action, 'seeds': sorted(s.seed for s in values),
            'samples': len(values), 'self_hp_after': [min(s.self_hp_after for s in values), max(s.self_hp_after for s in values)],
            'opponent_hp_loss': [min(s.opponent_hp_before-s.opponent_hp_after for s in values), max(s.opponent_hp_before-s.opponent_hp_after for s in values)],
            'faint_outcome_counts': dict(Counter(s.outcome for s in values))})
    policies = {key: {field: value[field] for field in ('decisions','sources','illegal_accepted','unsupported_explanation',
                'same_information_comparison','conditional_regret')} for key, value in diagnostics['policies'].items()}
    return {'turn': snapshot['turn'], 'self_accuracy': snapshot['battlers'][0]['stages'][6],
        'opponent_accuracy': snapshot['battlers'][1]['stages'][6], 'player_pp': snapshot['battlers'][0]['pp'],
        'opponent_pp': snapshot['battlers'][1]['pp'], 'public_style_objective': style_objective(snapshot),
        'alternatives': alternatives, 'player_policy_diagnostics': policies}


def evaluate_plan(path):
    plan = verify_plan(path);reports = [];engines = set();snapshot_hashes = set();public_hashes = set()
    for state in plan['states']:
        directory = Path(state['corpus_directory'])
        manifest, _, samples = load_verified_corpus(directory)
        snapshot = decode_snapshot(bytes.fromhex(manifest['wire_hex']))
        if (manifest['wire_hex'] != state['wire_hex'] or manifest['split'] != state['split']
                or manifest['context']['snapshot_sha256'] != state['snapshot_sha256']
                or manifest['context']['encounter_id'] != state['encounter_id']
                or manifest['context']['scenario_family_id'] != state['family_id']
                or manifest['engine']['coverage_version'] != 'helix-open-catalog-singles-v2'
                or any(manifest['engine'][key] != plan[key] for key in ('rom_sha256','elf_sha256','source_sha256'))):
            raise ValueError('Collected corpus differs from eight-state plan')
        validate_pairing(manifest, snapshot, plan['seeds'])
        for sample, job in zip(samples, manifest['config']['jobs'], strict=True):
            if (sample.action_id, sample.opponent_action_id, sample.seed) != (f'move:{job["self_slot"]}', f'move:{job["opponent_slot"]}', job['seed']):
                raise ValueError('Sample differs from paired native plan')
        engines.add(samples[0].engine.model_dump_json());snapshot_hashes.add(state['snapshot_sha256']);public_hashes.add(state['public_state_sha256'])
        report = summarize_state(manifest, samples, snapshot)
        # Evaluate the separately labelled committed source-opponent reference.
        # It is never put in a provider request or compared as a player policy.
        reference_slots = {read_json(directory/f'sample-{i:04d}.json', 64*1024)['native_opponent_slot'] for i in range(1,len(samples)+1)}
        report['source_opponent_reference'] = {'slots': sorted(reference_slots),
            'matches_authored_style': reference_slots == {report['public_style_objective']['expected_opponent_slot']},
            'scope': 'One already-committed source choice repeated across clone restores; not independent policy samples or a same-player baseline.'}
        reports.append({'state_id': state['state_id'], 'founder': FOUNDERS[state['founder']], 'opponent': OPPONENTS[state['opponent']][0],
            'phase': state['phase'], 'family': state['family_id'], 'encounter': state['encounter_id'], 'split': state['split'],
            'corpus_sha256': digest(directory/'engine-corpus.json'), 'directory': str(directory), **report})
    if len(engines) != 1 or len(snapshot_hashes) != 8 or len(public_hashes) != 8:
        raise ValueError('All eight distinct states must use one exact engine')
    return {'schema_version': REPORT_SCHEMA, 'plan_sha256': digest(path), 'rom_sha256': plan['rom_sha256'],
        'elf_sha256': plan['elf_sha256'], 'source_sha256': plan['source_sha256'], 'states': 8, 'encounters': 4,
        'scenario_families': 2, 'complete_turn_samples': plan['bounded_complete_turns'], 'paired_seeds': plan['seeds'],
        'opponent_assumptions': 'Separate conditional QA(slot1) and Mud-Slap(slot2); no likelihood assigned.',
        'corpora': reports, 'live_measured': False, 'generalization_established': False,
        'visual_review': 'Not certified by this report; inspect all retained exact-engine images separately.',
        'limits': 'Eight selected states, two seeds per pair. HP preservation, immediate pressure and authored style alignment are separate objectives. Counts are not win rates. One turn does not value future accuracy effects. Fixture copies local fallback and is not an independent tactical policy.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    plan=commands.add_parser('plan');plan.add_argument('--build-dir',type=Path,required=True)
    plan.add_argument('--replay-dir',type=Path,nargs='+',required=True);plan.add_argument('--output-dir',type=Path,required=True)
    plan.add_argument('--seed-base',type=int,default=20260922)
    prepare=commands.add_parser('prepare');prepare.add_argument('plan',type=Path)
    evaluate=commands.add_parser('evaluate');evaluate.add_argument('plan',type=Path);evaluate.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='plan':
        result=make_plan(args.build_dir,args.replay_dir,args.output_dir,args.seed_base)
        output=Path(result['output_directory'])/'plan.json';write_new(output,result);print(output)
    elif args.command=='prepare':prepare_plan(args.plan)
    else:write_new(args.output,evaluate_plan(args.plan));print(args.output)


if __name__=='__main__':main()
