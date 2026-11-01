"""Combine a trained spatial clearance head with independent door position.

Outputs a new JSON artifact. Does not deploy, start detection, or control a door.
Clearance stays disabled unless explicitly enabled for an experimental trial.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'capture_service'))
from classifier import LinearSceneClassifier


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-model', type=Path, required=True)
    parser.add_argument('--clearance-model', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--enable-experimental-clearance', action='store_true')
    args = parser.parse_args()
    base_bytes, head_bytes = args.base_model.read_bytes(), args.clearance_model.read_bytes()
    payload = json.loads(base_bytes)
    payload['clearance_model'] = json.loads(head_bytes)
    payload['clearance_enabled'] = args.enable_experimental_clearance
    payload['clearance_disabled_reason'] = None if args.enable_experimental_clearance else 'Retrained spatial candidate awaits verification.'
    payload['model_id'] = 'garage-spatial-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    payload['training']['spatial_retraining'] = {
        'base_sha256': hashlib.sha256(base_bytes).hexdigest(),
        'clearance_sha256': hashlib.sha256(head_bytes).hexdigest(),
        'experimental_advisory_only': True,
        'limitations': 'One fixed daylight scene; synthetic depth is assumed. No physical opener control.'}
    metadata = LinearSceneClassifier.from_dict(payload).metadata()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(payload, allow_nan=False, separators=(',', ':'))+'\n')
    print(json.dumps({'model_id': metadata['model_id'], 'clearance_enabled': metadata['clearance_enabled'],
                      'sha256': hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      'bytes': args.output.stat().st_size}))


if __name__ == '__main__':
    main()
