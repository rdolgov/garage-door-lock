"""Atomically install a validated JSON model in the existing Pi service data.

Run as the service account: python3 install_scene_model.py FILE SHA256.
The running detector reloads changed models; this does not enable detection.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, '/opt/garage-capture/current')
from classifier import LinearSceneClassifier, MAX_MODEL_BYTES


def main():
    source, expected = Path(sys.argv[1]), sys.argv[2]
    if source.stat().st_size > MAX_MODEL_BYTES:
        raise ValueError('Model too large')
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Model transfer checksum mismatch')
    model = LinearSceneClassifier.from_dict(json.loads(data))
    directory = Path('/var/lib/garage-capture/models')
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    active, temporary = directory/'active.json', directory/'active.next.json'
    if active.exists():
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        shutil.copy2(active, directory/('previous-'+stamp+'.json'))
    with temporary.open('wb') as stream:
        os.chmod(temporary, 0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, active)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    print(json.dumps({'installed': True, 'sha256': expected, 'bytes': len(data),
                      'model_id': model.metadata()['model_id'],
                      'detection_enabled_by_installer': False}))


if __name__ == '__main__':
    main()
