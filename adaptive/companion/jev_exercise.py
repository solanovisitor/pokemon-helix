"""Explicit replay exercise offers; transport never starts or plays practice."""
from __future__ import annotations

import asyncio
from hashlib import sha256
import json
import logging
import re
import struct
import time

MAGIC = 0x3158454A
LEASE_MAGIC = 0x314C5845
DESCRIPTOR = (MAGIC, 1, 64, 96, 16, 60, 92, 56, 44, 60, 68, 0, 0, 0, 0, 0)
WIRE_LIMIT = 512
LOG = logging.getLogger(__name__)
CLOSE_VALIDATION_REASONS = frozenset({
    'exercise_wire_framing', 'exercise_wire_identity', 'exercise_transport_rollback',
    'exercise_native_lease_mismatch', 'exercise_context_rollback', 'exercise_reused_context',
    'exercise_feedback_bound', 'exercise_context_length', 'exercise_context_identity',
    'exercise_context_fields', 'exercise_receipt_fields', 'exercise_legacy_receipt_fields',
    'exercise_offer_schema', 'exercise_offer_integer', 'exercise_offer_unavailable',
})


def fnv(raw):
    value = 2166136261
    for byte in raw:
        value = ((value ^ byte) * 16777619) & 0xffffffff
    return value


def decode_context(raw: bytes) -> dict:
    if type(raw) is not bytes or len(raw) != 64:
        raise ValueError('exercise_context_length')
    seq, magic, version, size = struct.unpack_from('<IIHH', raw)
    if not seq or seq & 1 or struct.unpack_from('<I', raw, 60)[0] != seq or (magic, version, size) != (MAGIC, 1, 64):
        raise ValueError('exercise_context_identity')
    names = ('session_tag', 'adapter_epoch', 'nonce', 'latest_replay_serial',
             'previous_exercise_stamp', 'owner_tag0', 'owner_tag1')
    context = dict(zip(names, struct.unpack_from('<7I', raw, 12)))
    context['completed'], context['status'] = struct.unpack_from('<2H', raw, 40)
    context.update(zip(('practice_crc', 'namespace_hash', 'frame'), struct.unpack_from('<3I', raw, 44)))
    context.update(zip(('receipt_result', 'goal_slot_plus1', 'observed_slot_plus1', 'receipt_version'), raw[56:60]))
    if (not context['session_tag'] or not context['adapter_epoch'] or not context['nonce']
            or context['status'] not in (0, 1) or context['receipt_version'] not in (0, 1, 2)
            or context['receipt_result'] > 3 or context['goal_slot_plus1'] > 4
            or context['observed_slot_plus1'] > 4):
        raise ValueError('exercise_context_fields')
    if context['receipt_version'] == 2:
        result, goal, observed = (context[k] for k in ('receipt_result', 'goal_slot_plus1', 'observed_slot_plus1'))
        if (result == 0 and (goal or observed) or result and (not goal or not context['completed'])
                or result == 1 and observed != goal or result == 2 and (not observed or observed == goal)
                or result == 3 and observed):
            raise ValueError('exercise_receipt_fields')
    elif any(raw[56:59]):
        raise ValueError('exercise_legacy_receipt_fields')
    return context | {'sequence': seq, 'raw_hex': raw.hex(), 'context_sha256': sha256(raw).hexdigest()}


