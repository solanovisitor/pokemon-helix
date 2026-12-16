#!/usr/bin/env python3
"""Package real expansion evidence; missing inspection/audits stay refused.

`review-template` and `instrumentation` produce pending review material only.
No command starts mGBA, changes saves, grants progress or certifies screenshots.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import difflib
from functools import lru_cache
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_agents.expansion_pipeline import (
    Capabilities, ENGINE_ADDED, ENGINE_CHANGED, ExpansionManifest, FilePin, Id,
    NativeEvidence, engine_coverage, load_catalog, read_json, require,
    validate_manifest, verify_build, verify_evidence, verify_file,
)
from genetics.adventure_package import publish
from genetics.primers import canonical

SAVE_CHECKS = ('ordinary_save_continue', 'identity_preserved', 'quests_preserved', 'coral_blocked',
               'inventory_money_preserved', 'source_seeds_unchanged')


def pin(path):
    path = Path(path).resolve()
    require(path.is_relative_to(ROOT) and path.is_file(), 'Evidence must stay inside retained workspace')
    return {'path': str(path.relative_to(ROOT)), 'sha256': sha256(path.read_bytes()).hexdigest()}


def checked_pin(value):
    item = FilePin.model_validate(value)
    return verify_file(item, ROOT)


def emit(path, value):
    path = Path(path).resolve()
    require(path.is_relative_to(ROOT), 'Keep evidence output inside retained workspace')
    publish(path, canonical(value))
    return pin(path)


def validate_plan(plan):
    require(plan.get('schema_version') == 1 and isinstance(plan.get('runs'), list) and 4 <= len(plan['runs']) <= 16,
            'Evidence plan needs four language/founder cells')
    runs = plan['runs']
    ids = [TypeAdapter(Id).validate_python(run['run_id'], strict=True) for run in runs]
    require(len(set(ids)) == len(ids), 'Duplicate native run ID')
    primaries = {Path(run['report']).resolve() for run in runs}
    require(len(primaries) == len(runs), 'Each primary report must have one independently reviewed cell')
    require(all(Path(path).resolve() in primaries for run in runs for path in run.get('support_reports', [])),
            'Every support report must also be a primary cell with its own explicit screenshot review')


def reports_for(selection):
    paths = [Path(selection['report']), *map(Path, selection.get('support_reports', []))]
    require(1 <= len(paths) <= 4 and len({p.resolve() for p in paths}) == len(paths), 'Duplicate/excessive support reports')
    reports = [read_json(path, 32*1024*1024) for path in paths]
    first = reports[0]
    for report in reports:
        require(report.get('suite') == 'helix-content-expansion-v1'
                and report.get('status') == 'passed-state-assertions-for-listed-stages',
                'Native report is partial or not an expansion run')
        require(report.get('rom_sha256') == first.get('rom_sha256')
                and report.get('elf_sha256') == first.get('elf_sha256') and report.get('seed') == first.get('seed'),
                'Support report belongs to another native history')
    require(all(path.resolve().parent == paths[0].resolve().parent for path in paths), 'Support reports must share an isolated session')
    return paths, reports


def screenshots(report):
    result = {}
    checkpoints = report.get('checkpoints')
    require(isinstance(checkpoints, list) and 1 <= len(checkpoints) <= 4096, 'Missing/bounded native checkpoints')
    for checkpoint in checkpoints:
        item = pin(checkpoint['screenshot'])
        require(item['sha256'] == checkpoint.get('screenshot_sha256'), 'Checkpoint screenshot checksum mismatch')
        require(checked_pin(item).read_bytes().startswith(b'\x89PNG\r\n\x1a\n'), 'Native capture is not PNG')
        result[item['path']] = item
    return sorted(result.values(), key=lambda item: item['path'])


def review_template(report_path, output):
    report = read_json(report_path, 32*1024*1024)
    captures = screenshots(report)
    return emit(output, {'schema_version': 1, 'status': 'pending_review', 'report': pin(report_path),
        'rom_sha256': report['rom_sha256'], 'elf_sha256': report['elf_sha256'],
        'screenshots': captures, 'missing_captures': [item['path'] for item in captures],
        'inspection_method': None, 'review_notes': None,
        'instruction': 'Inspect every exact screenshot. Only the reviewer may record passed-complete-visual-coverage and an empty missing list.'})


def save_container(path):
    """Admit raw FLASH or the strict observed mGBA 0.10.5 RTC container.

    RTC metadata is not authenticated and never proves Save/Continue. The
    complete file remains the independent auditor's input and is never changed.
    """
    raw = Path(path).read_bytes()
    if len(raw) in (65536, 131072):
        return raw, None
    require(len(raw) == 131088, 'Unknown ordinary save container size')
    tail = raw[131072:]
    require(tail[7] == 0x40 and tail[3] <= 6, 'Unknown mGBA RTC control/weekday')
    def bcd(byte):
        require(byte >> 4 <= 9 and byte & 15 <= 9, 'Invalid mGBA RTC BCD')
        return (byte >> 4)*10 + (byte & 15)
    try:
        clock = datetime(2000+bcd(tail[0]), bcd(tail[1]), bcd(tail[2]),
                         bcd(tail[4]), bcd(tail[5]), bcd(tail[6]))
        latch = datetime.fromtimestamp(int.from_bytes(tail[8:], 'little'), timezone.utc)
        require(2000 <= latch.year <= 2099, 'Unsupported RTC lastLatch epoch')
    except (ValueError, OverflowError, OSError) as error:
        raise ValueError('Invalid mGBA RTC clock') from error
    return raw[:131072], {'format': 'mgba-0.10.5-GBASavedataRTCBuffer-24h',
        'bytes': 16, 'hex': tail.hex(), 'sha256': sha256(tail).hexdigest(),
        'clock_local': clock.isoformat(), 'weekday': tail[3], 'control': tail[7],
        'last_latch_utc': latch.isoformat(),
        'source': 'https://github.com/mgba-emu/mgba/blob/0.10.5/include/mgba/internal/gba/savedata.h#L93',
        'writer': 'https://github.com/mgba-emu/mgba/blob/0.10.5/src/gba/savedata.c#L564'}


def flash_projections(saves, output):
    """Project the exact FLASH prefix only after original-save audit passes."""
    projected, provenance = [], []
    for original in saves:
        path = checked_pin(original)
        flash, rtc = save_container(path)
        if rtc is None:
            projected.append(original)
            continue
        target = Path(output)/'engine-flash-projections'/(original['sha256']+'.sav')
        target = target.resolve()
        require(target.is_relative_to(ROOT), 'Keep FLASH projection inside retained workspace')
        publish(target, flash)
        projection = pin(target)
        record = {'schema_version': 1, 'type': 'engine-flash-projection',
            'original_complete_save': original, 'original_bytes': path.stat().st_size,
            'flash_projection': projection, 'flash_bytes': len(flash), 'rtc_metadata': rtc,
            'derivation': 'Exact original bytes [0:131072]; original complete save retained unchanged.',
            'scope': 'Evidence geometry only; not a new emulator save or independent Save/Continue proof.'}
        provenance.append(emit(target.with_suffix('.json'), record))
        projected.append(projection)
    return projected, provenance


def actual_saves(reports):
    result = {}
    for report in reports:
        for save in report.get('ordinary_saves', []):
            item = pin(save['path'])
            require(item['sha256'] == save.get('sha256') and Path(save['path']).suffix == '.sav', 'Ordinary saved bytes changed')
            save_container(checked_pin(item))
            result[item['path']] = item
    require(len(result) >= 2, 'At least two retained ordinary saves are required')
    return sorted(result.values(), key=lambda item: item['path'])


@lru_cache(None)
def independent_save_auditor():
    spec = importlib.util.spec_from_file_location('expansion_independent_save_audit', ROOT/'scripts/audit-content-expansion-saves.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pair_chain(paths, reports, saves):
    require(1 <= len(paths) <= 128 and len({Path(path).resolve() for path in paths}) == len(paths),
            'Supply a bounded distinct ordinary-save audit chain')
    first = reports[0]
    seed = pin(first['seed']['path'])
    require(seed['sha256'] == first['seed']['sha256'], 'Original source seed changed')
    links, pins = [], []
    for path in paths:
        record = read_json(path, 2*1024*1024)
        require(record.get('schema') == 'helix-content-expansion-save-audit-v1' and record.get('status') == 'passed'
                and record.get('rom_sha256') == first['rom_sha256'] and record.get('elf_sha256') == first['elf_sha256'],
                'Pair audit is incomplete or belongs to another candidate')
        sources = record.get('decoder_sources', {})
        require(sources and all(pin(name)['sha256'] == checksum for name, checksum in sources.items()),
                'Independent save decoder changed; rerun the pair audit')
        endpoints = {}
        for key in ('before', 'after'):
            endpoint = record[key]['file']
            actual = pin(endpoint['path'])
            require(actual['sha256'] == endpoint.get('sha256') and endpoint == record['inputs'][key]
                    and checked_pin(actual).stat().st_size == endpoint.get('bytes'), 'Pair audit saved bytes changed')
            build = record['builds'][key]
            require(pin(build['path'])['sha256'] == build.get('sha256'), 'Pair audit native build metadata changed')
            endpoints[key] = actual
        # Decode the actual save bytes again with the separately maintained
        # reader, instead of trusting a JSON status or supplied snapshot alone.
        audit_options = {}
        if record.get('encounter_report') is not None:
            encounter = record['encounter_report']
            require(pin(encounter['path'])['sha256'] == encounter.get('sha256'),
                    'Independent encounter report changed; rerun the pair audit')
            audit_options['encounter_report'] = encounter['path']
        recomputed = independent_save_auditor().audit(record['before']['file']['path'], record['after']['file']['path'],
            record['builds']['before']['path'], record['builds']['after']['path'], record['effect'], **audit_options)
        require(all(record.get(key) == value for key, value in recomputed.items()), 'Independent save audit no longer reproduces')
        links.append((endpoints['before']['sha256'], endpoints['after']['sha256']))
        pins.append(pin(path))
    reachable = {seed['sha256']}
    for _ in range(len(links)):
        reachable.update(after for before, after in links if before in reachable)
    require(all(item['sha256'] in reachable for item in saves), 'Ordinary-save audit chain does not reach every report save')
    require(all(before in reachable for before, _ in links), 'Pair audit includes a disconnected history')
    return pins


def save_review_template(args):
    paths, reports = reports_for({'report': str(args.report), 'support_reports': list(map(str, args.support_report))})
    saves = actual_saves(reports)
    audits = pair_chain(args.pair_audit, reports, saves)
    checks = {key: False for key in SAVE_CHECKS}
    kinds = {effect.get('kind') for report in reports for effect in report.get('device_effects', [])}
    require(len(kinds) <= 1 and kinds <= {'hp', 'pp'}, 'Save review spans incompatible installed branches')
    resolution = next(iter(kinds)) if kinds else None
    if resolution:
        checks['selected_effect_only'] = False
    return emit(args.output, {'schema_version': 1, 'status': 'pending_review', 'passed': False,
        'rom_sha256': reports[0]['rom_sha256'], 'elf_sha256': reports[0]['elf_sha256'],
        'reports': [pin(path) for path in paths], 'ordinary_saves': saves, 'pair_audits': audits,
        'checks': checks, 'field_resolution': resolution, 'diagnostics_resolved': False,
        'inspection_method': None, 'review_notes': None,
        'instruction': 'Pairwise bytes were independently decoded; they do not prove GUI Continue, blocked CORAL or input causality. Review actual reports and images, then explicitly record only established checks and passed-operator-save-review.'})


def save_audit(args):
    review = read_json(args.input)
    require(review.get('status') == 'passed-operator-save-review' and review.get('passed') is True
            and isinstance(review.get('inspection_method'), str) and review['inspection_method'].strip(),
            'Save/Continue needs an explicit completed operator review')
    paths = [checked_pin(item) for item in review.get('reports', [])]
    require(paths, 'Save review lacks bound native reports')
    paths, reports = reports_for({'report': str(paths[0]), 'support_reports': list(map(str, paths[1:]))})
    saves = actual_saves(reports)
    require(review.get('ordinary_saves') == saves and review.get('rom_sha256') == reports[0]['rom_sha256']
            and review.get('elf_sha256') == reports[0]['elf_sha256'], 'Save review does not bind actual reports/build/saves')
    require(all(review.get('checks', {}).get(key) is True for key in SAVE_CHECKS), 'Ordinary-save operator review is incomplete')
    if any(report.get('diagnostics') for report in reports):
        require(review.get('diagnostics_resolved') is True, 'Native diagnostics need explicit resolution')
    if review.get('field_resolution'):
        require(review['field_resolution'] in ('hp', 'pp') and review['checks'].get('selected_effect_only') is True,
                'Selected field effect lacks explicit review')
    pair_chain([checked_pin(item) for item in review.get('pair_audits', [])], reports, saves)
    result = dict(review, status='passed-combined-save-audit', operator_review=pin(args.input))
    result.pop('instruction', None)
    return emit(args.output, result)


def stage_coverage(reports, kind):
    stages = Counter(stage for report in reports for stage in report.get('completed_stages', []))
    require(stages['boot'] and all(isinstance(stage, str) for stage in stages), 'Native boot stage missing')
    required = {'pending', 'trial-talo', 'trial-brisa'} if kind == 'battle_kits' else {
        'compare-cancel', 'field-pending', 'install-cancel', 'install', 'injure', 'use-cancel', 'use', 'replay'}
    require(required <= stages.keys(), 'Missing actual completed stages: '+','.join(sorted(required-stages.keys())))
    coverage = {'cancel', 'resume', 'replay', 'ordinary-save-continue', 'identity-preserved', 'coral-blocked'}
    resolution = None
    if kind == 'battle_kits':
        results = [item for report in reports for item in report.get('trial_results', [])]
        require(len(results) >= 3 and {item['kit'] for item in results} == {4, 5},
                'Need both kits and one actual repeated trial to establish replay')
        for item in results:
            require(item.get('outcome') in (1, 2, 3) and isinstance(item.get('receipt'), list)
                    and item['receipt'][0] in (0xA1, 0xA3, 0xA5, 0xA7), 'Invalid actual trial result')
        snapshots = [item['snapshot'] for report in reports for item in report.get('opponent_turns', [])]
        if any(snapshot.get('turn', 0) > 0 for snapshot in snapshots):
            coverage.add('later-turn')
    else:
        effects = [item for report in reports for item in report.get('device_effects', [])]
        kinds = {item.get('kind') for item in effects}
        require(len(kinds) == 1 and kinds <= {'hp', 'pp'}, 'One native history must have exactly one installed resolution')
        resolution = next(iter(kinds))
        cancellations = [item for item in effects if item.get('cancelled') is True]
        applied = [item for item in effects if item.get('cancelled') is False]
        require(cancellations and len(applied) >= 2, 'Need actual cancellation, use and replay device records')
        require(all(item['before'] == item['after'] and item['receipt_before'] == item['receipt_after'] for item in cancellations),
                'Cancelled device effect changed state')
        require(any((item['after']['hp'] > item['before']['hp']) if resolution == 'hp'
                    else any(a > b for a, b in zip(item['after']['pp'], item['before']['pp'])) for item in applied),
                'No actual useful HP/PP recovery was measured')
        require(any(item['receipt_before'] == item['receipt_after'] for item in applied), 'No installed device replay was observed')
        require(all(item['after']['pp'] == item['before']['pp'] if resolution == 'hp'
                    else item['after']['hp'] == item['before']['hp'] for item in applied), 'Device changed the unselected resource')
        coverage.update(('equipment-choice', 'world-effect'))
    return sorted(coverage), resolution


def package(args):
    manifest = ExpansionManifest.read(args.manifest)
    capabilities = Capabilities.read(args.capabilities)
    validation = validate_manifest(manifest, capabilities, load_catalog(args.catalog))
    build = verify_build(args.candidate / 'build.json', manifest, validation)
    native = read_json(args.candidate / 'build/build.json', 8*1024*1024)
    require(native.get('rom_sha256') == build['rom']['sha256'] and native.get('elf_sha256') == build['elf']['sha256'],
            'Native metadata and adapter receipt differ')
    plan = read_json(args.plan)
    validate_plan(plan)
    output = args.output.resolve()
    require(output.is_relative_to(ROOT), 'Keep packaged evidence in retained workspace')
    runs = []
    for selection in plan['runs']:
        paths, reports = reports_for(selection)
        primary = reports[0]
        run_id = selection['run_id']
        require(primary['rom_sha256'] == build['rom']['sha256'] and primary['elf_sha256'] == build['elf']['sha256'],
                'Native report is from another candidate')
        language = 'pt' if primary.get('language') == 1 else 'en'
        require(type(primary.get('language')) is int and primary['language'] in (0, 1), 'Unknown native language')
        states = [checkpoint['state'] for checkpoint in primary['checkpoints']]
        require(any(state.get('settings', {}).get('language') == primary['language'] for state in states),
                'No checkpoint rendered the declared language')
        founders = {state['helix']['recipe'] for state in states}
        require(len(founders) == 1 and founders <= {1, 2}, 'Unknown or changed founder')
        founder = 'nautil' if next(iter(founders)) == 1 else 'ferro'
        captures = screenshots(primary)
        saves = actual_saves(reports)
        coverage, resolution = stage_coverage(reports, manifest.kind)
        visual_pin = pin(selection['visual_review'])
        visual = read_json(selection['visual_review'])
        require(visual.get('status') == 'passed-complete-visual-coverage' and visual.get('missing_captures') == []
                and visual.get('report') == pin(paths[0]) and visual.get('screenshots') == captures,
                'Every primary screenshot requires explicit exact-report visual inspection')
        require(visual.get('rom_sha256') == primary['rom_sha256'] and visual.get('elf_sha256') == primary['elf_sha256']
                and isinstance(visual.get('inspection_method'), str) and visual['inspection_method'].strip(),
                'Visual review lacks exact build or inspection method')
        save_audit_pin = pin(selection['save_audit'])
        audit = read_json(selection['save_audit'])
        report_pins = [pin(path) for path in paths]
        require(audit.get('passed') is True and audit.get('rom_sha256') == primary['rom_sha256']
                and audit.get('elf_sha256') == primary['elf_sha256'] and audit.get('reports') == report_pins
                and audit.get('ordinary_saves') == saves, 'Independent save audit does not bind actual reports/saves')
        checks = audit.get('checks', {})
        require(all(checks.get(key) is True for key in SAVE_CHECKS), 'Independent ordinary-save audit is incomplete')
        if any(report.get('diagnostics') for report in reports):
            require(audit.get('diagnostics_resolved') is True, 'Retained diagnostics need explicit resolved-state audit')
        if resolution:
            require(audit.get('field_resolution') == resolution and checks.get('selected_effect_only') is True,
                    'Save audit does not verify the selected native field effect')
        projected_saves, projection_records = flash_projections(saves, output)
        binding = {'run_id': run_id, 'rom_sha256': primary['rom_sha256'], 'elf_sha256': primary['elf_sha256']}
        state = {**binding, 'passed': True, 'ordinary_save_continue': True, 'ordinary_saves': projected_saves,
                 'original_complete_saves': saves, 'engine_flash_projection_records': projection_records,
                 'save_scope': 'Save/Continue and independent audits concern original complete saves; RTC containers use explicitly linked FLASH-only projections for frozen gate geometry.',
                 'reports': report_pins, 'independent_save_audit': save_audit_pin,
                 'field_resolution': resolution, 'coverage': coverage,
                 'coverage_scope': 'shared-session stateful route; language-specific presentation in primary report' if len(paths)>1
                                   else 'one independently retained native route'}
        state_pin = emit(output / (run_id+'-state.json'), state)
        visual_wrapper = {**binding, 'status': 'passed-complete-visual-coverage', 'missing_captures': [],
                          'screenshots': captures, 'explicit_inspection': visual_pin}
        wrapped_visual = emit(output / (run_id+'-visual.json'), visual_wrapper)
        runs.append({**{key: value for key, value in {'run_id': run_id, 'founder': founder, 'language': language,
            'state_assertions': state_pin, 'visual_review': wrapped_visual, 'screenshots': captures,
            'ordinary_saves': projected_saves, 'coverage': coverage, 'resolution': resolution}.items()}})
    evidence = {'schema_version': 1, 'mode': 'mgba_exact_rom', 'status': 'verified', 'manifest_sha256': manifest.sha256,
                'rom_sha256': build['rom']['sha256'], 'elf_sha256': build['elf']['sha256'], 'runs': runs,
                'predecessor_continuity': pin(plan['predecessor_continuity']) if plan.get('predecessor_continuity') else None,
                'engine_evidence': pin(plan['engine_evidence']) if plan.get('engine_evidence') else None}
    # Reuse the release gate. Atomic immutable output is left only after all
    # wrappers are backed by real reports, explicit review and actual save audits.
    parsed = NativeEvidence.model_validate_json(canonical(evidence))
    envelope = output / 'evidence.json'
    output.mkdir(parents=True, exist_ok=True)
    temporary = output / 'evidence-validation-input.json'
    require(not temporary.exists(), 'Do not overwrite an earlier validation input')
    with temporary.open('xb') as stream:
        stream.write(canonical(parsed.model_dump(mode='json')))
    try:
        verify_evidence(temporary, manifest, build)
        emit(envelope, parsed.model_dump(mode='json'))
    finally:
        temporary.unlink()
    result = verify_evidence(envelope, manifest, build)
    emit(output / 'packaging-verification.json', result)
    return {'evidence': str(envelope), 'verification': result}


def source_inventory(candidate, destination):
    candidate = Path(candidate).resolve()
    native = read_json(candidate / 'build/build.json', 8*1024*1024)
    source = read_json(candidate / 'source/manifest.json')
    require(source.get('source_identity_sha256') == native.get('source_identity_sha256'), 'Source snapshot differs from compiled metadata')
    import hack_common
    previous = hack_common.GAME
    try:
        hack_common.GAME = candidate / 'game'
        require(hack_common.source_identity() == source, 'Native source no longer matches its compiled snapshot')
    finally:
        hack_common.GAME = previous
    names = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', 'src', 'include', 'data'],
                                    cwd=candidate / 'game').decode().split('\x00')
    names = sorted(set(name for name in names if name))
    require(len(names) <= 16384, 'Engine source projection exceeds bounded inventory')
    files = {name: pin(candidate / 'game' / name) for name in names}
    document = {'schema_version': 1, 'source_identity_sha256': source['source_identity_sha256'],
                'projection': 'complete Git tracked and untracked src/include/data inputs; generated ignored assets are bound by build source archive',
                'files': files}
    return emit(destination, document), document


def native_build_projection(candidate, destination, source_sha256):
    """Keep exact build identity without copying its multi-MiB symbol table."""
    original = Path(candidate) / 'build/build.json'
    native = read_json(original, 8*1024*1024)
    require(native.get('exit_code') == 0 and native.get('source_identity_sha256') == source_sha256,
            'Native build projection lacks a successful verified source identity')
    artifacts = {}
    for name, key in (('pokeemerald.gba', 'rom_sha256'), ('pokeemerald.elf', 'elf_sha256')):
        artifact = native.get('artifacts', {}).get(name, {})
        path = Path(artifact['path']).resolve()
        require(path.is_file() and path.stat().st_size <= 128*1024*1024, 'Native artifact byte budget exceeded')
        actual = pin(path)
        require(actual['sha256'] == artifact.get('sha256') == native.get(key),
                'Original native metadata/artifact checksum differs')
        artifacts[name] = artifact
    projection = {key: native[key] for key in ('rom_sha256', 'elf_sha256', 'source_identity_sha256',
        'test_only', 'base_rom_sha256', 'exit_code', 'game_revision') if key in native}
    projection.update(artifacts=artifacts, original_metadata=pin(original),
        projection='Exact native gate fields; original symbol table retained in pinned complete metadata')
    return emit(destination, projection), projection


def instrumentation(args):
    output = args.output.resolve()
    require(output.is_relative_to(ROOT), 'Retain instrumentation review inside workspace')
    before_pin, before = source_inventory(args.target, output / 'target-source.json')
    after_pin, after = source_inventory(args.proof, output / 'proof-source.json')
    target_build_pin, target_build = native_build_projection(args.target, output / 'target-build.json', before['source_identity_sha256'])
    proof_build_pin, proof_build = native_build_projection(args.proof, output / 'proof-build.json', after['source_identity_sha256'])
    left, right = before['files'], after['files']
    changed = {name for name in left.keys() & right.keys() if left[name]['sha256'] != right[name]['sha256']}
    added, removed = right.keys()-left.keys(), left.keys()-right.keys()
    require(changed == ENGINE_CHANGED and added == ENGINE_ADDED and not removed,
            'Instrumentation extends beyond the explicitly reviewed source allowlist')
    chunks = []
    for name in sorted(changed | added):
        old = checked_pin(left[name]).read_text().splitlines(keepends=True) if name in left else []
        new = checked_pin(right[name]).read_text().splitlines(keepends=True)
        chunks.extend(difflib.unified_diff(old, new, fromfile='target/'+name, tofile='proof/'+name))
    patch_path = output / 'instrumentation.patch'
    publish(patch_path, ''.join(chunks).encode())
    review = {'schema_version': 1, 'status': 'pending_review', 'passed': False,
              'scope': 'construct-record-suppress-fixture-rewards-only', 'changed_files': sorted(changed), 'added_files': sorted(added),
              'target_source_inventory_sha256': before_pin['sha256'], 'proof_source_inventory_sha256': after_pin['sha256'],
              'patch': pin(patch_path), 'review_notes': None,
              'instruction': 'Review the exact diff. No mechanical change beyond fixture construction, recording and scoped reward suppression is admitted.'}
    review_pin = emit(output / 'instrumentation-review-pending.json', review)
    engine = {'mode': 'derived_native_fixture', 'passed': False, 'coverage': [],
              'target_rom_sha256': target_build['rom_sha256'],
              'target_elf_sha256': target_build['elf_sha256'],
              'target_build': target_build_pin, 'proof_build': proof_build_pin,
              'fixture_manifest': pin(args.proof/'fixture.json'), 'target_source_inventory': before_pin,
              'proof_source_inventory': after_pin, 'instrumentation_review': review_pin,
              'state_assertions': None, 'visual_review': None}
    emit(output / 'engine-audit-pending.json', engine)
    return {'status': 'pending_review', 'output': str(output), 'changed_files': sorted(changed), 'added_files': sorted(added)}


def engine_audit(args):
    value = read_json(args.input)
    require(value.get('mode') == 'derived_native_fixture', 'Start with a prepared derived-engine audit')
    value['instrumentation_review'] = pin(args.review)
    value['state_assertions'] = pin(args.state)
    value['visual_review'] = pin(args.visual)
    state = read_json(args.state)
    require(state.get('passed') is True and isinstance(state.get('coverage'), list), 'Actual engine state audit must supply passed coverage')
    value['coverage'] = state['coverage']
    value['passed'] = True
    # Evaluate before immutable publication; pending review never becomes passed
    # because a file was merely named on the command line.
    output = args.output.resolve()
    require(output.is_relative_to(ROOT), 'Keep engine audit output inside retained workspace')
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name+'.validation-input')
    require(not temporary.exists(), 'Do not overwrite an earlier failed audit diagnostic')
    with temporary.open('xb') as stream:
        stream.write(canonical(value))
    try:
        engine_coverage(FilePin.model_validate(pin(temporary)),
            SimpleNamespace(rom_sha256=value['target_rom_sha256'], elf_sha256=value['target_elf_sha256']), ROOT)
        result = emit(output, value)
    finally:
        temporary.unlink()
    return {'status': 'verified-derived-engine-provenance', 'engine_evidence': result,
            'candidate_gameplay': 'requires separate exact-ROM ordinary routes'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='command', required=True)
    p = subs.add_parser('package')
    for key in ('manifest', 'capabilities', 'catalog', 'candidate', 'plan', 'output'):
        p.add_argument('--'+key, type=Path, required=True)
    r = subs.add_parser('review-template')
    r.add_argument('--report', type=Path, required=True); r.add_argument('--output', type=Path, required=True)
    s = subs.add_parser('save-review-template')
    s.add_argument('--report', type=Path, required=True)
    s.add_argument('--support-report', type=Path, action='append', default=[])
    s.add_argument('--pair-audit', type=Path, action='append', required=True)
    s.add_argument('--output', type=Path, required=True)
    a = subs.add_parser('save-audit')
    a.add_argument('--input', type=Path, required=True); a.add_argument('--output', type=Path, required=True)
    i = subs.add_parser('instrumentation')
    for key in ('target', 'proof', 'output'):
        i.add_argument('--'+key, type=Path, required=True)
    e = subs.add_parser('engine-audit')
    for key in ('input', 'review', 'state', 'visual', 'output'):
        e.add_argument('--'+key, type=Path, required=True)
    args = parser.parse_args()
    functions = {'package': package, 'instrumentation': instrumentation, 'engine-audit': engine_audit,
                 'review-template': lambda a: review_template(a.report, a.output),
                 'save-review-template': save_review_template, 'save-audit': save_audit}
    print(json.dumps(functions[args.command](args), indent=2))


if __name__ == '__main__':
    main()
