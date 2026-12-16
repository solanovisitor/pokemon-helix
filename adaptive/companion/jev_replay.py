"""Bounded native replay records and same-engine conditional practice offers.

No record or provider response applies game inputs, rewards or save changes.
"""
from __future__ import annotations
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import time

from .decisions import Candidate, DecisionContext, DecisionRequest, DecisionService, DecisionError
from .jev_snapshot import decode_snapshot, legal_candidates, public_state_hash, MOVE_FACTS
from game_agents.jev_gameplay import ReplayEvent, ReplayComparison, replay_candidates

MAGIC = 0x3152564A
RING_SIZE = 1716
EVENT_SIZE = 212
CAPACITY = 8
EXERCISES = {'practice:tutor': 0, 'practice:cautious': 1, 'practice:aggressive': 2, 'practice:tactical': 3}
EXERCISE_NAMES = {'practice:tutor': ('Tutor', 'Tutor'), 'practice:cautious': ('Cautious', 'Cauteloso'),
                  'practice:aggressive': ('Aggressive', 'Agressivo'), 'practice:tactical': ('Tactical', 'Tático')}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def verify_descriptor(raw):
    if type(raw) is not bytes or len(raw) != 32 or struct.unpack('<8I', raw) != (MAGIC, 1, RING_SIZE, EVENT_SIZE, CAPACITY, 16, 1712, 196):
        raise ValueError('Unsupported replay descriptor')


def decode_ring(raw, build):
    if type(raw) is not bytes or len(raw) != RING_SIZE or not re.fullmatch('[0-9a-f]{64}', build):
        raise ValueError('Invalid replay envelope')
    sequence, magic, serial, count, size = struct.unpack_from('<IIIHH', raw)
    if (not sequence or sequence & 1 or sequence != struct.unpack_from('<I', raw, 1712)[0]
            or magic != MAGIC or size != RING_SIZE or count > CAPACITY or count != min(serial, CAPACITY)):
        raise ValueError('Torn or invalid replay ring')
    events = []
    for expected in range(serial - count + 1, serial + 1):
        offset = 16 + (expected - 1) % CAPACITY * EVENT_SIZE
        event_raw = raw[offset:offset + EVENT_SIZE]
        before = decode_snapshot(event_raw[:196])
        stored, own, opposing, own_hp, opposing_hp, turn_after, outcome, complete = struct.unpack_from('<I5H2B', event_raw, 196)
        if (stored != expected or complete != 1 or before['status'] != 1 or not before['battle_epoch']
                or outcome not in (0, 1, 2, 3) or turn_after != before['turn'] + (outcome == 0)
                or own_hp > before['battlers'][0]['max_hp'] or opposing_hp > before['battlers'][1]['max_hp']
                or outcome and own_hp and opposing_hp):
            raise ValueError('Incomplete or mismatched replay event')
        actions = []
        for who, move, mask in ((0, own, before['legal_mask']), (1, opposing, before['opponent_legal_mask'])):
            slots = [i for i, value in enumerate(before['battlers'][who]['moves']) if value == move and mask & (1 << i)]
            if len(slots) != 1:
                raise ValueError('Recorded action is not uniquely legal')
            actions.append(f'move:{slots[0]}')
        result = 'both_faint' if own_hp == opposing_hp == 0 else 'self_faints' if own_hp == 0 else 'opponent_faints' if opposing_hp == 0 else 'neither'
        event = ReplayEvent(event_id=f'event:{stored}', battle_id=f'battle:{before["battle_epoch"]}', turn=before['turn'],
                            build_sha256=build, before_sha256=sha256(event_raw[:196]).hexdigest(),
                            after_sha256=sha256(event_raw[196:]).hexdigest(),
                            legal_action_ids=tuple(c['id'] for c in legal_candidates(before)), chosen_action_id=actions[0], observed_result=result)
        events.append({'event': event, 'before': before, 'observed_opponent_action': actions[1],
                       'outcome': outcome, 'event_sha256': digest(event.model_dump(mode='json')),
                       'wire_sha256': sha256(event_raw).hexdigest(), 'wire_hex': event_raw.hex()})
    for previous, current in zip(events, events[1:]):
        if (current['before']['battle_epoch'] < previous['before']['battle_epoch']
                or current['before']['battle_epoch'] == previous['before']['battle_epoch']
                and (current['event'].turn <= previous['event'].turn or previous['outcome'])):
            raise ValueError('Replay encounter or turn rolled back')
    return {'serial': serial, 'sequence': sequence, 'events': events, 'ring_sha256': sha256(raw).hexdigest()}


