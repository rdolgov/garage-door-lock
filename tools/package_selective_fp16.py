"""Package a replayed block-14 LiteRT split with its original calibration."""

import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path


def package(baseline, encoder, head, model_id):
    payload = json.loads(baseline.read_bytes())
    if payload.get('schema_version') != 3 or payload.get('runtime') != 'litert-fp32':
        raise ValueError('Expected a calibrated FP32 LiteRT scene bundle.')
    for name in ('tflite_base64', 'tflite_sha256'):
        del payload[name]
    payload.update(model_id=model_id, runtime='litert-selective-fp16')
    graphs = {}
    for name, path in (('encoder', encoder), ('head', head)):
        raw = path.read_bytes()
        graphs[name] = {'base64': b64encode(raw).decode('ascii'), 'sha256': sha256(raw).hexdigest()}
    payload['tflite_split'] = graphs
    return json.dumps(payload, separators=(',', ':'), allow_nan=False).encode('utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('baseline', 'encoder', 'head', 'output'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    parser.add_argument('--model-id', required=True)
    args = parser.parse_args()
    data = package(args.baseline, args.encoder, args.head, args.model_id)
    with args.output.open('xb') as target:
        target.write(data)
    print(sha256(data).hexdigest())


if __name__ == '__main__':
    main()
