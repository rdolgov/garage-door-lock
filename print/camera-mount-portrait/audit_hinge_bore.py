"""Audit actual linear AND XY-arc extrusion through the M5 clearance column.

Model extrusion is a failure. Removable slicer support is reported separately.
This is static toolpath geometry, not a firmware or strength simulation.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
WORDS = re.compile(r'([A-Z])([-+]?(?:\d+(?:\.\d*)?|\.\d+))')
TAU = 2 * math.pi
MODEL = {'Inner wall', 'Outer wall', 'Overhang wall', 'Gap infill',
         'Bottom surface', 'Top surface', 'Internal solid infill',
         'Sparse infill', 'Floating vertical shell', 'Bridge'}
SUPPORT = {'Support', 'Support interface', 'Support transition'}


def line_distance(a, b, target):
    dx, dy = b[0]-a[0], b[1]-a[1]
    length2 = dx*dx+dy*dy
    t = max(0., min(1., ((target[0]-a[0])*dx+(target[1]-a[1])*dy)/length2)) if length2 else 0.
    return math.hypot(a[0]+t*dx-target[0], a[1]+t*dy-target[1])


def arc_distance(a, b, values, clockwise, target):
    center = (a[0]+values.get('I', 0.), a[1]+values.get('J', 0.))
    radius = math.hypot(a[0]-center[0], a[1]-center[1])
    start = math.atan2(a[1]-center[1], a[0]-center[0])
    end = math.atan2(b[1]-center[1], b[0]-center[0])
    toward = math.atan2(target[1]-center[1], target[0]-center[0])
    sweep = ((start-end) if clockwise else (end-start)) % TAU
    if math.hypot(b[0]-a[0], b[1]-a[1]) < 1e-8:
        sweep = TAU
    offset = ((start-toward) if clockwise else (toward-start)) % TAU
    candidates = [math.dist(a[:2], target), math.dist(b[:2], target)]
    if offset <= sweep+1e-8:
        candidates.append(abs(math.dist(center, target)-radius))
    return min(candidates)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gcode', type=Path, default=HERE/'slice-check-v2/plate_1.gcode')
    parser.add_argument('--report', type=Path, default=HERE/'hinge-bore-toolpath-qa.json')
    parser.add_argument('--require-no-support', action='store_true')
    args = parser.parse_args()
    qa = json.loads((HERE/'project-qa.json').read_text())
    # portrait_print_pose maps LOCAL_PIVOT(-18,0,-18) to (-18,18,25).
    offset = qa['source_translation_mm']
    target = (-18.+offset[0], 18.+offset[1])
    core = 2.5  # A 5 mm bolt inside the nominal 5.5 mm clearance hole.
    height = qa['size_mm'][2]
    pos = dict(X=0., Y=0., Z=0., E=0.)
    absolute, relative_e, feature, plane = True, False, '', 'G17'
    crossings = defaultdict(list)
    distances = defaultdict(list)
    road_edges = defaultdict(list)
    checked = defaultdict(int)
    unsupported = []
    line_width = .45
    raw = args.gcode.read_bytes()
    for number, line in enumerate(raw.decode('utf-8', 'replace').splitlines(), 1):
        if line.startswith('; FEATURE: '):
            feature = line.split(': ', 1)[1].strip()
        elif line.startswith('; LINE_WIDTH: '):
            line_width = float(line.split(': ', 1)[1])
        content = line.split(';', 1)[0].strip().upper()
        if not content:
            continue
        command = content.split()[0]
        values = {key: float(value) for key, value in WORDS.findall(content)}
        if command in ('G17', 'G18', 'G19'):
            plane = command
        elif command in ('G90', 'G91'):
            absolute, relative_e = command == 'G90', command == 'G91'
        elif command in ('M82', 'M83'):
            relative_e = command == 'M83'
        elif command == 'G92':
            for key in pos.keys() & values.keys():
                pos[key] = values[key]
        elif command in ('G0', 'G1', 'G2', 'G3'):
            old = dict(pos)
            for key in ('X', 'Y', 'Z'):
                if key in values:
                    pos[key] = values[key] if absolute else pos[key]+values[key]
            if 'E' in values:
                pos['E'] = pos['E']+values['E'] if relative_e else values['E']
            if (feature not in MODEL | SUPPORT or pos['E'] <= old['E']
                    or max(pos['Z'], old['Z']) < 0 or min(pos['Z'], old['Z']) > height):
                continue
            a = (old['X'], old['Y'], old['Z'])
            b = (pos['X'], pos['Y'], pos['Z'])
            if command in ('G2', 'G3'):
                if plane != 'G17' or 'R' in values or not ('I' in values or 'J' in values):
                    unsupported.append(number)
                    continue
                distance = arc_distance(a, b, values, command == 'G2', target)
                checked['arcs'] += 1
            else:
                if math.dist(a[:2], b[:2]) < 1e-8:
                    continue  # Detract/prime without XY path is not a printed line.
                distance = line_distance(a, b, target)
                checked['linear'] += 1
            category = 'model' if feature in MODEL else 'support'
            distances[category].append(distance)
            road_edges[category].append(distance-line_width/2)
            if distance < core-1e-5:
                crossings[category].append({'line': number, 'feature': feature,
                                            'z_mm': b[2], 'distance_mm': distance})
    checks = {'model_does_not_cross_5mm_column': not crossings['model'],
              'nominal_model_road_edges_clear_5mm_column': min(road_edges['model']) > core,
              'all_extrusion_arcs_supported': not unsupported,
              'linear_and_arc_paths_checked': checked['linear'] > 0 and checked['arcs'] > 0}
    if args.require_no_support:
        checks['support_does_not_cross_5mm_column'] = not crossings['support']
        checks['nominal_support_road_edges_clear_5mm_column'] = min(road_edges['support']) > core if road_edges['support'] else True
    report = {'gcode': str(args.gcode), 'sha256': hashlib.sha256(raw).hexdigest(),
              'project_sha256': qa['project_sha256'], 'source_sha256': qa['source_sha256'],
              'bore_center_xy_mm': target, 'audited_radius_mm': core,
              'full_part_z_mm': [0, height], 'checked_paths': dict(checked),
              'minimum_model_path_radius_mm': min(distances['model']),
              'minimum_support_path_radius_mm': min(distances['support']) if distances['support'] else None,
              'minimum_model_nominal_road_inner_radius_mm': min(road_edges['model']),
              'minimum_support_nominal_road_inner_radius_mm': min(road_edges['support']) if road_edges['support'] else None,
              'model_crossings': crossings['model'], 'support_crossings': crossings['support'],
              'support_cleanup_required': bool(crossings['support']),
              'unsupported_arc_lines': unsupported, 'checks': checks,
              'all_checks_passed': all(checks.values()),
              'method': 'Exact XY line-segment and I/J arc distances for positive-E model and all three native support features; nominal road edges use declared LINE_WIDTH (0.45 fallback). No firmware or physical extrusion simulation.'}
    args.report.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({'all_checks_passed': report['all_checks_passed'], 'checks': checks,
                      'model_crossings': len(crossings['model']),
                      'support_crossings': len(crossings['support']),
                      'checked_paths': dict(checked),
                      'minimum_model_path_radius_mm': report['minimum_model_path_radius_mm']}))
    if not report['all_checks_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
