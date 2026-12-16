"""Read-only loopback NOA coach. Fixture is default; no game effect authority."""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
from hashlib import sha256
import json
import secrets
import os
from pathlib import Path
import re
import time

from .decisions import (DecisionContext, DecisionRequest, DecisionService, DecisionError,
                        Candidate, LiveConfig, OpenRouterProvider)

WIRE_LIMIT = 1024
LEASE_SECONDS = .5
CORPUS_LIMIT = 256
CORPUS_BYTES = 4 * 1024 * 1024
ENGINE_CORPUS_BYTES = 32 * 1024 * 1024
ENGINE_CORPUS_LIMIT = 8


class EngineCorpusIndex:
    """Read-only conditional samples, matched to a verified build/public state.

    The corpus's stored forecasts are ignored: all numbers are derived again
    from strict complete-turn samples. Installing a corpus does not change the
    decision policy or send simulation seeds/private clone data to its provider.
    """
    def __init__(self, paths, expected_engine):
        from collections import defaultdict
        from .jev_evaluation import EngineSample, conditional_forecast
        if len(paths) > ENGINE_CORPUS_LIMIT:
            raise ValueError('Too many engine corpora')
        if paths and (not expected_engine or any(not re.fullmatch('[0-9a-f]{64}', expected_engine.get(key, ''))
                    for key in ('rom_sha256', 'elf_sha256', 'source_sha256'))):
            raise ValueError('Engine corpus needs verified ROM/ELF/source identities')
        self.entries = {}
        seen_files = set()
        total_samples = 0
        for path in paths:
            path = Path(path)
            if path.stat().st_size > ENGINE_CORPUS_BYTES:
                raise ValueError('Engine corpus size limit')
            raw = path.read_bytes()
            digest = sha256(raw).hexdigest()
            if digest in seen_files:
                continue
            seen_files.add(digest)
            def reject_constant(value):
                raise ValueError('Nonfinite engine corpus data')
            corpus = json.loads(raw, parse_constant=reject_constant)
            if (type(corpus) is not dict or corpus.get('schema_version') != 'helix-jev-engine-corpus-v1'
                    or corpus.get('split') not in ('development', 'evaluation')
                    or type(corpus.get('samples')) is not list or not corpus['samples']
                    or set(corpus) != {'schema_version', 'split', 'samples', 'forecasts', 'evidence_inspection'}):
                raise ValueError('Invalid engine corpus envelope')
            total_samples += len(corpus['samples'])
            if total_samples > 65536:
                raise ValueError('Engine corpus sample limit')
            groups = defaultdict(list)
            for item in corpus['samples']:
                sample = EngineSample.model_validate(item)
                if any(getattr(sample.engine, key) != value for key, value in expected_engine.items()):
                    continue
                key = (sample.context.model_dump_json(), sample.action_id, sample.opponent_action_id)
                groups[key].append(sample)
            contexts = defaultdict(list)
            for (context, _, _), samples in groups.items():
                contexts[context].append(conditional_forecast(samples))
            for context, reports in contexts.items():
                facts = json.loads(context)
                key = (facts['public_state_sha256'], facts['candidate_set_sha256'])
                entry = {'corpus_sha256': digest, 'reference_snapshot_sha256': facts['snapshot_sha256'],
                         'knowledge_policy': facts['knowledge_policy'],
                         'legal_action_ids': facts['legal_action_ids'], 'conditions': reports}
                self.entries.setdefault(key, []).append(entry)

    def lookup(self, snapshot):
        from .jev_snapshot import public_projection, legal_candidates, public_state_hash, MOVE_FACTS
        unavailable = {'available': False, 'reason': 'No unique engine-matched conditional corpus for this state.'}
        if snapshot is None or snapshot['status'] != 1 or any(mon['confused'] for mon in snapshot['battlers']):
            return unavailable
        candidates = legal_candidates(snapshot)
        candidate_hash = sha256(json.dumps(candidates, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        entries = self.entries.get((public_state_hash(snapshot), candidate_hash), [])
        if len(entries) != 1:
            return unavailable
        entry = entries[0]
        if entry['knowledge_policy'] != public_projection(snapshot)['knowledge_policy'] or set(entry['legal_action_ids']) != {c['id'] for c in candidates}:
            return unavailable
        own = {c['id']: c for c in candidates}
        opposing = {f'move:{slot}': MOVE_FACTS[move] for slot, move in enumerate(snapshot['battlers'][1]['moves'])
                    if snapshot['opponent_legal_mask'] & (1 << slot)}
        conditions = []
        for report in entry['conditions']:
            action, opponent = report['action_id'], report['opponent_action_assumption']
            if action not in own or opponent not in opposing:
                return unavailable
            conditions.append({key: report[key] for key in ('action_id', 'opponent_action_assumption', 'sample_size',
                               'seeds', 'outcomes', 'hp_after_observed_range')} | {
                'action_name_en': own[action]['name_en'], 'action_name_pt': own[action]['name_pt'],
                'opponent_name_en': opposing[opponent]['name_en'], 'opponent_name_pt': opposing[opponent]['name_pt']})
        return {'available': True, 'method': 'sampled_exact_engine',
                'probability_status': 'estimated_conditional_frequency',
                'corpus_sha256': entry['corpus_sha256'], 'reference_snapshot_sha256': entry['reference_snapshot_sha256'],
                'policy_uses_forecast': False, 'conditions': conditions}



def make_request(snapshot, *, build, branch, session, adapter_epoch):
    from .jev_snapshot import decode_snapshot, public_projection, MOVE_FACTS
    state = decode_snapshot(snapshot)
    candidates = []
    own = state['battlers'][0]
    if state['status'] == 1:
        for slot, move in enumerate(own['moves']):
            if not state['legal_mask'] & (1 << slot):
                continue
            metadata = MOVE_FACTS[move]
            en, pt, power = metadata['name_en'], metadata['name_pt'], metadata['power']
            facts = {'slot': slot, 'move': move, 'name_en': en, 'name_pt': pt, 'pp': own['pp'][slot], 'base_power': power,
                     'type': metadata['type'], 'target': metadata['target'],
                     'category': metadata['category'], 'priority': metadata.get('priority', 0),
                     'accuracy': metadata['accuracy'], 'effect': metadata['effect'], 'forecast_used_by_policy': False}
            reason_en = f'{en} is legal and has {own["pp"][slot]} PP. '
            reason_pt = f'{pt} está disponível e tem {own["pp"][slot]} PP. '
            if move == 98:
                reason_en += 'Priority +1; ordering, accuracy and damage remain engine decisions.'
                reason_pt += 'Prioridade +1; o motor decide a ordem, o acerto e o dano.'
            elif move == 189:
                reason_en += 'On success, attempts to lower opposing Accuracy one stage; immunity and stage limits apply.'
                reason_pt += 'Se acertar, tenta reduzir a Precisão adversária em um estágio; imunidades e limites se aplicam.'
            elif move == 106:
                reason_en += 'Attempts to raise Defense; fails at the stage limit.'
                reason_pt += 'Tenta aumentar a Defesa; falha no limite de estágios.'
            elif move == 45:
                reason_en += 'Attempts to lower opposing Attack; can fail.'
                reason_pt += 'Tenta reduzir o Ataque adversário; pode falhar.'
            else:
                reason_en += f'Base power {power}; damage is resolved by the game.'
                reason_pt += f'Força base {power}; o jogo calcula o dano.'
            candidates.append(Candidate(f'move:{slot}', facts, reason_en, reason_pt))
    fallback = max(candidates, key=lambda c: (c.facts['base_power'], -c.facts['slot'])).id if candidates else None
    public = public_projection(state) if state['status'] == 1 else {'available': False, 'unsupported': state['unsupported']}
    policy_id = 'helix-catalog-tutor-v2' if state['knowledge_policy_id'] == 2 else 'noa-tutor-v1'
    public['policy'] = (policy_id + ': practice comparing legal moves; local fallback ranks base power only, '
                        'without a damage forecast')
    context = DecisionContext(build_id=build, abi=1, policy_id=policy_id,
        player_id='tutorial-' + str(state['founder']), save_branch=branch, session=session,
        epoch=adapter_epoch, request_id=state['revision'], scope='battle',
        scope_id=str(state['battle_epoch']), revision=state['revision'])
    return state, DecisionRequest.create(context, public, candidates, fallback)


class Coach:
    def __init__(self, build, branch, directory, provider=None, *, engine_corpora=(), engine_identity=None, engine_index=None, replay_directory=None, practice_exercises=frozenset()):
        if not re.fullmatch('[0-9a-f]{64}', build) or not re.fullmatch('[A-Za-z0-9_.:-]{1,64}', branch):
            raise ValueError('Invalid build or branch identity')
        if engine_identity is not None and engine_identity.get('rom_sha256') != build:
            raise ValueError('Coach and forecast build identities differ')
        self.engine_corpus = engine_index if engine_index is not None else EngineCorpusIndex(engine_corpora, engine_identity)
        self.build, self.branch, self.directory = build, branch, Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.directory.chmod(0o700)
        self.service = DecisionService(self.directory / 'decisions.sqlite', provider)
        self.exercise_enabled = False
        self.csrf = secrets.token_urlsafe(32)
        self.web_origin = 'http://127.0.0.1:8792'
        self.replay = None
        if replay_directory is not None:
            from .jev_replay import ReplayTutor
            self.replay = ReplayTutor(build=build, branch=branch, directory=replay_directory,
                journal=self.directory / 'decisions.sqlite', index=self.engine_corpus, installed=practice_exercises, provider=provider)
        self.active = None
        self.request = self.ticket = self.result = self.snapshot = None
        self.received = 0
        self.transport = None
        self.last_frame = self.last_sequence = None
        corpus = self.directory / 'corpus.jsonl'
        # Existing corpus counts toward the same bound after restart.
        self.count = (CORPUS_LIMIT if corpus.stat().st_size >= CORPUS_BYTES else corpus.read_bytes().count(b'\n')) if corpus.exists() else 0

    def clear(self):
        self.service.invalidate()
        self.request = self.ticket = self.result = self.snapshot = None
        self.received = 0

    def ingest(self, line):
        if type(line) is not bytes or not 0 < len(line) <= WIRE_LIMIT or not line.endswith(b'\n') or b'\n' in line[:-1]:
            raise ValueError('Invalid wire framing')
        parts = line[:-1].decode('ascii').split('|')
        if (len(parts) != 7 or parts[:2] != ['JEV1', 'SNAP'] or parts[2] != self.build
                or not re.fullmatch('[0-9a-f]{32}', parts[3]) or not re.fullmatch('[0-9]{1,10}', parts[4])
                or not re.fullmatch('[0-9]{1,10}', parts[5]) or not re.fullmatch('[0-9a-f]{392}', parts[6])):
            raise ValueError('Invalid wire identity')
        epoch, frame = int(parts[4]), int(parts[5])
        if not 0 < epoch <= 0xffffffff or frame > 0xffffffff:
            raise ValueError('Invalid wire counters')
        transport = (parts[3], epoch)
        if self.transport is not None and self.transport != transport:
            raise ValueError('Transport changed without reconnect')
        if self.last_frame is not None and frame <= self.last_frame:
            raise ValueError('Duplicate or rolled-back frame')
        state, request = make_request(bytes.fromhex(parts[6]), build=self.build, branch=self.branch,
                                      session=parts[3], adapter_epoch=epoch)
        if self.last_sequence is not None and state['sequence'] < self.last_sequence:
            raise ValueError('Snapshot sequence rolled back')
        self.transport, self.last_frame, self.last_sequence = transport, frame, state['sequence']
        self.received, self.snapshot = time.monotonic(), state
        if self.request is None or self.request.payload_hash != request.payload_hash:
            self.service.invalidate()
            self.result, self.request = None, request
            self.ticket = self.service.submit(request)
            if self.count < CORPUS_LIMIT and state['status'] == 1:
                record = json.dumps({'request': asdict(request), 'snapshot': state}, ensure_ascii=False) + '\n'
                path = self.directory / 'corpus.jsonl'
                if (path.stat().st_size if path.exists() else 0) + len(record.encode()) <= CORPUS_BYTES:
                    with path.open('a') as output:
                        output.write(record)
                    path.chmod(0o600)
                    self.count += 1
                else:
                    self.count = CORPUS_LIMIT
        if self.result is None:
            self.result = self.service.poll(self.ticket, self.request)

    def view(self):
        replay = self.replay.refresh() if self.replay else {'available': False}
        if self.snapshot is None or time.monotonic() - self.received > LEASE_SECONDS:
            if self.snapshot is not None:
                self.clear()
            return {'available': False, 'message': 'Advice expired / Conselho vencido', 'replay': replay}
        return {'available': self.snapshot['status'] == 1, 'snapshot': self.snapshot, 'replay': replay,
                'result': asdict(self.result) if self.result else None,
                'forecast': self.engine_corpus.lookup(self.snapshot),
                'legal_actions': [asdict(candidate) for candidate in self.request.candidates]}

    async def connection(self, reader, writer):
        if self.active is not None:
            writer.close()
            await writer.wait_closed()
            return
        self.active = writer
        self.clear()
        self.transport = self.last_frame = self.last_sequence = None
        try:
            while True:
                line = await asyncio.wait_for(reader.readline(), 1)
                if not line:
                    break
                self.ingest(line)
        except (TimeoutError, ValueError, UnicodeError, DecisionError, ConnectionError):
            pass
        finally:
            self.clear()
            self.active = None
            self.transport = self.last_frame = self.last_sequence = None
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    async def http(self, reader, writer):
        try:
            request = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 1)
            if len(request) > 4096:
                raise ValueError('Header limit')
            first = request.split(b'\r\n')[0]
            if first == b'GET /state HTTP/1.1':
                body, kind = json.dumps(self.view() | {'csrf': self.csrf, 'exercise_transport': self.exercise_enabled}, ensure_ascii=False).encode(), 'application/json'
            elif first == b'POST /exercise HTTP/1.1':
                pairs = [line.split(b':', 1) for line in request.split(b'\r\n')[1:] if line]
                if any(len(pair) != 2 for pair in pairs):
                    raise ValueError('Malformed headers')
                headers = {key.lower(): value.strip() for key, value in pairs}
                if len(headers) != len(pairs) or headers.get(b'content-type') != b'application/json':
                    raise ValueError('Exercise requires JSON')
                if headers.get(b'origin', self.web_origin.encode()) != self.web_origin.encode():
                    raise ValueError('Cross-origin exercise request')
                length = headers.get(b'content-length', b'')
                if not length.isdigit() or not 1 <= int(length) <= 512:
                    raise ValueError('Exercise request bound')
                selection = json.loads(await asyncio.wait_for(reader.readexactly(int(length)), 1))
                if (type(selection) is not dict or set(selection) != {'csrf', 'candidate_id'}
                        or not isinstance(selection['csrf'], str) or not secrets.compare_digest(selection['csrf'], self.csrf)
                        or not isinstance(selection['candidate_id'], str) or not self.replay):
                    raise ValueError('Exercise request identity')
                body, kind = json.dumps({'selection': self.replay.select_exercise(selection['candidate_id'])}, ensure_ascii=False).encode(), 'application/json'
            elif first == b'GET / HTTP/1.1':
                body, kind = Path(__file__).with_name('jev_coach.html').read_bytes(), 'text/html; charset=utf-8'
            else:
                writer.write(b'HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                await writer.drain()
                return
            writer.write((f'HTTP/1.1 200 OK\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\n'
                          'Cache-Control: no-store\r\nConnection: close\r\n\r\n').encode() + body)
            await writer.drain()
        except (TimeoutError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass


def selected_provider(args):
    if args.mode == 'fixture':
        return None
    fields = ('model', 'deadline', 'max_calls', 'max_input_tokens', 'max_total_usd', 'reserve_per_call_usd', 'budget_id')
    if any(getattr(args, name) is None for name in fields):
        raise DecisionError('explicit_live_limits_required')
    config = LiveConfig(args.model, args.deadline, args.max_calls, args.max_input_tokens,
                        args.max_total_usd, args.reserve_per_call_usd, args.budget_id)
    return OpenRouterProvider(config, os.environ.get('HELIX_JEV_OPENROUTER_API_KEY', ''))


async def run(args):
    # Validate opt-in before creating sockets or inspecting model credentials.
    provider = selected_provider(args)
    manifest = json.loads(args.build_manifest.read_bytes())
    for filename, key in [('pokeemerald.gba', 'rom_sha256'), ('pokeemerald.elf', 'elf_sha256')]:
        if sha256(Path(manifest['artifacts'][filename]['path']).read_bytes()).hexdigest() != manifest[key]:
            raise ValueError('Build artifact mismatch')
    engine_identity = {'rom_sha256': manifest['rom_sha256'], 'elf_sha256': manifest['elf_sha256'],
                       'source_sha256': manifest['source_identity_sha256']}
    engine_index = None
    if args.engine_corpus:
        # Use the same retained native evidence gate for external display and
        # replay tutoring as the fixed-format in-ROM forecast service.
        from .jev_forecast import verified_engine, load_index
        engine_identity = verified_engine(args.build_manifest)
        engine_index = load_index(args.engine_corpus, engine_identity)
    from .jev_replay import installed_practice
    exercises = installed_practice(args.practice_manifest, rom=manifest['artifacts']['pokeemerald.gba']['path'], build=manifest['rom_sha256'])
    coach = Coach(manifest['rom_sha256'], args.save_branch, args.output, provider,
                  engine_corpora=args.engine_corpus, replay_directory=args.replay_directory, practice_exercises=exercises,
                  engine_identity=engine_identity, engine_index=engine_index)
    server = web = exercise_server = None
    try:
        coach.web_origin = f'http://127.0.0.1:{args.web_port}'
        if args.exercise_session:
            if not coach.replay or not exercises:
                raise ValueError('Exercise transport requires replay directory and installed practice manifest')
            from .jev_exercise import ExerciseTransport
            exercise = ExerciseTransport(build=coach.build, session=args.exercise_session,
                selection_callback=coach.replay.exercise_offer, feedback_callback=coach.replay.exercise_feedback,
                context_callback=coach.replay.observe_exercise_context)
            coach.exercise_enabled = True
            exercise_server = await asyncio.start_server(exercise.connection, '127.0.0.1', args.exercise_port, limit=2048)
        server = await asyncio.start_server(coach.connection, '127.0.0.1', args.port, limit=WIRE_LIMIT)
        web = await asyncio.start_server(coach.http, '127.0.0.1', args.web_port, limit=4096)
        print(f'{args.mode} coach: http://127.0.0.1:{args.web_port}; '
              + ('no remote model calls' if provider is None else 'explicit bounded live experiment'), flush=True)
        async with server, web:
            await asyncio.gather(server.serve_forever(), web.serve_forever())
    finally:
        for endpoint in (server, web, exercise_server):
            if endpoint:
                endpoint.close()
                await endpoint.wait_closed()
        coach.clear()
        coach.service.close()
        if coach.replay:
            coach.replay.close()


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--build-manifest', required=True, type=Path)
    result.add_argument('--save-branch', required=True)
    result.add_argument('--output', required=True, type=Path)
    result.add_argument('--port', type=int, default=8791)
    result.add_argument('--web-port', type=int, default=8792)
    result.add_argument('--exercise-port', type=int, default=8795)
    result.add_argument('--exercise-session', help='Explicit 32-hex session for the installed replay exercise bridge')
    result.add_argument('--mode', choices=('fixture', 'openrouter'), default='fixture')
    result.add_argument('--engine-corpus', action='append', type=Path, default=[],
                        help='Optional exact-engine conditional corpus; repeat for distinct states')
    result.add_argument('--replay-directory', type=Path, help='Explicit local replayFlush() directory; never loads savestates')
    result.add_argument('--practice-manifest', type=Path, help='Installed exercise descriptor pinned to this ROM')
    result.add_argument('--model')
    result.add_argument('--deadline', type=float)
    result.add_argument('--max-calls', type=int)
    result.add_argument('--max-input-tokens', type=int)
    result.add_argument('--max-total-usd', type=float)
    result.add_argument('--reserve-per-call-usd', type=float)
    result.add_argument('--budget-id')
    return result


def main():
    argument_parser = parser()
    args = argument_parser.parse_args()
    if not re.fullmatch('[A-Za-z0-9_.:-]{1,64}', args.save_branch):
        argument_parser.error('Invalid branch ID')
    if not all(1024 <= value <= 65535 for value in (args.port, args.web_port)) or args.port == args.web_port:
        argument_parser.error('Choose distinct nonprivileged local ports')
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
    except (DecisionError, ValueError, OSError):
        argument_parser.exit(2, 'Coach unavailable; verify the build and explicit configuration.\n')


if __name__ == '__main__':
    main()
