"""Add an independent edge-evidence veto; it can only withdraw CNN Clear."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'capture_service'))
from mobilenet_fusion import MobileNetFusion


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('source','guard','output'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--threshold',type=float,default=.4)
    parser.add_argument('--fusion-threshold',type=float,help='Keep the operating point frozen before the final refit.')
    args=parser.parse_args()
    if args.output.exists():raise FileExistsError('Use a fresh guarded model directory.')
    raw=args.source.read_bytes();guard=args.guard.read_bytes();p=json.loads(raw)
    fusion_threshold=args.fusion_threshold or p['thresholds']['clear_max']
    identity=hashlib.sha256(guard+json.dumps([fusion_threshold,args.threshold]).encode()).hexdigest()[:10]
    p.update(guard_model=json.loads(guard),fusion_threshold=fusion_threshold,guard_threshold=args.threshold,
             thresholds={'clear_max':.5,'blocked_min':.500001},model_id=p['model_id']+'-edge-veto-'+identity)
    p['training']['edge_veto']={'guard_sha256':hashlib.sha256(guard).hexdigest(),'fusion_head_sha256':hashlib.sha256(raw).hexdigest(),
                               'policy':'Clear requires both CNN/HOG fusion acceptance and edge evidence below the veto threshold. Either branch can withdraw Clear. Normalized evidence is not a calibrated safety probability.',
                               'threshold':args.threshold,'limitation':'Developed against consumed project regressions; an independent future-session test is still required.'}
    MobileNetFusion.from_dict(p);args.output.mkdir(parents=True)
    (args.output/'head.json').write_text(json.dumps(p,separators=(',',':'))+'\n')
    print(json.dumps({'model_id':p['model_id'],'guard_threshold':args.threshold,'bytes':(args.output/'head.json').stat().st_size}))


if __name__=='__main__':main()
