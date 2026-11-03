"""Select the fusion operating point using its recorded calibration cases only."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--margin',type=float,default=.9);parser.add_argument('--maximum',type=float,default=.75)
    args=parser.parse_args()
    if args.output.exists():raise FileExistsError('Preserve the original calibration artifact.')
    if not 0<args.margin<1 or not 0<args.maximum<1:raise ValueError('Invalid calibration margin.')
    raw=(args.source/'head.json').read_bytes();head=json.loads(raw);report=json.loads((args.source/'training-report.json').read_text())
    values=[x['blocked_score'] for x in report['calibration_predictions'] if x['expected']=='blocked']
    if not values or not all(math.isfinite(x) and 0<=x<=1 for x in values):raise ValueError('Calibration obstacles missing.')
    cutoff=max(.000001,min(args.maximum,min(values)*args.margin))
    head['thresholds']={'clear_max':cutoff,'blocked_min':cutoff+.000001};head['model_id']+='-calibrated-'+hashlib.sha256(raw).hexdigest()[:10]
    head['training']['selection']=f'Calibration-only boundary: {args.margin}x lowest calibration obstacle score, maximum {args.maximum}. Tree votes are not calibrated probabilities.'
    head['training']['source_head_sha256']=hashlib.sha256(raw).hexdigest()
    report.update(model_id=head['model_id'],thresholds=head['thresholds'],training=head['training'])
    args.output.mkdir(parents=True);(args.output/'head.json').write_text(json.dumps(head,separators=(',',':'))+'\n')
    (args.output/'training-report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(head['thresholds']))


if __name__=='__main__':main()
