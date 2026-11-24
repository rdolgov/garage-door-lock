"""Replay the packaged runtimes on the Pi without using the live camera."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import statistics
import sys
from time import perf_counter


def read_cases(path):
    for row in json.loads(path.read_bytes())['cases']:
        data = Path(row['path']).read_bytes()
        if sha256(data).hexdigest() != row['image_sha256']:
            raise ValueError('A replay image differs from the frozen manifest.')
        yield row, data


def compare(models, cases, expected=None):
    samples = [[], []]
    max_drift = matching = correct = readable = 0
    for index, (row, data) in enumerate(cases):
        outputs = [None, None]
        durations = [0, 0]
        for engine in (0, 1) if index % 2 else (1, 0):
            start = perf_counter()
            outputs[engine] = models[engine].predict(data, rotation_degrees=90)
            durations[engine] = (perf_counter() - start) * 1000
        before, after = outputs
        keys = ('state', 'door_state', 'pipeline_stage', 'clearance_evaluated', 'clearance_adjusted')
        if before['error'] or after['error'] or any(before.get(key) != after.get(key) for key in keys):
            raise ValueError(f'Replay policy differs for case {row["id"]}.')
        if expected is not None:
            known = expected[row['id']]['split-block14']
            if known['state'] != after['state'] or any(
                    abs(value - known['probabilities'][key]) > 1e-7 for key, value in after['probabilities'].items()):
                raise ValueError(f'Packaged runtime differs from the screened split for case {row["id"]}.')
        if before['pipeline_stage'] == 'joint_scene':
            readable += 1
            for engine in (0, 1):
                samples[engine].append(durations[engine])
            max_drift = max(max_drift, *(abs(value - after['probabilities'][key])
                                       for key, value in before['probabilities'].items()))
        matching += 1
        correct += after['state'] == row['expected']
    return {'matching': matching, 'correct': correct, 'readable': readable, 'max_score_drift': max_drift,
            'median_ms': dict(zip(('fp32', 'selective_fp16'), map(statistics.median, samples)))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'candidate', 'baseline', 'fixtures', 'report'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    parser.add_argument('--installed', action='store_true')
    args = parser.parse_args()
    sys.path[:0] = [str(args.source), str(args.fixtures)]
    from classifier import LinearSceneClassifier
    from replay_runtime import replay

    os.chdir(args.fixtures)
    models = [LinearSceneClassifier.load(path) for path in (args.baseline, args.candidate)]
    primary = list(read_cases(Path('../manifest.json')))
    warm = next(data for row, data in primary if row['expected'] == 'open_clear')
    for model in models:
        model.predict(warm, rotation_degrees=90)
    report = {'release': str(args.source.resolve()), 'candidate_sha256': sha256(args.candidate.read_bytes()).hexdigest(),
              'baseline_sha256': sha256(args.baseline.read_bytes()).hexdigest()}
    for name, items, size in [('sentinels', primary, 60),
                              ('evaluation', list(read_cases(Path('evaluation/manifest.json'))), 131)]:
        if args.installed and name == 'evaluation':
            break
        evidence = Path('verify14.json' if name == 'sentinels' else 'extended.json')
        expected = {row['id']: row for row in json.loads(evidence.read_bytes())['predictions']}
        report[name] = compare(models, items, expected)
        if report[name]['matching'] != size or (name == 'sentinels' and report[name]['correct'] != size):
            raise ValueError('The replay cohort did not pass its decision gate.')
    if not args.installed:
        sequences = json.loads(Path('sequences/manifest.json').read_bytes())
        report['sequences'] = {}
        for name, stride, offset in [('closing', 1, 0), ('closing', 2, 1), ('hatch', 1, 0)]:
            before, after = (replay(model, sequences[name], stride, offset) for model in models)
            if before != after or after['closing_clear']:
                raise ValueError('The temporal policy replay did not match.')
            report['sequences'][f'{name}-{stride}'] = {'matched': True, 'closing_clear': 0,
                                                       'closing_frames': after['closing_frames']}
    report['all_checks_passed'] = True
    args.report.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
