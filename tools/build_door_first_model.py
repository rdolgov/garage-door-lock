"""Bundle independent door-position and open-door clearance models atomically."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'capture_service'))
from classifier import LinearSceneClassifier


def bundle_id(door,clearance,now):
    """Distinct bundles built in the same clock tick need distinct reload IDs."""
    digest=hashlib.sha256(door+b'\0'+clearance).hexdigest()[:12]
    return 'garage-door-first-'+now[:19].replace('-','').replace(':','')+'-'+digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--door-model', type=Path, required=True)
    parser.add_argument('--clearance-model', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--enable-experimental-clearance', action='store_true')
    args = parser.parse_args()
    door, clearance = args.door_model.read_bytes(), args.clearance_model.read_bytes()
    now = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    payload = {'schema_version': 2, 'feature_schema': 'door-first-v1',
               'input': {'rotation_degrees': 90, 'width': 720, 'height': 1280},
               'model_id': bundle_id(door,clearance,now),
               'trained_at': now, 'scene_id': 'garage-portrait-fixed-view-v1',
               'clearance_enabled': args.enable_experimental_clearance,
               'clearance_disabled_reason': None if args.enable_experimental_clearance else 'Clearance candidate awaits verification.',
               'door_model': json.loads(door), 'clearance_model': json.loads(clearance),
               'training': {'door_sha256': hashlib.sha256(door).hexdigest(),
                            'clearance_sha256': hashlib.sha256(clearance).hexdigest(),
                            'pipeline': 'Closed/uncertain position skips clearance; only confirmed open evaluates it.',
                            'experimental_advisory_only': True}}
    LinearSceneClassifier.from_dict(payload)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(payload, allow_nan=False, separators=(',', ':'))+'\n')
    print(json.dumps({'model_id': payload['model_id'], 'sha256': hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      'bytes': args.output.stat().st_size, 'clearance_enabled': args.enable_experimental_clearance}))


if __name__ == '__main__': main()
