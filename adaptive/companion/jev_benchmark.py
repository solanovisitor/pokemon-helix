"""Offline fixture/local-policy diagnostics against collected native engine turns.

No inference, emulation, native AI invocation or user-save changes occur here.
"""
from __future__ import annotations
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import time

from .decisions import DecisionService
from .jev_coach import make_request
from .jev_evaluation import (EngineBinding, EngineSample, TurnContext, PolicyDecision, EvaluationCorpus,
                             assert_disjoint_corpora, evaluate, verify_engine_files)
from .jev_snapshot import decode_snapshot, public_state_hash, legal_candidates


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def evaluate_host_policies(samples, wire, split):
    if not samples:
        raise ValueError('Native samples required')
    context, engine = samples[0].context, samples[0].engine
    if any(s.context != context or s.engine != engine for s in samples):
        raise ValueError('One exact context and engine per retained corpus')
    snapshot = decode_snapshot(wire)
    if (snapshot['status'] != 1 or public_state_hash(snapshot) != context.public_state_sha256
            or digest(legal_candidates(snapshot)) != context.candidate_set_sha256
            or set(context.legal_action_ids) != {c['id'] for c in legal_candidates(snapshot)}):
        raise ValueError('Policy public state differs from native samples')
    started = time.perf_counter()
    _, request = make_request(wire, build=engine.rom_sha256, branch='benchmark-isolated',
                              session=context.session_id, adapter_epoch=1)
    local_ms = (time.perf_counter() - started) * 1000
    selected = next(c for c in request.candidates if c.id == request.fallback_id)
    facts = [f'move:{selected.facts["move"]}', f'pp:{selected.facts["pp"]}', f'base-power:{selected.facts["base_power"]}']
    common = {'context': context, 'policy_knowledge_sha256': context.public_state_sha256,
              'explanation_fact_ids': facts, 'supported_fact_ids': facts,
              'timed_out': False, 'estimated_cost_usd': 0.0, 'billed_cost_usd': None}
    local = PolicyDecision(policy_id='local-base-power-v1', proposed_action_id=request.fallback_id,
                           accepted_action_id=request.fallback_id, source='local-fallback', elapsed_ms=local_ms, fallback=True, **common)
    with tempfile.TemporaryDirectory(prefix='jev-policy-benchmark-') as directory:
        service = DecisionService(Path(directory) / 'fixture.sqlite')
        try:
            result = service.decide(request)
        finally:
            service.close()
    if result.source != 'fixture' or result.selected_id != request.fallback_id:
        raise ValueError('Unexpected fixture policy identity')
    fixture = PolicyDecision(policy_id='fixture-service-v1', proposed_action_id=result.selected_id,
                             accepted_action_id=result.selected_id, source='fixture', elapsed_ms=result.latency_ms, fallback=False, **common)
    corpus = EvaluationCorpus(split=split, samples=samples, decisions=[local, fixture])
    return corpus, evaluate(corpus)


def load_verified_corpus(directory):
    directory = Path(directory)
    manifest_path, corpus_path = directory / 'manifest.json', directory / 'engine-corpus.json'
    if manifest_path.stat().st_size > 4 * 1024 * 1024 or corpus_path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError('Corpus size limit')
    manifest = json.loads(manifest_path.read_bytes())
    raw = json.loads(corpus_path.read_bytes())
    if raw.get('schema_version') != 'helix-jev-engine-corpus-v1' or raw.get('split') != manifest['split']:
        raise ValueError('Collected corpus envelope mismatch')
    engine = EngineBinding.model_validate(manifest['engine'])
    context = TurnContext.model_validate(manifest['context'])
    verify_engine_files(engine, Path(manifest['rom']), Path(manifest['elf']))
    if (sha256((directory / 'source.ss0').read_bytes()).hexdigest() != context.snapshot_sha256
            or sha256((directory / 'engine-clone.lua').read_bytes()).hexdigest() != manifest['script_sha256']):
        raise ValueError('Retained source state or clone script changed')
    samples = [EngineSample.model_validate(s) for s in raw['samples']]
    if len(samples) != len(manifest['config']['jobs']) or any(s.engine != engine or s.context != context for s in samples):
        raise ValueError('Collected samples differ from native plan')
    for i, sample in enumerate(samples, 1):
        evidence = b''.join(path.read_bytes() for path in (directory / f'sample-{i:04d}.json',
            directory / f'sample-{i:04d}-trace.csv', directory / 'screenshots' / f'sample-{i:04d}.png'))
        if sha256(evidence).hexdigest() != sample.evidence_sha256:
            raise ValueError('Recorded engine evidence changed')
        native = json.loads((directory / f'sample-{i:04d}.json').read_bytes())
        for field in ('seed', 'self_hp_before', 'self_hp_after', 'self_max_hp', 'opponent_hp_before', 'opponent_hp_after', 'opponent_max_hp', 'complete_turn'):
            if native[field] != getattr(sample, field):
                raise ValueError('Native endpoint differs from corpus sample')
        if sample.action_id != f'move:{native["self_slot"]}' or sample.opponent_action_id != f'move:{native["opponent_slot"]}':
            raise ValueError('Native action differs from corpus sample')
        if native['termination'] == 'outcome' and native.get('end_stats_unchanged') is not True:
            raise ValueError('Terminal sample lacks the post-KO stat guard')
    return manifest, raw, samples


def read_corpus(directory):
    directory = Path(directory)
    manifest, raw, samples = load_verified_corpus(directory)
    engine = samples[0].engine
    corpus_path = directory / 'engine-corpus.json'
    corpus, report = evaluate_host_policies(samples, bytes.fromhex(manifest['wire_hex']), raw['split'])
    return corpus, {'directory': str(directory.resolve()), 'corpus_sha256': sha256(corpus_path.read_bytes()).hexdigest(),
        'engine': engine.model_dump(), 'founder': decode_snapshot(bytes.fromhex(manifest['wire_hex']))['founder'],
        'report': report}


def benchmark(directories):
    if not 1 <= len(directories) <= 8:
        raise ValueError('Use one to eight completed native corpora')
    corpora, reports = [], []
    for directory in directories:
        corpus, report = read_corpus(directory)
        corpora.append(corpus); reports.append(report)
    for dev in (c for c in corpora if c.split == 'development'):
        for evaluation in (c for c in corpora if c.split == 'evaluation'):
            assert_disjoint_corpora(dev, evaluation)
    same_engine = len({c.samples[0].engine.model_dump_json() for c in corpora}) == 1
    return {'schema_version': 'helix-jev-host-policy-benchmark-v1', 'corpora': reports,
        'same_engine_across_corpora': same_engine, 'generalization_established': False,
        'native_player_policy': 'Not executed; repeated REVA prechoice is not a same-player native baseline.',
        'jev_live_policy': 'Not executed; fixture and local results are not Jev results.',
        'fixture_scope': 'Fixture uses the local fallback ID through the typed decision service. It is a contract check, not an independent tactical policy.',
        'latency_scope': 'One host decision per policy/state. Local includes snapshot/request construction; fixture includes service/journal overhead. No game-frame or network latency claim.',
        'sampling_scope': 'Conditional regret is reported separately per opposing action with paired seeds. No opposing-action likelihood, calibration or broad quality claim.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories', type=Path, nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    result = benchmark(args.directories)
    with args.output.open('x') as output:
        json.dump(result, output, indent=2, allow_nan=False);output.write('\n')
    args.output.chmod(0o600)
    print(args.output)


if __name__ == '__main__':
    main()