def installed_practice(path, *, rom, build):
    """Pin local exercise IDs to an enabled descriptor in the verified ROM."""
    if path is None:
        return frozenset()
    path = Path(path)
    if path.stat().st_size > 4096:
        raise ValueError('Practice manifest size limit')
    manifest = json.loads(path.read_bytes())
    if (set(manifest) != {'schema_version', 'rom_sha256', 'descriptor_address', 'exercise_ids'}
            or manifest['schema_version'] != 'helix-jev-installed-practice-v1' or manifest['rom_sha256'] != build
            or type(manifest['exercise_ids']) is not list or not manifest['exercise_ids']
            or len(set(manifest['exercise_ids'])) != len(manifest['exercise_ids'])
            or set(manifest['exercise_ids']) - EXERCISES.keys()):
        raise ValueError('Unsupported installed practice manifest')
    contents = Path(rom).read_bytes()
    if sha256(contents).hexdigest() != build:
        raise ValueError('Practice ROM hash mismatch')
    address = manifest['descriptor_address']
    if type(address) is not int or address & 3 or not 0x08000000 <= address <= 0x09ffffe0:
        raise ValueError('Practice descriptor address invalid')
    raw = contents[address - 0x08000000:address - 0x08000000 + 32]
    if len(raw) != 32:
        raise ValueError('Practice descriptor missing')
    descriptor = struct.unpack('<8I', raw)
    if descriptor != (1, 24, 856, 4, 1, 2, 65535, 1):
        raise ValueError('Practice styles unavailable in this ROM')
    return frozenset(manifest['exercise_ids'])


def validate_captures(captures):
    if type(captures) is not list or len(captures) > CAPACITY:
        raise ValueError('Replay capture bound')
    files, revisions = set(), set()
    for capture in captures:
        if (type(capture) is not dict or set(capture) != {'file', 'battle_epoch', 'revision', 'state_hash', 'wire_hex'}
                or type(capture['file']) is not str or not re.fullmatch(r'capture-0[1-8]\.ss0', capture['file'])
                or type(capture['wire_hex']) is not str or not re.fullmatch('[a-f0-9]{392}', capture['wire_hex'])):
            raise ValueError('Replay capture manifest invalid')
        before = decode_snapshot(bytes.fromhex(capture['wire_hex']))
        key = (before['battle_epoch'], before['revision'])
        if (before['status'] != 1 or any(type(capture[name]) is not int or capture[name] != before[name]
                for name in ('battle_epoch', 'revision', 'state_hash')) or capture['file'] in files or key in revisions):
            raise ValueError('Replay capture identity mismatch')
        files.add(capture['file']); revisions.add(key)
    return captures


