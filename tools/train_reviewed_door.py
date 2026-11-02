"""Train the existing door-position head from a frozen desktop review manifest.

Current saved labels are authoritative; imported seed labels are provenance.
Event-held-out checks are development evidence and are never claimed as a new
physical validation set. This tool does not deploy or access the garage opener.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from io import BytesIO
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, __version__ as PILLOW_VERSION, features as PIL_FEATURES
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'capture_service'))
from door_state_v2 import CLASSES, FEATURE_SCHEMA, INPUT, ROI, DoorStateClassifier, extract_door_features


def load_rows(manifest_path):
    document = json.loads(manifest_path.read_text(encoding='utf-8'))
    rows, seen = [], set()
    for source in document['items']:
        row = dict(source)
        sha = row['image_sha256']
        if sha in seen:
            raise ValueError('Duplicate image hash in training manifest.')
        seen.add(sha)
        path = Path(row.get('path') or row['image_path'])
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError('Image checksum differs from reviewed manifest: '+path.name)
        if not isinstance(row.get('event_id'), str) or not row['event_id']:
            raise ValueError('Every reviewed image needs a recording event.')
        row.update(path=str(path.resolve()), label=row['door_state'])
        # Deliberately ignore original imported_label and old training_eligible.
        row['eligible'] = row['review_status'] == 'reviewed' and row['label'] in CLASSES
        rows.append(row)
    return document, rows


def event_weights(rows):
    """Equal class totals, and equal appearance-event mass within each class."""
    counts = Counter((r['label'], r['event_id']) for r in rows)
    groups = {label: len({r['event_id'] for r in rows if r['label'] == label}) for label in CLASSES}
    if not all(groups.values()):
        raise ValueError('Both open and closed reviewed events are required.')
    return np.array([len(rows)/(2*groups[r['label']]*counts[r['label'], r['event_id']]) for r in rows])


def normalization(features, weights):
    mean = np.average(features, axis=0, weights=weights)
    scale = np.maximum(np.sqrt(np.average((features-mean)**2, axis=0, weights=weights)), .1)
    return mean, scale


def fit(features, rows, regularization):
    weights = event_weights(rows)
    mean, scale = normalization(features, weights)
    targets = np.array([CLASSES.index(r['label']) for r in rows])
    model = LogisticRegression(C=regularization, max_iter=1500, random_state=7).fit(
        (features-mean)/scale, targets, sample_weight=weights)
    return model, mean, scale


def reference_indices(features, rows, maximum=256, per_event=8):
    """Keep diverse representatives without exceeding the runtime's reference cap."""
    groups = defaultdict(list)
    for index, row in enumerate(rows):
        groups[row['label'], row['event_id']].append(index)
    if len(groups) > maximum:
        raise ValueError('Too many events for the existing runtime reference cap.')
    cap = min(per_event, maximum//len(groups))
    selected = []
    for key in sorted(groups):
        indices = groups[key]
        vectors = features[indices]
        first = int(np.argmin(np.mean((vectors-vectors.mean(axis=0))**2, axis=1)))
        picks = [first]
        while len(picks) < min(cap, len(indices)):
            distance = np.min(np.mean((vectors[:, None, :]-vectors[picks][None, :, :])**2, axis=2), axis=1)
            distance[picks] = -1
            following = int(np.argmax(distance))
            if distance[following] < 1e-12:
                break
            picks.append(following)
        selected.extend(indices[i] for i in picks)
    return selected


def held_event_checks(features, rows, regularization):
    predictions = []
    for event in sorted({r['event_id'] for r in rows}):
        held = np.array([r['event_id'] == event for r in rows])
        fitting = [r for r, flag in zip(rows, held) if not flag]
        model, mean, scale = fit(features[~held], fitting, regularization)
        probs = model.predict_proba((features[held]-mean)/scale)
        for row, probability in zip((r for r, flag in zip(rows, held) if flag), probs):
            candidate = int(np.argmax(probability))
            predictions.append({'id':row['id'], 'path':row['path'], 'filename':row['filename'],
                'event_id':event, 'expected':row['label'], 'state':CLASSES[candidate],
                'confidence':float(probability[candidate]), 'open_probability':float(probability[1])})
    y = np.array([CLASSES.index(r['expected']) for r in predictions])
    p = np.array([r['open_probability'] for r in predictions])
    weights = event_weights([dict(r, label=r['expected']) for r in predictions])
    return predictions, float(log_loss(y, p, sample_weight=weights, labels=[0, 1]))


def summary(rows):
    return dict(Counter(r['expected']+' -> '+r['state'] for r in rows))


def calibrate_view_gates(gates, positive_predictions, negative_predictions, min_confidence):
    """Bound a positive-only radius using explicitly consumed rejection examples.

    Never expand a radius or trade a known positive for a negative. A missing
    separation is left unchanged and the caller's verification must fail.
    This is development calibration, not held-out validation.
    """
    result, evidence = dict(gates), {}
    for label in CLASSES:
        good = [r['reference_rms'] for r in positive_predictions
                if r.get('expected') == label and r.get('candidate_state') == label
                and r.get('reference_rms') is not None]
        bad = [r['reference_rms'] for r in negative_predictions
               if r.get('candidate_state') == label and (r.get('confidence') or 0) >= min_confidence
               and r.get('reference_rms') is not None]
        if not good or not bad:
            continue
        furthest, nearest = max(good), min(bad)
        separated = furthest < nearest
        if separated:
            result[label] = min(result[label], (furthest+nearest)/2)
        evidence[label] = {'positive_count':len(good),'rejection_count':len(bad),
                          'furthest_positive_rms':furthest,'nearest_rejection_rms':nearest,
                          'separated':separated,'before':gates[label],'after':result[label]}
    return result, evidence


def jpeg(image):
    stream = BytesIO(); image.save(stream, 'JPEG', quality=90)
    return stream.getvalue()


def quality_rejection_probes():
    """Deterministic consumed calibration inputs, never physical observations."""
    for name,value in (('black',0),('white',255),('gray',96)):
        yield name,jpeg(Image.new('RGB',(INPUT['width'],INPUT['height']),(value,)*3))
    noise=np.random.default_rng(17).integers(0,256,(INPUT['height'],INPUT['width'],3),dtype=np.uint8)
    yield 'noise',jpeg(Image.fromarray(noise))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--min-confidence', type=float, default=.95)
    parser.add_argument('--expected-pillow', help='Refuse training if the selected preprocessing Pillow differs.')
    parser.add_argument('--regularization-C', dest='regularization_C', type=float, choices=(.01,.1,1.,10.),
                        help='Explicit development candidate; replay/rejection checks still must pass.')
    parser.add_argument('--calibrate-view-gates', action='store_true',
                        help='Use consumed rejected views to bound positive-only reference radii.')
    parser.add_argument('--quality-rejection-probes', action='store_true',
                        help='Also calibrate against explicit blank/noise rejection probes.')
    args = parser.parse_args()
    if args.quality_rejection_probes and not args.calibrate_view_gates:
        parser.error('--quality-rejection-probes requires --calibrate-view-gates.')
    if args.expected_pillow is not None and PILLOW_VERSION != args.expected_pillow:
        raise ValueError('Preprocessing Pillow differs from the requested training profile.')
    if not .9 <= args.min_confidence <= .999:
        raise ValueError('Use a conservative door confidence floor between .9 and .999.')
    if (args.output/'door-model.json').exists():
        raise ValueError('Output model already exists; preserve it and use a new run directory.')
    document, all_rows = load_rows(args.manifest)
    rows = [r for r in all_rows if r['eligible']]
    excluded = [r for r in all_rows if not r['eligible']]
    features = np.array([extract_door_features(Path(r['path']).read_bytes()) for r in rows])
    trials = []
    for regularization in sorted(set((.01, .1, 1.) + ((args.regularization_C,) if args.regularization_C else ()))):
        predictions, loss = held_event_checks(features, rows, regularization)
        trials.append({'C':regularization, 'event_weighted_log_loss':loss,
                       'counts':summary(predictions), 'predictions':predictions})
    chosen = (next(t for t in trials if t['C']==args.regularization_C) if args.regularization_C
              else min(trials, key=lambda t:t['event_weighted_log_loss']))
    model, mean, scale = fit(features, rows, chosen['C'])
    z = (features-mean)/scale
    labels = np.array([CLASSES.index(r['label']) for r in rows])
    refs = reference_indices(z, rows)
    ref_labels = labels[refs]
    gates, group_distances = {}, []
    for class_index, state in enumerate(CLASSES):
        distances = []
        for index, row in enumerate(rows):
            if labels[index] != class_index:
                continue
            eligible_refs = [i for i in refs if labels[i] == class_index and rows[i]['event_id'] != row['event_id']]
            if not eligible_refs:
                raise ValueError('Door view gate requires another event of the same class.')
            distance = float(np.sqrt(np.min(np.mean((z[eligible_refs]-z[index])**2, axis=1))))
            distances.append(distance)
            group_distances.append({'id':row['id'], 'event_id':row['event_id'], 'label':state, 'other_event_reference_rms':distance})
        gates[state] = max(.15, max(distances)*1.15+.01)
    now = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    limitations = [
        'One fixed garage camera. Recordings share location/day and are not independent deployment trials.',
        'Leave-event-out checks selected regularization and are consumed development evidence.',
        'Final recorded replay includes all fitting images and is not an independent accuracy estimate.',
        'Dusk and static closed captures are correlated appearance groups, not independent closure trials.',
        'Door position never establishes obstacle clearance. No new night/open-door observations were recorded.',
    ]
    training = {'dataset':document.get('dataset_id', args.manifest.parent.name),
        'manifest':str(args.manifest.resolve()), 'manifest_sha256':hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        'review_export_sha256':document.get('review_export_sha256'), 'reviewed_frames':len(rows),
        'counts':dict(Counter(r['label'] for r in rows)),
        'reviewed_by_user':sum(r.get('reviewed_by') == 'user' for r in rows),
        'events':{event:dict(Counter(r['label'] for r in rows if r['event_id'] == event)) for event in sorted({r['event_id'] for r in rows})},
        'weighting':'Equal total weight per class; equal event mass within each class. Static135 does not outweigh dusk4.',
        'normalization':'Event/class-weighted feature mean and std, scale floor .1; affine-illumination-normalized fixed ROI.',
        'regularization_C':chosen['C'], 'event_development_log_loss':chosen['event_weighted_log_loss'],
        'regularization_selection':'Explicit development candidate, still subject to all replay gates.' if args.regularization_C else 'Minimum held-event development log loss.',
        'reference_selection':{'count':len(refs), 'selection':'Up to8 farthest-point representatives per event/class; <=256 total.'},
        'preprocessing_environment':{'python':sys.version.split()[0], 'numpy':np.__version__,
            'pillow':PILLOW_VERSION, 'jpeg_codec':PIL_FEATURES.version('jpg'),
            'profile':'Pi-compatible Pillow10.2.0' if PILLOW_VERSION == '10.2.0' else 'Unpinned local preprocessing',
            'feature_source_sha256':hashlib.sha256((ROOT/'capture_service/door_state_v2.py').read_bytes()).hexdigest()},
        'view_gate':'1.15x maximum nearest same-class OTHER-event reference distance plus .01; minimum .15.',
        'confidence_policy':f'Minimum confidence {args.min_confidence:g}; tightened after a .90 development candidate admitted one known transition at .930. Consumed development tuning, not independent validation.',
        'excluded':dict(Counter(r['label'] for r in excluded)), 'limitations':limitations}
    payload = {'schema_version':1, 'feature_schema':FEATURE_SCHEMA, 'classes':list(CLASSES), 'input':dict(INPUT), 'roi':list(ROI),
        'mean':mean.tolist(), 'scale':scale.tolist(), 'weights':model.coef_[0].tolist(), 'bias':float(model.intercept_[0]),
        'references':z[refs].tolist(), 'reference_labels':ref_labels.tolist(),
        'thresholds':{'min_confidence':args.min_confidence, 'max_reference_rms_by_class':gates},
        'model_id':args.output.name+'-'+now[:19].replace('-', '').replace(':', ''), 'trained_at':now, 'training':training}
    classifier = DoorStateClassifier.from_dict(payload)
    replay = []
    for row in rows:
        result = classifier.predict(Path(row['path']).read_bytes())
        replay.append({'id':row['id'], 'filename':row['filename'], 'path':row['path'], 'event_id':row['event_id'],
                       'expected':row['label'], **result})
    reject = []
    for row in excluded:
        result = classifier.predict(Path(row['path']).read_bytes())
        reject.append({'id':row['id'], 'filename':row['filename'], 'path':row['path'], 'event_id':row['event_id'],
                       'expected':'unknown', 'source_label':row['label'], **result})
    variations, variant_inputs = [], []
    quality_inputs=list(quality_rejection_probes()) if args.quality_rejection_probes else []
    quality=[dict(id='quality-'+name,expected='unknown',**classifier.predict(data)) for name,data in quality_inputs]
    for index in refs:
        row = rows[index]
        with Image.open(row['path']) as image:
            image = image.convert('RGB')
        for name, changed in [('brightness_0.6', ImageEnhance.Brightness(image).enhance(.6)),
                              ('brightness_1.3', ImageEnhance.Brightness(image).enhance(1.3)),
                              ('contrast_0.7', ImageEnhance.Contrast(image).enhance(.7)),
                              ('blur_2', image.filter(ImageFilter.GaussianBlur(2)))]:
            data = jpeg(changed)
            variant_inputs.append((row,name,data))
            result = classifier.predict(data)
            variations.append({'id':row['id'], 'filename':row['filename'], 'event_id':row['event_id'],
                               'expected':row['label'], 'variant':name, **result})
    if args.calibrate_view_gates:
        calibrated, evidence = calibrate_view_gates(gates,replay+variations,reject+quality,args.min_confidence)
        payload['thresholds']['max_reference_rms_by_class'] = calibrated
        payload['training']['rejection_calibration'] = {'method':'Midpoint between furthest fitting/photometric positive and nearest confidently classified rejection; radii can only shrink.',
            'evidence':evidence,'rejection_ids':[r['id'] for r in excluded]+[r['id'] for r in quality],
            'quality_probes':[{'id':'quality-'+name,'jpeg_sha256':hashlib.sha256(data).hexdigest()} for name,data in quality_inputs],
            'limitation':'These rejected views calibrate the gate and are no longer independent rejection tests.'}
        classifier = DoorStateClassifier.from_dict(payload)
        replay = [dict(row,**classifier.predict(Path(row['path']).read_bytes())) for row in replay]
        reject = [dict(row,**classifier.predict(Path(row['path']).read_bytes())) for row in reject]
        variations = [dict(id=row['id'],filename=row['filename'],event_id=row['event_id'],expected=row['label'],variant=name,
                           **classifier.predict(data)) for row,name,data in variant_inputs]
        quality=[dict(id='quality-'+name,expected='unknown',**classifier.predict(data)) for name,data in quality_inputs]
    report = {'model_id':payload['model_id'], 'trained_at':now, 'training':training, 'thresholds':payload['thresholds'],
        'evaluations':{'held_event_development':{'metrics':{'log_loss':chosen['event_weighted_log_loss'], 'counts':chosen['counts']}, 'predictions':chosen['predictions']},
                       'fit_recorded_replay':{'metrics':{'counts':summary(replay)}, 'predictions':replay},
                       'excluded_view_rejection':{'metrics':{'counts':summary(reject)}, 'predictions':reject},
                       'quality_probe_rejection':{'kind':'consumed_calibration','scope':'Blank/noise gate calibration; not independent validation.',
                                                  'metrics':{'counts':summary(quality)},'predictions':quality},
                       'lighting_blur_regression':{'metrics':{'counts':summary(variations)}, 'predictions':variations}},
        'regularization_trials':[{k:v for k,v in t.items() if k != 'predictions'} for t in trials],
        'gate_development_distances':group_distances, 'reference_source_ids':[rows[i]['id'] for i in refs],
        'limitations':limitations}
    args.output.mkdir(parents=True, exist_ok=True)
    model_path = args.output/'door-model.json'
    model_path.write_text(json.dumps(payload, separators=(',', ':'), allow_nan=False)+'\n', encoding='utf-8')
    report.update(bytes=model_path.stat().st_size, sha256=hashlib.sha256(model_path.read_bytes()).hexdigest())
    (args.output/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(json.dumps({'output':str(model_path), 'sha256':report['sha256'], 'bytes':report['bytes'],
        'fit_replay':summary(replay), 'excluded':summary(reject), 'quality_probes':summary(quality), 'perturbations':summary(variations),
        'selected_C':chosen['C'], 'event_development':chosen['counts'], 'thresholds':payload['thresholds']}))
    if any(r['state'] != r['expected'] for r in replay) or any(r['state'] != 'unknown' for r in reject+quality):
        raise SystemExit('Door replay or excluded-view rejection failed; do not deploy this candidate.')


if __name__ == '__main__':
    main()
