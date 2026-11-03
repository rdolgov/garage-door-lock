"""Codex worker interface for the desktop review queue. Does not launch training."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from desktop_review.training_queue import TrainingQueue


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root',type=Path,default=ROOT)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('status');sub.add_parser('claim');sub.add_parser('enqueue');sub.add_parser('current')
    update=sub.add_parser('update');update.add_argument('id');update.add_argument('--lease',required=True)
    update.add_argument('--status',choices=['running','completed','failed'],default='running')
    update.add_argument('--phase',default='');update.add_argument('--message',default='')
    args=parser.parse_args();queue=TrainingQueue(args.project_root/'data/desktop-review')
    try:
        if args.command=='status':result=queue.status()
        elif args.command=='claim':result={'job':queue.claim()}
        elif args.command=='current':result={'job':queue.current()}
        elif args.command=='enqueue':result=queue.enqueue({'kind':'retrain'})
        else:result=queue.update(args.id,args.lease,status=args.status,phase=args.phase,message=args.message)
        print(json.dumps(result,ensure_ascii=False))
    finally:queue.close()


if __name__=='__main__':main()
