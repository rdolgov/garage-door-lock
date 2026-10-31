"""Check linear positive support paths beneath the portrait carrier's M5 lug."""
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
WORDS = re.compile(r'([A-Z])([-+]?\d*\.?\d+)')


def main():
    code = (HERE / 'slice-check/plate_1.gcode').read_bytes()
    # CAD print footprint: X -28..-8, Y 5.8..27; lug underside Z17.6.
    # Final project translation is X+128, Y+125.5, Z+0.
    region = [[100., 131.3, 6.2], [120., 152.5, 17.5]]
    pos = {'X': 0., 'Y': 0., 'Z': 0., 'E': 0.}
    absolute, relative_e, feature = True, False, None
    hits = {'Support': [], 'Support interface': []}
    for line in code.decode('utf-8', 'replace').splitlines():
        if line.startswith('; FEATURE: '):
            feature = line.split(': ', 1)[1].strip()
        line = line.split(';', 1)[0].strip().upper()
        if not line:
            continue
        command = line.split()[0]
        values = {key: float(value) for key, value in WORDS.findall(line)}
        if command in ('G90', 'G91'):
            absolute, relative_e = command == 'G90', command == 'G91'
        elif command in ('M82', 'M83'):
            relative_e = command == 'M83'
        elif command == 'G92':
            for key in pos.keys() & values.keys():
                pos[key] = values[key]
        elif command in ('G0', 'G1', 'G2', 'G3'):
            previous = dict(pos)
            for key in ('X', 'Y', 'Z'):
                if key in values:
                    pos[key] = values[key] if absolute else pos[key]+values[key]
            if 'E' in values:
                pos['E'] = pos['E']+values['E'] if relative_e else values['E']
            if command not in ('G0', 'G1') or feature not in hits or pos['E'] <= previous['E']:
                continue
            for point in (previous, pos):
                xyz = [point[key] for key in ('X', 'Y', 'Z')]
                if all(region[0][i] <= xyz[i] <= region[1][i] for i in range(3)):
                    hits[feature].append(xyz)
    data = {name: {'sample_count': len(points),
                   'bounds_mm': [[min(p[i] for p in points) for i in range(3)],
                                 [max(p[i] for p in points) for i in range(3)]] if points else None,
                   'layers': sorted({p[2] for p in points})}
            for name, points in hits.items()}
    checks = {'support_under_lug_zone': bool(hits['Support']),
              'interface_directly_below_lug': bool(hits['Support interface'])
              and abs(max(p[2] for p in hits['Support interface'])-17.4) < 1e-5}
    report = {'gcode_sha256': hashlib.sha256(code).hexdigest(),
              'lug_bottom_z_mm': 17.6, 'checked_support_zone_mm': region,
              'positive_linear_extrusion_samples': data, 'checks': checks,
              'all_checks_passed': all(checks.values()),
              'method': 'Positive G0/G1 extrusion endpoints with native Support/Support interface tags; no firmware or strength simulation.'}
    (HERE / 'lug-support-qa.json').write_text(json.dumps(report, indent=2)+'\n')
    assert report['all_checks_passed'], report
    print(json.dumps(report))


if __name__ == '__main__':
    main()
