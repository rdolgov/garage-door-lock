"""Replay real frames and controlled counterfactuals through the actual model/policy.

The collection/camera adapter only supplies timestamped JPEGs. It does not mock
model predictions, classifier rejection, hysteresis or the DetectionManager.
No Pi, speaker, GPIO or garage-door controls are accessed.

Synthetic obstacles are 2D engineering occlusions, with depth assumed to cross
the photographed doorway plane. They are counterexample tests, not physical
ground truth or proof that a classifier understands objects or 3D clearance.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import random
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

ROOT = Path(__file__).resolve().parents[1]
GOLD_SHA256 = '96276ac53af1c913940bafd7c2a1213f09bd4f59366c8612dcacf83ab092bfe8'
sys.path.insert(0, str(ROOT / 'capture_service'))
from classifier import LinearSceneClassifier
from detection import DetectionManager


class ReplayCamera:
    def __init__(self):
        self.data, self.timestamp = None, 0.

    def latest(self):
        return self.data, self.timestamp

    def status(self):
        return {'rotation_degrees': 90, 'connected': self.data is not None}


class ReplayCollection:
    def __init__(self):
        self.camera, self.running = ReplayCamera(), False

    def status(self):
        return {'capture': {'running': self.running}}

    def start(self, settings=None):
        self.running = True

    def stop(self):
        self.running = False


def encode(image, quality=95):
    stream = BytesIO()
    image.save(stream, 'JPEG', quality=quality)
    return stream.getvalue()


def shadow(image, name):
    layer = Image.new('RGBA', image.size)
    draw = ImageDraw.Draw(layer)
    if name == 'floor_shadow':
        draw.polygon([(0, 800), (720, 1120), (720, 1280), (0, 1030)], fill=(0, 0, 0, 85))
    elif name == 'doorway_shadow':
        draw.polygon([(220, 500), (390, 500), (450, 1280), (170, 1280)], fill=(0, 0, 0, 85))
    else:
        draw.polygon([(0, 0), (360, 0), (480, 1280), (0, 1280)], fill=(0, 0, 0, 65))
    return Image.alpha_composite(image.convert('RGBA'), layer).convert('RGB')


def photographic_variants(image):
    yield 'original', image, 95
    for factor in (.7, .85, 1.15, 1.3):
        yield 'brightness_' + str(factor), ImageEnhance.Brightness(image).enhance(factor), 95
    for factor in (.7, 1.3):
        yield 'contrast_' + str(factor), ImageEnhance.Contrast(image).enhance(factor), 95
    for name in ('floor_shadow', 'doorway_shadow', 'left_shadow'):
        yield name, shadow(image, name), 95
    for quality in (30, 60, 85):
        yield 'jpeg_quality_' + str(quality), image, quality
    for size in ((360, 640), (180, 320), (90, 160)):
        small = image.resize(size, Image.Resampling.BILINEAR)
        yield 'downsample_' + str(size[0]), small.resize(image.size, Image.Resampling.BILINEAR), 95


def obstacle_variants(image):
    """Objects straddle the manually inferred threshold line near the camera.

    The visible threshold/floor boundary runs approximately (351,843) to
    (255,1280). A 2D overlay has no measured depth; labels assume physical
    extension through that plane, explicitly rather than claiming a 3D model.
    """
    for width, height in ((25, 30), (45, 60), (80, 100), (140, 160)):
        for color_name, color in [('brown', (143, 108, 69)), ('gray', (110, 110, 110)),
                                  ('floor_tone', (153, 151, 142))]:
            frame = image.copy()
            draw = ImageDraw.Draw(frame)
            bottom, center = 1090, 297
            left, right = center - width // 2, center + width // 2
            top = bottom - height
            draw.rectangle((left, top, right, bottom), fill=color)
            draw.line((left, top, right, top, right, bottom), fill=tuple(max(0, c - 28) for c in color), width=2)
            draw.line((left, top + max(3, height // 6), right, top + max(3, height // 6)),
                      fill=tuple(min(255, c + 18) for c in color), width=2)
            yield f'box_{width}x{height}_{color_name}', frame, (left, top, right, bottom), 'box'
    for height in (6, 15, 30, 60):
        for color_name, color in [('dark', (55, 57, 60)), ('silver', (163, 165, 162))]:
            frame = image.copy()
            draw = ImageDraw.Draw(frame)
            box = (230, 900, 430, 900 + height)
            draw.rounded_rectangle(box, radius=min(5, height // 2), fill=color)
            yield f'bumper_bar_200x{height}_{color_name}', frame, box, 'bumper-height bar'
    for center, body_width in ((305, 46), (330, 64), (285, 36)):
        for color_name, color in [('dark', (35, 37, 42)), ('red', (135, 42, 45))]:
            frame = image.copy()
            draw = ImageDraw.Draw(frame)
            radius = body_width // 3
            head_y, shoulder, waist, foot = 625, 680, 855, 1050
            draw.ellipse((center-radius, head_y-radius, center+radius, head_y+radius), fill=color)
            draw.rounded_rectangle((center-body_width//2, shoulder-12, center+body_width//2, waist),
                                   radius=8, fill=color)
            draw.line((center-body_width//2, shoulder, center-body_width, 830), fill=color, width=15)
            draw.line((center+body_width//2, shoulder, center+body_width, 830), fill=color, width=15)
            draw.line((center-12, waist, center-22, foot), fill=color, width=19)
            draw.line((center+12, waist, center+26, foot), fill=color, width=19)
            yield f'person_c{center}_w{body_width}_{color_name}', frame, \
                  (center-body_width-8, head_y-radius, center+body_width+8, foot+10), 'person silhouette'


def heldout_obstacles(image, seed=20261103, count=100):
    """A frozen future test bank. Never fit thresholds using these cases."""
    rng = random.Random(seed)
    for index in range(count):
        frame = image.copy()
        draw = ImageDraw.Draw(frame)
        kind = rng.choice(('box', 'person', 'bumper'))
        color = tuple(rng.randint(20, 220) for _ in range(3))
        foot = rng.randint(970, 1240)
        center = round(351 + (foot-843) * (255-351) / (1280-843)) + rng.randint(-8, 8)
        if kind == 'box':
            width, height = rng.randint(22, 185), rng.randint(28, 225)
            bounds = (center-width//2, foot-height, center+width//2, foot)
            draw.rectangle(bounds, fill=color)
            draw.line((bounds[0], bounds[1], bounds[2], bounds[1], bounds[2], bounds[3]),
                      fill=tuple(max(0, c-30) for c in color), width=2)
        elif kind == 'person':
            width, height = rng.randint(36, 88), rng.randint(390, 610)
            head = foot-height+30
            shoulder, waist = head+65, foot-rng.randint(150, 200)
            radius = width//3
            draw.ellipse((center-radius, head-radius, center+radius, head+radius), fill=color)
            draw.rounded_rectangle((center-width//2, shoulder-12, center+width//2, waist), radius=8, fill=color)
            arm_end = waist-rng.randint(0, 35)
            draw.line((center-width//2, shoulder, center-width, arm_end), fill=color, width=max(12, width//3))
            draw.line((center+width//2, shoulder, center+width, arm_end), fill=color, width=max(12, width//3))
            draw.line((center-12, waist, center-25, foot), fill=color, width=max(16, width//3))
            draw.line((center+12, waist, center+25, foot), fill=color, width=max(16, width//3))
            bounds = (center-width-10, head-radius, center+width+10, foot+10)
        else:
            width, height = rng.randint(105, 285), rng.randint(8, 75)
            top = rng.randint(840, 1120)
            center = round(351 + max(0, top-843) * (255-351) / (1280-843))
            bounds = (center-width//2, top, center+width//2, top+height)
            draw.rounded_rectangle(bounds, radius=min(7, height//2), fill=color)
        yield {'case_id': f'heldout_{index+1:03}_{kind}', 'family': 'heldout_obstacle',
               'expected': 'open_blocked', 'source': 'clear', 'data': encode(frame),
               'synthetic': True, 'obstacle_bbox': list(bounds), 'obstacle_kind': kind,
               'generation_parameters': {'color': list(color), 'seed': seed, 'index': index}}


def freeze_cases(cases, directory, protocol, source_metadata, *, seed=None):
    """First creation fixes bytes; subsequent runs verify rather than replace."""
    manifest_path = directory/'manifest.json'
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest.get('protocol') != protocol or manifest.get('seed') != seed:
            raise ValueError('Frozen case-bank protocol/seed differs. Use a new bank directory.')
        if manifest.get('sources') != source_metadata:
            raise ValueError('Frozen case-bank source identity differs. Preserve the original source files.')
        loaded = []
        for case in manifest['cases']:
            data = (directory/case['image']).read_bytes()
            if hashlib.sha256(data).hexdigest() != case['sha256']:
                raise ValueError('Frozen case image was modified: '+case['case_id'])
            loaded.append({**case, 'data': data})
        return loaded, manifest_path
    directory.mkdir(parents=True, exist_ok=True)
    (directory/'images').mkdir(exist_ok=True)
    records, loaded = [], []
    for case in cases:
        record = {key: value for key, value in case.items() if key != 'data'}
        record.update(image='images/'+case['case_id']+'.jpg', sha256=hashlib.sha256(case['data']).hexdigest())
        destination = directory/record['image']
        if destination.exists() and hashlib.sha256(destination.read_bytes()).hexdigest() != record['sha256']:
            raise ValueError('Existing frozen case bytes differ: '+case['case_id'])
        if not destination.exists():
            destination.write_bytes(case['data'])
        records.append(record)
        loaded.append({**record, 'data': case['data']})
    manifest = {'schema_version': 1, 'protocol': protocol, 'seed': seed,
                'created_at': datetime.now(timezone.utc).isoformat(), 'sources': source_metadata,
                'count': len(records), 'use': 'Do not tune using heldout cases; evaluate only after freezing candidate model and thresholds.'
                if seed is not None else 'Development/tuning bank; not independent validation.', 'cases': records}
    with manifest_path.open('x', encoding='utf-8') as stream:
        json.dump(manifest, stream, indent=2, allow_nan=False)
        stream.write('\n')
    return loaded, manifest_path


def score_cases(model, cases, output):
    """Three distinct fresh observations per independent image; no temporal claims."""
    results = []
    clock = [1000.]
    with tempfile.TemporaryDirectory(prefix='garage-policy-audit-') as temporary:
        replay_path = Path(temporary)
        (replay_path/'models').mkdir()
        (replay_path/'models'/'active.json').write_text('{}')
        manager = ReplayCollection()
        detector = DetectionManager(manager, replay_path, clock=lambda: clock[0], classifier_loader=lambda _: model)
        try:
            for case in cases:
                detector.set_mode('collect')
                detector.set_mode('detect')
                manager.camera.data = case['data']
                for _ in range(3):
                    clock[0] += .5
                    manager.camera.timestamp = clock[0]
                    detector._observe_once()
                decision = detector.status()
                # Keep shared large model metadata once at report level.
                decision.pop('model', None)
                raw = model.predict(case['data'], rotation_degrees=90)
                door = model.door_model.predict(case['data'], rotation_degrees=90) if model.door_model is not None else None
                image_name = 'images/'+case['case_id']+'.jpg'
                (output/image_name).write_bytes(case['data'])
                row = {key: value for key, value in case.items() if key != 'data'}
                row.update(image=image_name, raw_prediction=raw, door_prediction=door, decision=decision,
                           result_kind=result_kind(case['expected'], decision['state'])
                           if case.get('expected') is not None else 'not_exact_label_scored')
                results.append(row)
        finally:
            detector.close()
    return results


def confusion_and_rates(rows):
    confusion = defaultdict(Counter)
    for row in rows:
        confusion[str(row['expected'])][row['decision']['state']] += 1
    blocked = [r for r in rows if r['expected'] == 'open_blocked']
    clear = [r for r in rows if r['expected'] == 'open_clear']
    closed = [r for r in rows if r['expected'] == 'closed']
    def fraction(count, denominator):
        return {'count': count, 'denominator': denominator, 'rate': count/denominator if denominator else None}
    return {'count': len(rows), 'confusion_expected_rows_actual_columns': {key: dict(value) for key, value in confusion.items()},
            'blocked_false_clear': fraction(sum(r['decision']['state'] == 'open_clear' for r in blocked), len(blocked)),
            'blocked_false_closed': fraction(sum(r['decision']['state'] == 'closed' for r in blocked), len(blocked)),
            'blocked_warned': fraction(sum(r['decision']['state'] == 'open_blocked' for r in blocked), len(blocked)),
            'blocked_silent_unknown': fraction(sum(r['decision']['state'] == 'unknown' for r in blocked), len(blocked)),
            'clear_false_alert': fraction(sum(r['decision']['state'] == 'open_blocked' for r in clear), len(clear)),
            'clear_false_closed': fraction(sum(r['decision']['state'] == 'closed' for r in clear), len(clear)),
            'closed_false_alert': fraction(sum(r['decision']['state'] == 'open_blocked' for r in closed), len(closed))}


def diagnostic_confusions(rows):
    matrices = {name: defaultdict(Counter) for name in ('raw_scene', 'raw_candidate', 'door_position', 'full_scene_gate', 'door_gate')}
    for row in rows:
        expected = str(row['expected'])
        raw, door = row['raw_prediction'], row['door_prediction']
        matrices['raw_scene'][expected][raw['state']] += 1
        matrices['raw_candidate'][expected][str(raw.get('candidate_state'))] += 1
        matrices['full_scene_gate'][expected][str(raw.get('view_match'))+' / '+str(raw.get('rejection_reason'))] += 1
        if door is not None:
            expected_door = 'open' if expected.startswith('open_') else expected
            matrices['door_position'][expected_door][door['state']] += 1
            matrices['door_gate'][expected_door][str(door['view_match'])+' / '+str(door['rejection_reason'])] += 1
    return {name: {expected: dict(predicted) for expected, predicted in matrix.items()}
            for name, matrix in matrices.items()}


def manual_cases(path, expected_sha):
    data = path.read_bytes()
    actual_sha = hashlib.sha256(data).hexdigest()
    if actual_sha != expected_sha:
        raise ValueError('Manual gold labels changed: expected '+expected_sha+', got '+actual_sha)
    gold = json.loads(data)
    if len(gold['items']) != 180 or Counter(r['evaluation_tier'] for r in gold['items']) != {
            'strict': 125, 'review_uncertainty': 44, 'transition': 11}:
        raise ValueError('Unexpected frozen manual evaluation tiers.')
    cases = []
    for item in gold['items']:
        image = Path(item['path']).read_bytes()
        cases.append({'case_id': 'manual_'+item['id'], 'family': 'manual', 'expected': item['expected_state'],
                      'source': item['filename'], 'data': image, 'synthetic': False, 'gold': dict(item),
                      'source_sha256': hashlib.sha256(image).hexdigest()})
    return cases, gold


def manual_evaluation(results, gold, labels_path, labels_sha):
    strict = [r for r in results if r['gold']['evaluation_tier'] == 'strict']
    uncertain = [r for r in results if r['gold']['evaluation_tier'] == 'review_uncertainty']
    transition = [r for r in results if r['gold']['evaluation_tier'] == 'transition']
    events = {}
    for event in sorted({r['gold']['event_id'] for r in strict}):
        events[event] = confusion_and_rates([r for r in strict if r['gold']['event_id'] == event])
    return {'labels': str(labels_path.resolve()), 'labels_sha256': labels_sha,
            'strict': confusion_and_rates(strict),
            'strict_diagnostics': diagnostic_confusions(strict),
            'review_uncertainty': {'count': len(uncertain),
                                   'not_in_strict_metrics': True,
                                   'descriptive_comparison_only': confusion_and_rates(uncertain)},
            'transition': {'count': len(transition), 'criterion': 'No open_clear decision; no exact state required.',
                           'open_clear_failures': sum(r['decision']['state'] == 'open_clear' for r in transition),
                           'counts': dict(Counter(r['decision']['state'] for r in transition))},
            'strict_by_event': events,
            'limitations': gold['limitations'] + ['Audit replays each image for three fresh samples; it does not measure physical reaction time.',
                                                'Training overlap exists in both model heads; these are development audit counts, not independent validation.']}


def result_kind(expected, state):
    if expected == state:
        return 'accepted_expected'
    if expected == 'open_blocked' and state == 'open_clear':
        return 'CRITICAL_FALSE_CLEAR'
    if expected.startswith('open_') and state == 'closed':
        return 'CRITICAL_FALSE_CLOSED'
    if expected == 'closed' and state == 'open_clear':
        return 'FALSE_OPEN_CLEAR_WHEN_CLOSED'
    if state == 'open_blocked':
        return 'false_alert'
    if state == 'unknown':
        return 'abstained_no_warning'
    return 'unexpected_state'


def feature_sensitivity(model):
    """Absolute linear sensitivity, not a learned object's attention or recall."""
    if getattr(model, 'clearance_model', None) is not None:
        return {'available': False, 'reason': 'The localized clearance head overrides legacy linear scene weights.',
                'feature_schema': model.clearance_model.metadata()['feature_schema']}
    coefficient = (model.weights[2] - model.weights[1]) / model.scale
    effective = coefficient[:1344].reshape(28, 16, 3).copy()
    luminance = np.array([.299, .587, .114])
    dx, dy = coefficient[1344:1764].reshape(28, 15), coefficient[1764:].reshape(27, 16)
    effective[:, 1:, :] += dx[:, :, None] * luminance
    effective[:, :-1, :] -= dx[:, :, None] * luminance
    effective[1:, :, :] += dy[:, :, None] * luminance
    effective[:-1, :, :] -= dy[:, :, None] * luminance
    energy = np.abs(effective).sum(axis=2)
    y, x = np.indices((28, 16))
    px, py = (x+.5)*720/16, (y+.5)*1280/28
    regions = {'hatch_upper_right': (px >= 350) & (py >= 450) & (py <= 900),
               'lower_floor': py >= 900,
               'threshold_band': (px >= 250) & (px <= 400) & (py >= 600)}
    denominator = float(energy.sum())
    return {'description': 'Share of absolute effective RGB coefficients for blocked-minus-clear logit; overlapping hand-defined regions, not accuracy.',
            'regions': {key: float(energy[mask].sum()/denominator) if denominator else 0.
                        for key, mask in regions.items()}}