def retained_capture(directory, *, build, event_serial):
    """Resolve one retained state for explicit isolated corpus preparation only."""
    directory = Path(directory).resolve()
    source = directory / 'replay.json'
    if source.stat().st_size > 32768:
        raise ValueError('Replay size limit')
    value = json.loads(source.read_bytes())
    if value.get('schema_version') != 'helix-jev-replay-v1' or value.get('build_id') != build:
        raise ValueError('Replay build mismatch')
    ring = decode_ring(bytes.fromhex(value['ring_hex']), build)
    event = next((r for r in ring['events'] if r['event'].event_id == f'event:{event_serial}'), None)
    if event is None:
        raise ValueError('Event was not retained')
    for capture in validate_captures(value['captures']):
        if all(capture[key] == event['before'][key] for key in ('battle_epoch', 'revision', 'state_hash')):
            path = (directory / capture['file']).resolve()
            if not path.is_relative_to(directory) or not 1 <= path.stat().st_size <= 16 * 1024 * 1024:
                raise ValueError('Retained snapshot path or size invalid')
            return {'snapshot': str(path), 'wire_hex': capture['wire_hex'],
                    'snapshot_sha256': sha256(path.read_bytes()).hexdigest(), 'event_serial': event_serial}
    return None


def comparisons_for(records, index, installed):
    comparisons, admitted = [], set()
    for record in records:
        before = record['before']
        if not index.lookup(before)['available']:
            continue
        key = (public_state_hash(before), digest(legal_candidates(before)))
        entries = index.entries.get(key, [])
        if len(entries) != 1:
            continue
        reports = {r['action_id']: r for r in entries[0]['conditions'] if r['opponent_action_assumption'] == record['observed_opponent_action']}
        event = record['event']
        if set(reports) != set(event.legal_action_ids):
            continue
        chosen = reports[event.chosen_action_id]
        if any(r['seeds'] != chosen['seeds'] or r['engine'] != chosen['engine'] or r['context'] != chosen['context'] for r in reports.values()):
            continue
        for action, report in reports.items():
            if (action == event.chosen_action_id or report['seeds'] != chosen['seeds']
                    or report['engine'] != chosen['engine'] or report['context'] != chosen['context']):
                continue
            selected_utility, alternative_utility = round(chosen['mean_utility'] * 1000), round(report['mean_utility'] * 1000)
            if alternative_utility <= selected_utility:
                continue
            move = before['battlers'][0]['moves'][int(action[-1])]
            relevant = 'practice:cautious' if move in (45, 106) else 'practice:aggressive' if move == 33 else 'practice:tactical'
            for exercise in (relevant, 'practice:tutor'):
                if exercise not in installed or len(comparisons) >= 32:
                    continue
                report_hash = digest([chosen, report])
                admitted.add(report_hash)
                comparisons.append(ReplayComparison(event_sha256=record['event_sha256'], build_sha256=event.build_sha256,
                    before_sha256=event.before_sha256, source='exact_engine', engine_report_sha256=report_hash,
                    alternative_id=action, assumed_opponent_action=record['observed_opponent_action'],
                    chosen_utility=selected_utility, alternative_utility=alternative_utility, exercise_id=exercise,
                    method='seeded_sampling', sample_count=report['sample_size'], seed_set_sha256=digest(report['seeds'])))
    return tuple(comparisons), frozenset(admitted)


