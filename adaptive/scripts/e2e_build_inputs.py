"""Validate explicit portable build inputs before E2E processes or map reads."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess


def observer_gdb(manifest, legacy_toolchain):
    """An explicit manifest toolchain never falls back to a private default."""
    configured = manifest.get('source_build', {}).get('toolchain')
    toolchain = Path(configured) if configured is not None else Path(legacy_toolchain)
    if configured is not None and not toolchain.is_absolute():
        raise ValueError('Portable E2E toolchain must be absolute')
    binary = toolchain / 'bin' / 'arm-none-eabi-gdb'
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError('E2E ARM gdb missing or not executable: ' + str(binary))
    return binary


def validate_source_reference(manifest):
    """Recheck an adopted source reference; copied ROM provenance is separate."""
    mode = manifest.get('source_build', {}).get('mode')
    if mode not in ('clean_build', 'adopt_existing'):
        return None # Earlier manifests retain their existing snapshot contract.
    try:
        checkout = Path(manifest['source_checkout'])
        snapshot = Path(manifest['jev_source_snapshot'])
        if not checkout.is_absolute() or not snapshot.is_absolute():
            raise ValueError('Portable source reference paths must be absolute')
        checkout = checkout.resolve(strict=True)
        record = json.loads((snapshot / 'manifest.json').read_text())
        if (record.get('reference_only') is not True
            or Path(record['source_checkout']).resolve(strict=True) != checkout
            or (snapshot.parent / 'game').resolve(strict=True) != checkout
            or record.get('game_revision') != manifest['game_revision']
            or record.get('source_identity_sha256') != manifest['source_identity_sha256']):
            raise ValueError('Portable source reference binding differs')
        def git(*args):
            return subprocess.check_output(['git', '-C', str(checkout), *args], text=True).strip()
        if (Path(git('rev-parse', '--show-toplevel')).resolve() != checkout
            or git('rev-parse', 'HEAD') != manifest['game_revision']
            or git('status', '--porcelain=v1', '--untracked-files=all')):
            raise ValueError('Portable source checkout changed since adoption')
        identity = {'game_revision': manifest['game_revision'],
                    'tracked_patch_sha256': hashlib.sha256(b'').hexdigest(), 'untracked_files': {}}
        if hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest() != manifest['source_identity_sha256']:
            raise ValueError('Portable source identity digest differs')
        return checkout
    except (OSError, KeyError, TypeError, json.JSONDecodeError, subprocess.CalledProcessError) as error:
        raise ValueError('Portable source reference is unavailable or invalid') from error


def candidate_game_source(manifest):
    verified = validate_source_reference(manifest)
    game = verified or Path(manifest['jev_source_snapshot']).parent / 'game'
    if not (game / 'data/layouts/layouts.json').is_file():
        raise ValueError('Exact candidate map sources missing')
    return game
