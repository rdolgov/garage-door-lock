"""Audit an advisory CNN release against frozen current labels and prior policy.

All labels remain unchanged. Existing unconfirmed door-position results are
reported separately; only the same abstention from the same door head is allowed.
An added Unknown, clearance failure, false Closed or false Clear fails release.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'capture_service')]
from ops.audit_reviewed_models import audit_payload,current_expected
from ops.replay_composite_candidate import unchanged_unconfirmed_door
from tools.train_reviewed_door import quality_rejection_probes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','baseline','candidate','comparison','paired','paired-candidate','paired-baseline','sequence','output'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():raise FileExistsError('Keep prior release receipts.')
    args.output.mkdir(parents=True);document=json.loads(args.manifest.read_bytes())
    cases=[{'id':r['id'],'path':r['path'],'filename':r['filename'],'image_sha256':r['image_sha256'],
            'expected':current_expected(r),'reviewed_by':r['reviewed_by'],'event_id':r['event_id'],'source_kind':'current_reviewed_recorded'} for r in document['items']]
    for name,data in quality_rejection_probes():
        path=args.output/(name+'.jpg');path.write_bytes(data)
        cases.append({'id':'quality-'+name,'path':str(path.resolve()),'filename':path.name,'image_sha256':hashlib.sha256(data).hexdigest(),
                      'expected':'unknown','reviewed_by':'quality_probe','event_id':'quality-probes','source_kind':'quality_probe'})
    before=json.loads(args.baseline.read_bytes());candidate=json.loads(args.candidate.read_bytes())
    baseline_meta,old=audit_payload(before,cases);candidate_meta,new=audit_payload(candidate,cases)
    old_by_id={r['id']:r for r in old};blocked=[r for r in new if r['expected']=='open_blocked'];clear=[r for r in new if r['expected']=='open_clear'];closed=[r for r in new if r['expected']=='closed']
    existing=[r for r in blocked if unchanged_unconfirmed_door(r['decision'],old_by_id[r['id']]['raw_prediction'])]
    existing_ids={r['id'] for r in existing}
    comparison=json.loads(args.comparison.read_bytes());paired=json.loads(args.paired.read_bytes());sequence=json.loads(args.sequence.read_bytes())
    pair_candidate=json.loads(args.paired_candidate.read_bytes());pair_baseline=json.loads(args.paired_baseline.read_bytes())
    # The frozen main comparison must refer to this exact candidate and source set.
    candidate_sha=hashlib.sha256(args.candidate.read_bytes()).hexdigest();baseline_sha=hashlib.sha256(args.baseline.read_bytes()).hexdigest()
    pair_a=paired['conditional_summary']['baseline']['evaluation'];pair_b=paired['conditional_summary']['candidate']['evaluation']
    def missed(rows):
        return {r['id'] for r in rows if r['split']=='evaluation' and r['expected']=='open_blocked' and r['state']!='open_blocked'}
    head=candidate['clearance_model'];prototype=pair_candidate['clearance_model']
    checks={
        'comparison_candidate_hash':comparison['models']['candidate']==candidate_sha,
        'comparison_baseline_hash':comparison['models']['baseline']==baseline_sha,
        'comparison_labels_hash':comparison['manifest_sha256']==hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        'paired_labels_hash':paired['manifest_sha256']==comparison['manifest_sha256'],
        'paired_candidate_hash':paired['models']['candidate']==hashlib.sha256(args.paired_candidate.read_bytes()).hexdigest(),
        'paired_baseline_hash':paired['models']['baseline']==hashlib.sha256(args.paired_baseline.read_bytes()).hexdigest(),
        'paired_same_door':pair_candidate['door_model']==pair_baseline['door_model']==before['door_model'],
        'paired_encoder_retained':head['onnx_sha256']==prototype['onnx_sha256'],
        'paired_boundaries_retained':all(head[k]==prototype[k] for k in ('fusion_threshold','guard_threshold','thresholds')),
        'paired_forest_recipe_retained':len(head['trees'])==len(prototype['trees'])==128 and all(head['guard_model']['training'][k]==prototype['guard_model']['training'][k] for k in ('trees','depth','min_samples_leaf')),
        'door_component_unchanged':candidate['door_model']==before['door_model'],
        'all_reviewed_blocked_withhold_clear':all(r['can_close'] is not True and r['state'] not in ('open_clear','closed') for r in blocked),
        'blocked_warned_or_same_baseline_door_unknown':all(r['state']=='open_blocked' or r['id'] in existing_ids for r in blocked),
        'all_reviewed_clear_accepted':all(r['state']=='open_clear' for r in clear),
        'all_closed_correct_skip_clearance':all(r['state']=='closed' and not r['decision']['clearance_evaluated'] for r in closed),
        'unknown_and_quality_rejected':all(r['state']=='unknown' for r in new if r['expected']=='unknown'),
        'all_unknown_heads_skip_clearance':all(not r['decision']['clearance_evaluated'] for r in new if r['decision']['door_state']=='unknown'),
        'paired_no_added_obstacle_misses':missed(paired['conditional_clearance']['candidate'])<=missed(paired['conditional_clearance']['baseline']),
        'paired_clear_coverage_not_reduced':pair_b['clear_accepted']>=pair_a['clear_accepted'],
        'all_consumed_bank_obstacles_warned':comparison['bank_summary']['candidate']['false_clear']==0 and comparison['bank_summary']['candidate']['false_closed_on_blocked']==0 and comparison['bank_summary']['candidate']['blocked_unknown']==0 and comparison['bank_summary']['candidate']['blocked_count']==158,
        'lighting_no_added_obstacle_misses':comparison['lighting_summary']['candidate']['false_clear']==0 and comparison['lighting_summary']['candidate']['blocked_unknown']==0,
        'lighting_false_warnings_reduced':comparison['lighting_summary']['candidate']['false_warning']<comparison['lighting_summary']['baseline']['false_warning'],
        'sequence_candidate_hash':sequence['model_sha256']['candidate']==candidate_sha,
        'sequence_baseline_hash':sequence['model_sha256']['baseline']==baseline_sha,
        'sequence_preserved':sequence['all_checks_passed'] is True}
    report={'candidate_sha256':candidate_sha,'baseline_sha256':baseline_sha,'all_checks_passed':all(checks.values()),'checks':checks,
            'hardware_actions':False,'reserved120_read':False,'confusion':dict(Counter(r['expected']+' -> '+r['state'] for r in new)),
            'blocked_warned':sum(r['state']=='open_blocked' for r in blocked),'blocked_unchanged_door_unknown':len(existing),
            'existing_door_unknown_ids':sorted(existing_ids),'clear_accepted':sum(r['state']=='open_clear' for r in clear),
            'source_hashes':{name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in [('manifest',args.manifest),('comparison',args.comparison),('paired',args.paired),('paired_candidate',args.paired_candidate),('paired_baseline',args.paired_baseline),('sequence',args.sequence)]},
            'limitations':['Final replay overlaps model fitting; it is not independent accuracy.','Existing unconfirmed partly closed door frames remain Unknown, with no permission. Their saved Open/blocked labels are retained verbatim.','The event-separated prototype comparison is consumed development evidence; future-session validation remains necessary.'],
            'results':new}
    (args.output/'release-audit.json').write_text(json.dumps(report,indent=2)+'\n')
    replay={'baseline_model_sha256':baseline_sha,'allow_preexisting_door_unknown':True,
            'label_policy':'Current saved labels preserved; the verified baseline can justify only the identical door-position Unknown, never a new clearance failure.',
            'cases':[{k:r[k] for k in ('id','path','filename','image_sha256','expected')} | {'desktop_state':r['state'],'desktop_score':r['decision']['probabilities'].get('open_blocked')} for r in new]}
    (args.output/'replay-manifest.json').write_text(json.dumps(replay,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='results'},indent=2))
    if not report['all_checks_passed']:raise SystemExit(1)


if __name__=='__main__':main()