def make_replay_request(ring, *, build, branch, session, index, installed):
    records = ring['events']
    if not records or not records[-1]['outcome']:
        return None
    # Only the just-completed encounter; retained older events are not mistaken
    # for the latest duel after rolling the bounded ring forward.
    battle = records[-1]['event'].battle_id
    records = [r for r in records if r['event'].battle_id == battle]
    comparisons, admitted = comparisons_for(records, index, installed)
    generated = replay_candidates(tuple(r['event'] for r in records), comparisons,
        committed_event_hashes=frozenset(r['event_sha256'] for r in records), admitted_engine_report_hashes=admitted,
        installed_exercises=installed)
    by_id = {r['event'].event_id: r for r in records}
    candidates = []
    for candidate in generated:
        facts = candidate.facts
        record = by_id[facts['event_id']]
        moves = record['before']['battlers'][0]['moves']
        own = MOVE_FACTS[moves[int(facts['chosen_action'][-1])]]
        alternative = MOVE_FACTS[moves[int(facts['alternative'][-1])]]
        enemy = MOVE_FACTS[record['before']['battlers'][1]['moves'][int(facts['assumed_opponent_action'][-1])]]
        exercise = EXERCISE_NAMES[facts['exercise_id']]
        en = f'Turn {facts["turn"] + 1}: compare {own["name_en"]} with {alternative["name_en"]}, assuming REVA uses {enemy["name_en"]}. The alternative scored higher in {facts["sample_count"]} paired engine samples; uncertainty remains. Try {exercise[0]} practice.'
        pt = f'Turno {facts["turn"] + 1}: compare {own["name_pt"]} com {alternative["name_pt"]}, supondo {enemy["name_pt"]} de REVA. A alternativa pontuou mais em {facts["sample_count"]} amostras pareadas; há incerteza. Tente o treino {exercise[1]}.'
        candidates.append(Candidate(candidate.id, facts | {'utility_scale': 1000, 'observed_loss_proves_bad_choice': False,
            'exercise_name_en': exercise[0], 'exercise_name_pt': exercise[1]}, en, pt))
    if not candidates:
        return None
    fallback = min(candidates, key=lambda c: (-c.facts['preference'], c.id)).id
    context = DecisionContext(build, 1, 'helix-replay-tutor-v1', 'public-founder', branch, session, 1,
                              ring['serial'], 'battle', battle, ring['serial'])
    return DecisionRequest.create(context, {'policy': 'Select a verified conditional comparison and an installed practice exercise. This is a manual offer only.',
        'sampling': 'paired same-engine seeds; conditional on the recorded opposing action',
        'utility': 'opponent normalized HP loss minus own normalized HP loss, plus opposing KO minus own KO',
        'observed_random_result_alone_is_not_evidence': True, 'future_rng': 'unknown'}, candidates, fallback)


