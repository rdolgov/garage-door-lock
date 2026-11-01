"""Preserve a scene model for diagnostics while withholding failed clearance.

This does not train or improve obstacle recognition. Only the independently
validated door-position head may produce a closed result in DetectionManager.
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
    parser.add_argument('--scene-model', type=Path, required=True)
    parser.add_argument('--door-model', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    scene_bytes, door_bytes = args.scene_model.read_bytes(), args.door_model.read_bytes()
    payload = json.loads(scene_bytes)
    payload['door_model'] = json.loads(door_bytes)
    payload['clearance_enabled'] = False
    payload['clearance_disabled_reason'] = (
        'Obstacle detection failed verification: missed bicycle frames and simulated obstacles. '
        'Clearance cues are disabled; collect more data. Door position is a separate experiment.')
    payload['model_id'] = 'garage-door-position-only-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    payload.setdefault('training', {})['audit_withholding'] = {
        'scene_source_sha256': hashlib.sha256(scene_bytes).hexdigest(),
        'door_source_sha256': hashlib.sha256(door_bytes).hexdigest(),
        'clearance_improved': False,
        'reason': payload['clearance_disabled_reason']}
    metadata = LinearSceneClassifier.from_dict(payload).metadata()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Avoid overwriting an existing review artifact by accident.
    with args.output.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(payload, separators=(',', ':'), allow_nan=False)+'\n')
    print(json.dumps({'model_id': metadata['model_id'], 'clearance_enabled': False,
                      'sha256': hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      'bytes': args.output.stat().st_size}))


if __name__ == '__main__':
    main()
