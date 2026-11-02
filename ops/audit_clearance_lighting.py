"""Compare clearance models on reviewed sources under a distinct lighting grid.

All source events may overlap fitting. This is a consumed robustness regression,
not physical obstacle validation or an independent accuracy estimate.
"""
import argparse
from collections import Counter
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys

import numpy as np
import PIL
from PIL import Image, ImageEnhance

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'capture_service')]
from spatial_clearance import SpatialClearanceClassifier, extract_features
from tools.train_reviewed_clearance import reviewed_open_rows
from tools.train_spatial_clearance import encoded, metrics


def lighting_grid(raw):
    yield 'original', raw
    with Image.open(BytesIO(raw)) as source:
        image = source.convert('RGB')
    for brightness in (.4, .85, 1.2, 1.8):
        for contrast in (.6, 1.4):
            changed = ImageEnhance.Contrast(ImageEnhance.Brightness(image).enhance(brightness)).enhance(contrast)
            yield f'brightness_{brightness}_contrast_{contrast}', encoded(changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('manifest', 'baseline', 'candidate', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('Preserve prior evidence; choose a new output path.')
    if PIL.__version__ != '10.2.0':
        raise ValueError('Use the Pi-compatible Pillow 10.2.0 profile.')
    rows = reviewed_open_rows(json.loads(args.manifest.read_bytes()))
    models = {name: SpatialClearanceClassifier.load(path) for name, path in
              (('baseline', args.baseline), ('candidate', args.candidate))}
    results = {name: [] for name in models}
    for row in rows:
        for variant, data in lighting_grid(Path(row['path']).read_bytes()):
            features = extract_features(data)
            for name, model in models.items():
                score = model.score_features(features)
                state = ('open_clear' if score <= model.clear_max else
                         'open_blocked' if score >= model.blocked_min else 'unknown')
                results[name].append({'id': row['id'], 'path': row['path'], 'variant': variant,
                    'expected': row['expected_state'], 'state': state, 'blocked_score': float(score)})
    report = {'scope': __doc__, 'pillow': PIL.__version__, 'source_counts': dict(Counter(r['expected_state'] for r in rows)),
              'input_sha256': {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in
                              (('manifest', args.manifest), ('baseline', args.baseline), ('candidate', args.candidate))}}
    for name, predictions in results.items():
        labels = np.asarray([r['expected'] == 'open_blocked' for r in predictions])
        scores = np.asarray([r['blocked_score'] for r in predictions])
        model = models[name]
        report[name] = {'metrics': metrics(labels, scores, model.clear_max, model.blocked_min), 'predictions': predictions}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(json.dumps({name: report[name]['metrics'] for name in models}))


if __name__ == '__main__':
    main()