class ReplayTutor:
    def __init__(self, *, build, branch, directory, journal, index, installed=frozenset(), provider=None):
        self.build, self.branch, self.directory, self.index, self.installed = build, branch, Path(directory), index, installed
        self.service = DecisionService(journal, provider)
        self.request = self.ticket = self.result = None
        self.identity = None
        self.ring = None
        self.exercise_context = None
        self.exercise_received = 0
        self.selection_history = []
        self.selection = None
        self.selection_path = Path(journal).parent / 'exercise-selection.json'
        try:
            if self.selection_path.exists() and self.selection_path.stat().st_size <= 16384:
                retained = json.loads(self.selection_path.read_bytes())
                if type(retained) is dict and retained.get('build') == build and retained.get('schema_version') == 'helix-replay-exercise-v1' and retained.get('digest') == digest(retained['record']) and valid_retained_selection(retained['record']):
                    self.selection = retained['record']
                    self.selection['phase'] = 'retained_receipt_only'  # Never re-arm from disk.
                    previous = retained.get('previous', [])
                    if type(previous) is list and len(previous) <= 8 and retained.get('previous_digest') == digest(previous) and all(valid_retained_selection(r) for r in previous):
                        self.selection_history = previous
        except (OSError, ValueError, TypeError, KeyError):
            pass
        self.session = None
        self.serial = 0
        self.view_data = {'available': False, 'reason': 'No complete verified replay comparison.'}

    def close(self):
        self.service.close()

    def refresh(self):
        path = self.directory / 'replay.json'
        if not path.exists():
            return self.view_data
        try:
            if path.stat().st_size > 32768:
                raise ValueError('Replay file size limit')
            raw = path.read_bytes()
            identity = sha256(raw).hexdigest()
            if identity != self.identity:
                self.service.invalidate()
                self.request = self.ticket = self.result = None
                self.view_data = {'available': False, 'reason': 'No complete verified replay comparison.'}
                value = json.loads(raw)
                if (set(value) != {'schema_version', 'build_id', 'session', 'ring_hex', 'captures'}
                        or value['schema_version'] != 'helix-jev-replay-v1' or value['build_id'] != self.build
                        or not re.fullmatch('[0-9a-f]{32}', value['session']) or len(value['ring_hex']) != RING_SIZE * 2
                        or type(value['captures']) is not list or len(value['captures']) > CAPACITY):
                    raise ValueError('Replay envelope mismatch')
                validate_captures(value['captures'])
                ring = decode_ring(bytes.fromhex(value['ring_hex']), self.build)
                if self.session is not None and (value['session'] != self.session or ring['serial'] < self.serial):
                    raise ValueError('Replay session changed or rolled back')
                self.session, self.serial, self.ring = value['session'], ring['serial'], ring
                self.identity = identity
                self.request = make_replay_request(ring, build=self.build, branch=self.branch, session=self.session,
                                                   index=self.index, installed=self.installed)
                if self.request:
                    self.ticket = self.service.submit(self.request)
                self.view_data['event_count'] = len(ring['events'])
            if self.request and self.result is None:
                self.result = self.service.poll(self.ticket, self.request)
            if self.result:
                selected = next((c for c in self.request.candidates if c.id == self.result.selected_id), None)
                if selected:
                    self.view_data = {'available': True, 'source': self.result.source,
                        'explanation_en': selected.explanation_en, 'explanation_pt': selected.explanation_pt,
                        'exercise_id': selected.facts['exercise_id'], 'exercise_name_en': selected.facts['exercise_name_en'],
                        'exercise_name_pt': selected.facts['exercise_name_pt'], 'sample_count': selected.facts['sample_count'],
                        'manual_access_en': 'Talk to NOA after the duel, choose Practice, then the named style. No original-duel reward is repeated.',
                        'manual_access_pt': 'Fale com NOA após o duelo, escolha Treino e o estilo indicado. A recompensa do duelo original não se repete.',
                        'effect': 'manual_offer_only', 'selected_id': selected.id,
                        'choices': [{'id': c.id, 'event_id': c.facts['event_id'], 'alternative': c.facts['alternative'],
                            'exercise_id': c.facts['exercise_id'], 'explanation_en': c.explanation_en, 'explanation_pt': c.explanation_pt}
                            for c in self.request.candidates]}
        except (ValueError, TypeError, KeyError, OSError, DecisionError):
            self.service.invalidate()
            self.request = self.ticket = self.result = None
            self.view_data = {'available': False, 'reason': 'Replay validation unavailable.'}
        if self.selection:
            self.view_data['exercise_selection'] = self.selection
            self.view_data['exercise_native_ready'] = bool(self.selection['phase'] == 'offered' and self.exercise_context
                and self.exercise_context['status'] == 1 and time.monotonic() - self.exercise_received <= 2
                and self.selection['binding'] == exercise_binding(self.exercise_context))
        return self.view_data

    def _save_selection(self):
        self.selection_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.selection_path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'schema_version': 'helix-replay-exercise-v1', 'build': self.build,
            'record': self.selection, 'digest': digest(self.selection),
            'previous': self.selection_history, 'previous_digest': digest(self.selection_history)}, sort_keys=True))
        temporary.chmod(0o600)
        temporary.replace(self.selection_path)

    def select_exercise(self, candidate_id):
        self.refresh()
        if not self.view_data.get('available') or not self.request or not self.ring:
            raise ValueError('No verified current lesson')
        if (self.selection and self.selection.get('binding') and not self.selection.get('feedback')
                and self.exercise_context and (self.exercise_context['status'] != 1 or time.monotonic() - self.exercise_received > 2)):
            raise ValueError('Return to NOA or finish the current exercise before selecting another')
        candidate = next((c for c in self.request.candidates if c.id == candidate_id), None)
        if candidate is None:
            raise ValueError('Unknown verified lesson')
        facts = candidate.facts
        record = next(r for r in self.ring['events'] if r['event'].event_id == facts['event_id'])
        comparisons, admitted = comparisons_for([record], self.index, self.installed)
        proof = next((c for c in comparisons if c.alternative_id == facts['alternative'] and c.exercise_id == facts['exercise_id']), None)
        if proof is None or proof.engine_report_sha256 not in admitted:
            raise ValueError('Engine comparison no longer verified')
        source = self.result.source if candidate.id == self.result.selected_id else 'manual'
        offer = {'eventSerial': int(facts['event_id'].split(':')[1]), 'battleEpoch': record['before']['battle_epoch'],
                 'stateHash': record['before']['state_hash'], 'eventFNV': fnv(bytes.fromhex(record['wire_hex'])),
                 'style': EXERCISES[facts['exercise_id']], 'goalSlot': int(facts['alternative'][-1]),
                 'originalSlot': int(facts['chosen_action'][-1]), 'opposedSlot': int(facts['assumed_opponent_action'][-1]),
                 'source': 1 if source == 'fixture' else 2 if source == 'openrouter' else 0,
                 'evidenceTagHex': proof.engine_report_sha256[:32]}
        if self.selection and self.selection.get('binding'):
            self.selection_history = (self.selection_history + [self.selection])[-8:]
        self.selection = {'candidate_id': candidate.id, 'event_id': facts['event_id'], 'exercise_id': facts['exercise_id'],
            'session': self.session, 'latest_serial': self.ring['serial'], 'phase': 'selected', 'offer': offer,
            'explanation_en': candidate.explanation_en, 'explanation_pt': candidate.explanation_pt,
            'source': source, 'binding': None, 'expected_stamp': None, 'feedback': None}
        self._save_selection()
        return self.selection

    def exercise_offer(self, context):
        self.exercise_feedback(context)
        selection = self.selection
        if (not selection or selection['phase'] not in ('selected', 'offered') or context['status'] != 1
                or context['latest_replay_serial'] != selection['latest_serial'] or selection['session'] != self.session):
            return None
        binding = exercise_binding(context)
        if selection['binding'] is not None and selection['binding'] != binding:
            return None
        if selection['binding'] is None:
            selection['binding'] = binding
            selection['expected_stamp'] = exercise_stamp(selection['offer'], context)
            selection['phase'] = 'offered'
            self._save_selection()
        return dict(selection['offer'])

    def observe_exercise_context(self, context):
        self.exercise_context = context
        self.exercise_received = time.monotonic()
        selection = self.selection
        if (selection and selection['phase'] == 'offered' and selection['binding']
                and selection['binding'] != exercise_binding(context)):
            # Never rebind a previous offer to a new native context implicitly.
            # Keep its identity/stamp so an in-flight practice can still report.
            selection['phase'] = 'reselect_required'
            self._save_selection()

    def exercise_feedback(self, context):
        self.observe_exercise_context(context)
        # Keep prior offered lessons through a confirmation/network race. Only
        # the receipt that native code actually committed can produce feedback.
        for selection in [self.selection, *reversed(self.selection_history)]:
            if selection and selection.get('binding') and selection.get('expected_stamp'):
                self._feedback_for(selection, context)

    def _feedback_for(self, selection, context):
        binding = selection['binding']
        if (context['receipt_version'] == 2 and context['completed'] == binding['completed'] + 1
                and context['owner_tag0'] == binding['owner_tag0'] and context['owner_tag1'] == binding['owner_tag1']
                and context['namespace_hash'] == binding['namespace_hash']
                and context['previous_exercise_stamp'] == selection['expected_stamp']
                and context['goal_slot_plus1'] == selection['offer']['goalSlot'] + 1
                and context['receipt_result'] in (1, 2, 3)):
            feedback = {'result': {1: 'requested_move_chosen', 2: 'different_move_chosen', 3: 'no_first_move_observed'}[context['receipt_result']],
                'observed_slot': context['observed_slot_plus1'] - 1 if context['observed_slot_plus1'] else None,
                'completed': context['completed'], 'stamp': context['previous_exercise_stamp'],
                'checks_decision_only': True}
            if selection.get('feedback') != feedback:
                selection['feedback'] = feedback; selection['phase'] = 'completed'
                if selection is not self.selection:
                    self.selection_history = [r for r in self.selection_history if r is not selection]
                    if self.selection and self.selection.get('binding'):
                        self.selection_history = (self.selection_history + [self.selection])[-8:]
                    self.selection = selection
                self._save_selection()