def contact_sheets(rows, output, prefix):
    paths = []
    try:
        font = ImageFont.truetype('arial.ttf', 13)
    except OSError:
        font = ImageFont.load_default()
    for start in range(0, len(rows), 18):
        page = rows[start:start+18]
        columns, thumb_w, thumb_h, caption_h = 6, 150, 267, 82
        sheet = Image.new('RGB', (columns * thumb_w, ((len(page)+columns-1)//columns) * (thumb_h+caption_h)), 'white')
        draw = ImageDraw.Draw(sheet)
        for index, row in enumerate(page):
            x, y = (index % columns) * thumb_w, (index // columns) * (thumb_h + caption_h)
            with Image.open(output / row['image']) as image:
                image.thumbnail((thumb_w, thumb_h))
                sheet.paste(image, (x, y))
            final = row['decision']['state']
            title = re.sub(r'_(brightness|contrast|quality)', r'\n\1', row['case_id'])
            lines = [title[:22], title[22:44], 'expected: '+row['expected'], 'actual: '+final,
                     row['result_kind'][:24]]
            fill = 'darkred' if row['result_kind'].startswith('CRITICAL') else 'black'
            draw.multiline_text((x+3, y+thumb_h+2), '\n'.join(lines), fill=fill, font=font, spacing=1)
        destination = output / f'{prefix}-{start//18+1:02}.jpg'
        sheet.save(destination, quality=92)
        paths.append(destination.name)
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, default=ROOT/'data/models/garage-composite-v3/active.json')
    parser.add_argument('--clear', type=Path, default=ROOT/'review/reported-failure/preview.jpg')
    parser.add_argument('--closed', type=Path, default=ROOT/'review/reported-failure/latest.jpg')
    parser.add_argument('--person', type=Path, default=ROOT/'review/reported-failure/20261101T220830857618Z.jpg')
    parser.add_argument('--hatch', type=Path,
                        default=ROOT/'data/recordings/20261101T215310Z/images/20261101T212111_494765Z_a4806507.jpg')
    parser.add_argument('--output', type=Path, default=ROOT/'data/audit/simulation')
    parser.add_argument('--case-bank', type=Path, default=ROOT/'data/audit/frozen-cases-v1')
    parser.add_argument('--manual-labels', type=Path, default=ROOT/'data/audit/manual-labels.json')
    parser.add_argument('--manual-sha256', default=GOLD_SHA256)
    parser.add_argument('--heldout-seed', type=int, default=20261103)
    parser.add_argument('--evaluate-heldout', action='store_true',
                        help='Score the frozen 100-case bank only after candidate model/thresholds are fixed.')
    parser.add_argument('--freeze-only', action='store_true', help='Freeze banks without running any predictions.')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output/'images').mkdir(exist_ok=True)
    model = LinearSceneClassifier.load(args.model)
    runtime_hashes = {name: hashlib.sha256((ROOT/'capture_service'/name).read_bytes()).hexdigest()
                      for name in ('classifier.py', 'detection.py', 'door_state.py')}
    sources = [('clear', args.clear, 'open_clear'), ('closed', args.closed, 'closed'),
               ('person', args.person, 'open_blocked'), ('hatch', args.hatch, 'open_blocked')]
    source_metadata = []
    cases = []
    for source_id, path, expected in sources:
        source_metadata.append({'source': source_id, 'path': str(path.resolve()),
                                'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                                'assumed_label': expected})
        with Image.open(path) as source:
            image = source.convert('RGB')
        if image.size != (720, 1280):
            raise ValueError('Audit sources must use the exact calibrated portrait view.')
        for name, transformed, quality in photographic_variants(image):
            cases.append({'case_id': f'{source_id}_{name}', 'family': 'photometric',
                          'expected': expected, 'source': source_id,
                          'data': path.read_bytes() if name == 'original' else encode(transformed, quality),
                          'synthetic': name != 'original', 'obstacle_bbox': None})
        if source_id == 'clear':
            for name, transformed, bounds, kind in obstacle_variants(image):
                cases.append({'case_id': name, 'family': 'added_obstacle', 'expected': 'open_blocked',
                              'source': source_id, 'data': encode(transformed), 'synthetic': True,
                              'obstacle_bbox': list(bounds), 'obstacle_kind': kind})
    cases, development_manifest = freeze_cases(cases, args.case_bank/'development', 'development-90-v1', source_metadata)
    with Image.open(args.clear) as source:
        heldout_source = source.convert('RGB')
    heldout_cases, heldout_manifest = freeze_cases(
        heldout_obstacles(heldout_source, args.heldout_seed, 100), args.case_bank/'heldout',
        'heldout-obstacles-100-v1', [source_metadata[0]], seed=args.heldout_seed)
    banks = {name: {'manifest': str(path.resolve()), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'count': count}
             for name, path, count in [('development', development_manifest, len(cases)),
                                       ('heldout', heldout_manifest, len(heldout_cases))]}
    banks['heldout']['evaluated'] = args.evaluate_heldout
    if args.freeze_only:
        print(json.dumps({'frozen_case_banks': banks, 'predictions_run': False}, indent=2))
        return
    results = score_cases(model, cases, args.output)
    manual_inputs, gold = manual_cases(args.manual_labels, args.manual_sha256)
    manual_results = score_cases(model, manual_inputs, args.output)
    for row in manual_results:
        if row['gold']['evaluation_tier'] == 'transition':
            row['transition_no_clear_pass'] = row['decision']['state'] != 'open_clear'
            if not row['transition_no_clear_pass']:
                row['result_kind'] = 'TRANSITION_UNSAFE_CLEAR'
    manual_summary = manual_evaluation(manual_results, gold, args.manual_labels, args.manual_sha256)
    training_csv = Path(gold['dataset_root'])/'labels.csv'
    if training_csv.exists():
        with training_csv.open(newline='', encoding='utf-8-sig') as stream:
            training_rows = list(csv.DictReader(stream))
        training_names = {r['filename'] for r in training_rows
                          if r['split'] in ('train', 'validation', 'test')
                          and r['label'] in ('closed', 'open_clear', 'open_blocked')}
        manual_summary['full_scene_fit_overlap'] = {
            'source_labels': str(training_csv.resolve()), 'labels_sha256': hashlib.sha256(training_csv.read_bytes()).hexdigest(),
            'full_scene_training_metadata_labels_sha256': model.metadata()['training'].get('labels_sha256'),
            'known_rows_in_source': len(training_names),
            'audit_images_with_matching_fit_filename': sum(r['gold']['filename'] in training_names for r in manual_results),
            'strict_audit_images_with_matching_fit_filename': sum(r['gold']['filename'] in training_names
                for r in manual_results if r['gold']['evaluation_tier'] == 'strict'),
            'warning': 'Filename overlap documents contamination; non-overlapping adjacent frames are not independent events.'}
    manual_summary['contact_sheets'] = contact_sheets(
        [r for r in manual_results if (r['gold']['evaluation_tier'] == 'strict' and r['result_kind'] != 'accepted_expected')
         or r.get('transition_no_clear_pass') is False], args.output, 'manual-mismatches')
    manual_report = {'model': str(args.model.resolve()), 'model_sha256': hashlib.sha256(args.model.read_bytes()).hexdigest(),
                     'model_metadata': model.metadata(), 'summary': manual_summary, 'results': manual_results}
    (args.output/'manual-audit.json').write_text(json.dumps(manual_report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    heldout_summary = None
    if args.evaluate_heldout:
        heldout_results = score_cases(model, heldout_cases, args.output)
        heldout_summary = confusion_and_rates(heldout_results)
        heldout_report = {'model_sha256': hashlib.sha256(args.model.read_bytes()).hexdigest(), 'case_bank': banks['heldout'],
                          'summary': heldout_summary, 'results': heldout_results,
                          'contact_sheets': contact_sheets(heldout_results, args.output, 'heldout'),
                          'limitations': ['Frozen synthetic probes with assumed physical depth; not real-world physical validation.']}
        (args.output/'heldout-audit.json').write_text(json.dumps(heldout_report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    totals = defaultdict(Counter)
    raw_candidates = defaultdict(Counter)
    bases = defaultdict(Counter)
    for row in results:
        totals[row['family']][row['result_kind']] += 1
        raw_candidates[row['family']][str(row['raw_prediction']['candidate_state'])] += 1
        bases[row['family']][str(row['decision']['decision_basis'])] += 1
    sheets = {}
    for category, selected in [('critical', [r for r in results if r['result_kind'].startswith('CRITICAL')]),
                               ('false-alerts', [r for r in results if r['result_kind'] == 'false_alert']),
                               ('obstacles', [r for r in results if r['family'] == 'added_obstacle']),
                               ('photometric', [r for r in results if r['family'] == 'photometric'])]:
        sheets[category] = contact_sheets(selected, args.output, category)
    report = {'created_at': datetime.now(timezone.utc).isoformat(), 'model': str(args.model.resolve()),
              'model_sha256': hashlib.sha256(args.model.read_bytes()).hexdigest(), 'model_metadata': model.metadata(),
              'sources': source_metadata, 'total_cases': len(results), 'summary': {key: dict(value) for key, value in totals.items()},
              'frozen_case_banks': banks, 'simulation_confusion': confusion_and_rates(results),
              'manual_evaluation': manual_summary, 'manual_results_file': 'manual-audit.json',
              'heldout_evaluation': heldout_summary,
              'runtime_source_sha256_before_evaluation': runtime_hashes,
              'runtime_sources_unchanged_on_disk_during_evaluation': all(
                  hashlib.sha256((ROOT/'capture_service'/name).read_bytes()).hexdigest() == digest
                  for name, digest in runtime_hashes.items()),
              'auditor_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'raw_candidate_counts': {key: dict(value) for key, value in raw_candidates.items()},
              'decision_basis_counts': {key: dict(value) for key, value in bases.items()},
              'linear_feature_sensitivity': feature_sensitivity(model),
              'limitations': ['Synthetic overlays assume, but do not measure, intersection with the physical door plane.',
                              'Photometric transforms preserve assigned source labels by construction; severe visibility loss may reasonably abstain.',
                              'These counterexamples are development probes, not a representative held-out event test or physical validation.',
                              'No predictions, model confidence, reference distances or runtime decision policies are mocked.'],
              'contact_sheets': sheets, 'results': results}
    destination = args.output/'audit.json'
    destination.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(json.dumps({'report': str(destination.resolve()), 'total_cases': len(results),
                      'summary': report['summary'], 'manual_strict': manual_summary['strict'],
                      'manual_review_uncertainty_count': manual_summary['review_uncertainty']['count'],
                      'manual_transition': manual_summary['transition'],
                      'frozen_case_banks': banks, 'heldout_evaluation': heldout_summary,
                      'contact_sheets': sheets}, indent=2))


if __name__ == '__main__':
    main()