def construct_offer(context: dict, selection: dict) -> bytes:
    """Validate the selected, already verified event; native code checks its ring."""
    context = decode_context(bytes.fromhex(context['raw_hex']))
    required = {'eventSerial', 'stateHash', 'eventFNV', 'style', 'goalSlot',
                'originalSlot', 'opposedSlot', 'source', 'evidenceTagHex'}
    if type(selection) is not dict or set(selection) not in (required | {'epoch'}, required | {'battleEpoch'}):
        raise ValueError('exercise_offer_schema')
    if any(type(value) is not int or not 0 <= value <= 0xffffffff
           for key, value in selection.items() if key != 'evidenceTagHex'):
        raise ValueError('exercise_offer_integer')
    serial = selection['eventSerial']
    evidence = selection['evidenceTagHex']
    if (context['status'] != 1 or context['completed'] == 65535
            or not 0 < serial <= context['latest_replay_serial']
            or context['latest_replay_serial'] - serial >= 8
            or selection['style'] > 3 or selection['source'] > 2
            or any(selection[key] > 3 for key in ('goalSlot', 'originalSlot', 'opposedSlot'))
            or selection['goalSlot'] == selection['originalSlot']
            or type(evidence) is not str or not re.fullmatch('[a-f0-9]{32}', evidence)
            or not any(bytes.fromhex(evidence))):
        raise ValueError('exercise_offer_unavailable')
    raw = bytearray(96)
    struct.pack_into('<IIHH', raw, 0, 2, MAGIC, 1, 96)
    raw[12:42] = bytes.fromhex(context['raw_hex'])[12:42]
    struct.pack_into('<H4I4H', raw, 42, selection['style'], serial,
                     selection.get('battleEpoch', selection.get('epoch')),
                     selection['stateHash'], selection['eventFNV'], selection['goalSlot'],
                     selection['originalSlot'], selection['opposedSlot'], selection['source'])
    raw[68:84] = bytes.fromhex(evidence)
    struct.pack_into('<I', raw, 92, 2)
    return bytes(raw)