def exercise_binding(context):
    return {key: context[key] for key in ('session_tag', 'adapter_epoch', 'nonce', 'latest_replay_serial',
        'previous_exercise_stamp', 'owner_tag0', 'owner_tag1', 'completed', 'practice_crc', 'namespace_hash')}


def valid_retained_selection(record):
    try:
        keys = {'candidate_id', 'event_id', 'exercise_id', 'session', 'latest_serial', 'phase', 'offer',
                'explanation_en', 'explanation_pt', 'source', 'binding', 'expected_stamp', 'feedback'}
        if type(record) is not dict or set(record) != keys or record['exercise_id'] not in EXERCISES:
            return False
        if not re.fullmatch('[0-9a-f]{32}', record['session']) or not re.fullmatch(r'event:[1-9][0-9]*', record['event_id']):
            return False
        if any(type(record[k]) is not str or len(record[k]) > 2048 for k in ('candidate_id', 'explanation_en', 'explanation_pt', 'source')):
            return False
        offer = record['offer']
        if (type(offer) is not dict or set(offer) != {'eventSerial','battleEpoch','stateHash','eventFNV','style','goalSlot','originalSlot','opposedSlot','source','evidenceTagHex'}
                or any(type(v) is not int or not 0 <= v <= 0xffffffff for k,v in offer.items() if k != 'evidenceTagHex')
                or type(offer['evidenceTagHex']) is not str or not re.fullmatch('[0-9a-f]{32}', offer['evidenceTagHex'])
                or offer['style'] > 3 or offer['source'] > 2 or any(offer[k] > 3 for k in ('goalSlot','originalSlot','opposedSlot'))):
            return False
        if record['phase'] not in ('selected', 'offered', 'completed', 'retained_receipt_only', 'reselect_required'):
            return False
        if record['binding'] is None:
            return record['expected_stamp'] is None and record['feedback'] is None
        binding = record['binding']
        if type(binding) is not dict or set(binding) != {'session_tag', 'adapter_epoch', 'nonce', 'latest_replay_serial', 'previous_exercise_stamp', 'owner_tag0', 'owner_tag1', 'completed', 'practice_crc', 'namespace_hash'} or any(type(v) is not int or not 0 <= v <= 0xffffffff for v in binding.values()):
            return False
        if not 0 <= binding['completed'] < 65535 or exercise_stamp(record['offer'], binding) != record['expected_stamp']:
            return False
        return True
    except (KeyError, ValueError, TypeError, OverflowError, struct.error):
        return False


def fnv(raw, seed=2166136261):
    for byte in raw:
        seed = ((seed ^ byte) * 16777619) & 0xffffffff
    return seed


def exercise_stamp(offer, context):
    raw = struct.pack('<H4I4H', offer['style'], offer['eventSerial'], offer['battleEpoch'], offer['stateHash'],
        offer['eventFNV'], offer['goalSlot'], offer['originalSlot'], offer['opposedSlot'], offer['source'])
    raw += bytes.fromhex(offer['evidenceTagHex'])
    raw += struct.pack('<HII', context['completed'] + 1, context['owner_tag0'], context['owner_tag1'])
    return fnv(raw) or 1


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Resolve a verified retained replay snapshot; never launch or load an emulator.')
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--build', required=True)
    parser.add_argument('--event', type=int, required=True)
    arguments = parser.parse_args()
    print(json.dumps(retained_capture(arguments.directory, build=arguments.build, event_serial=arguments.event), indent=2))
