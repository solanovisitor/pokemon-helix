#!/usr/bin/env python3
"""Validate/export the bounded garden fixture; never install or promote a build."""
from pathlib import Path
import argparse
from hashlib import sha256
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_agents.expansion_contract import validate_expansion, native_outputs, check_native


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', type=Path, default=ROOT/'data/expansions/helix-quiet-garden-v2.json')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--check-native', action='store_true')
    args = parser.parse_args()
    data = json.loads(args.fixture.read_text())
    report = validate_expansion(data)
    outputs = native_outputs(data)
    if args.check_native:
        check_native(data, ROOT/'game')
    canonical = (json.dumps(data,sort_keys=True,separators=(',',':'))+'\n').encode()
    manifest = {'schema_version':1,'status':'fixture-only','expansion_id':data['expansion_id'],
                'content_sha256':sha256(canonical).hexdigest(),'budget':report,
                'native_checked':args.check_native,'files':{path:sha256(blob).hexdigest() for path,blob in outputs.items()}}
    outputs = {f'native/{path}':blob for path,blob in outputs.items()}
    outputs['fixture.json'] = canonical
    outputs['manifest.json'] = (json.dumps(manifest,indent=2,sort_keys=True)+'\n').encode()
    if args.output.exists():
        actual={str(p.relative_to(args.output)):p.read_bytes() for p in args.output.rglob('*') if p.is_file()}
        if actual != outputs:
            raise SystemExit('Refusing to overwrite a different existing package')
    else:
        args.output.mkdir(parents=True)
        for relative,blob in outputs.items():
            file=args.output/relative;file.parent.mkdir(parents=True,exist_ok=True);file.write_bytes(blob)
    print(json.dumps(manifest,indent=2,sort_keys=True))


if __name__ == '__main__':
    main()