class ExerciseTransport:
    """Single explicit session; callbacks run on the host, outside the emulator."""
    def __init__(self, build, session, selection_callback=None, feedback_callback=None, context_callback=None):
        if not re.fullmatch('[a-f0-9]{64}', build) or not re.fullmatch('[a-f0-9]{32}', session):
            raise ValueError('exercise_transport_identity')
        self.build, self.session = build, session
        self.selection_callback = selection_callback or (lambda context: None)
        self.feedback_callback = feedback_callback or (lambda context: None)
        self.context_callback = context_callback or (lambda context: None)
        self.active = None
        self.last_epoch = 0
        self.feedback_seen = set()
        self.last_close = None
        self.clear()

    def clear(self):
        self.epoch = self.last_frame = self.last_sequence = self.last_native_frame = None
        self.context = self.last_response = None
        self.last_publication_raw = self.observed_publication = None
        self.ignored_duplicates = 0

    def ingest(self, line):
        if type(line) is not bytes or not 0 < len(line) <= WIRE_LIMIT or not line.endswith(b'\n') or b'\n' in line[:-1]:
            raise ValueError('exercise_wire_framing')
        p = line[:-1].decode('ascii').split('|')
        if (len(p) not in (6, 7) or p[0] != 'JEX1' or p[1] not in ('CONTEXT', 'IDLE')
                or p[2] != self.build or p[3] != self.session
                or not re.fullmatch('[0-9]{1,10}', p[4]) or not re.fullmatch('[0-9]{1,10}', p[5])
                or p[1] == 'IDLE' and len(p) != 6
                or p[1] == 'CONTEXT' and (len(p) != 7 or not re.fullmatch('[a-f0-9]{128}', p[6]))):
            raise ValueError('exercise_wire_identity')
        epoch, frame = int(p[4]), int(p[5])
        if (not 0 < epoch <= 0xffffffff or not 0 <= frame <= 0xffffffff
                or self.epoch not in (None, epoch) or self.epoch is None and epoch <= self.last_epoch
                or self.last_frame is not None and frame <= self.last_frame):
            raise ValueError('exercise_transport_rollback')
        self.epoch, self.last_frame = epoch, frame
        if p[1] == 'IDLE':
            self.context = self.last_response = None
            return None
        publication = bytes.fromhex(p[6])
        context = decode_context(publication)
        if context['session_tag'] != fnv(self.session.encode()) or context['adapter_epoch'] != epoch:
            raise ValueError('exercise_native_lease_mismatch')
        self.observed_publication = dict(sequence=context['sequence'], frame=context['frame'],
            exact_duplicate=publication == self.last_publication_raw)
        if (self.last_sequence is not None and context['sequence'] < self.last_sequence
                or self.last_native_frame is not None and context['frame'] < self.last_native_frame):
            raise ValueError('exercise_context_rollback')
        if context['sequence'] == self.last_sequence:
            if publication != self.last_publication_raw:
                raise ValueError('exercise_context_rollback')
            # Render callbacks can outpace Main's native publication. Exact
            # duplicates are inert: do not refresh native freshness, notify a
            # callback, select, emit, clear or rearm an offer.
            self.ignored_duplicates += 1
            if self.ignored_duplicates == 1:
                LOG.warning('%s', json.dumps(dict(event='JEX1_duplicate_ignored',
                    epoch=epoch, emulator_frame=frame, native_frame=context['frame'],
                    sequence=context['sequence'], exact_duplicate=True), sort_keys=True))
            return None
        if self.context is not None:
            before = bytes.fromhex(self.context['raw_hex'])
            after = bytes.fromhex(context['raw_hex'])
            if context['nonce'] < self.context['nonce'] or (context['nonce'] == self.context['nonce']
                    and (before[12:52] != after[12:52] or before[56:60] != after[56:60])):
                raise ValueError('exercise_reused_context')
        self.last_sequence, self.last_native_frame = context['sequence'], context['frame']
        self.last_publication_raw = publication
        self.context = context
        self.context_callback(dict(context))
        if context['receipt_version'] == 2 and context['receipt_result']:
            identity = tuple(context[k] for k in ('owner_tag0', 'owner_tag1', 'namespace_hash', 'completed', 'previous_exercise_stamp'))
            if identity not in self.feedback_seen:
                if len(self.feedback_seen) >= 128:
                    raise ValueError('exercise_feedback_bound')
                self.feedback_callback(dict(context))
                self.feedback_seen.add(identity)
        selection = self.selection_callback(dict(context)) if context['status'] == 1 else None
        prefix = f'JEX1|{{kind}}|{self.build}|{self.session}|{epoch}|'
        if selection is None:
            response = (prefix.format(kind='CLEAR') + str(context['nonce']) + '\n').encode()
        else:
            offer = construct_offer(context, selection)
            response = (prefix.format(kind='OFFER') + str(context['frame']) + '|' + offer.hex() + '\n').encode()
        identity = (context['nonce'], response.split(b'|')[-1])
        if identity == self.last_response:
            return None
        self.last_response = identity
        return response

    async def connection(self, reader, writer):
        if self.active is not None:
            writer.close(); await writer.wait_closed(); return
        self.active = writer
        self.clear()
        phase, reason = 'read', 'connection_exit'
        try:
            while True:
                phase = 'read'
                line = await asyncio.wait_for(reader.readline(), 1)
                if not line:
                    reason = 'peer_eof'
                    break
                phase = 'ingest'
                response = self.ingest(line)
                if response:
                    phase = 'write'
                    writer.write(response)
                    await asyncio.wait_for(writer.drain(), .25)
        except TimeoutError:
            reason = 'timeout_' + phase
        except UnicodeError:
            reason = 'wire_encoding'
        except ValueError as error:
            reason = str(error) if str(error) in CLOSE_VALIDATION_REASONS else 'value_error'
        except ConnectionError:
            reason = 'connection_error'
        except asyncio.LimitOverrunError:
            reason = 'wire_limit'
        finally:
            # One bounded metadata record per closed connection; never log wire
            # payloads, replay explanations, owner tags or callback exceptions.
            context = self.context or {}
            observed = self.observed_publication or {}
            self.last_close = dict(event='JEX1_close', reason=reason, phase=phase,
                at_unix_ms=int(time.time() * 1000), epoch=self.epoch,
                emulator_frame=self.last_frame, native_frame=self.last_native_frame,
                sequence=self.last_sequence, nonce=context.get('nonce'),
                native_status=context.get('status'), received_sequence=observed.get('sequence'),
                received_native_frame=observed.get('frame'),
                exact_duplicate=observed.get('exact_duplicate'), ignored_duplicates=self.ignored_duplicates)
            LOG.warning('%s', json.dumps(self.last_close, sort_keys=True))
            self.last_epoch = max(self.last_epoch, self.epoch or 0)
            self.clear(); self.active = None
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
