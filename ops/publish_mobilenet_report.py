"""Publish verified local CNN evidence to the existing desktop Models page.

Reads receipts only; never trains, deploys, changes labels or contacts the Pi.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('model','audit','comparison','paired','sequence','deployment'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    model=read(args.model);audit=read(args.audit);comparison=read(args.comparison)
    paired=read(args.paired);sequence=read(args.sequence);deployment=read(args.deployment)
    digest=sha(args.model)
    if not (audit['all_checks_passed'] is True and deployment['all_checks_passed'] is True
            and deployment['installed'] is True and not deployment['rolled_back']
            and audit['candidate_sha256']==deployment['candidate_sha256']==comparison['models']['candidate']==digest
            and all(audit['source_hashes'][key]==sha(path) for key,path in
                    [('comparison',args.comparison),('paired',args.paired),('sequence',args.sequence)])):
        raise ValueError('Reports do not prove this exact model was verified and installed.')
    rows=audit['results'];confusion=defaultdict(Counter)
    for row in rows:confusion[row['expected']][row['state']]+=1
    clear=[r for r in rows if r['expected']=='open_clear']
    closed=[r for r in rows if r['expected']=='closed']
    blocked=[r for r in rows if r['expected']=='open_blocked']
    metrics={'count':len(rows),'confusion':dict(confusion),'clear_count':len(clear),
             'clear_accepted':sum(r['state']=='open_clear' for r in clear),
             'blocked_count':len(blocked),'blocked_warned':audit['blocked_warned'],
             'blocked_unknown':audit['blocked_unchanged_door_unknown'],
             'false_clear':sum(r['state']=='open_clear' for r in blocked),
             'closed_count':len(closed),'closed_correct':sum(r['state']=='closed' for r in closed)}
    lighting=comparison['lighting_summary']['candidate'];old_lighting=comparison['lighting_summary']['baseline']
    known_unknown=audit['blocked_unchanged_door_unknown']
    head=model['clearance_model'];fit_sources=head['training']['fit_originals']
    prototype_sources=paired['conditional_summary']['candidate']['fit']['count']
    pair_metrics=paired['conditional_summary']['candidate']['evaluation']
    pair_old=paired['conditional_summary']['baseline']['evaluation']
    limitations=[*audit['limitations'],
        'Lighting variants and synthetic obstacle banks are consumed development probes, not independent physical accuracy.',
        f"{lighting['false_warning']} of {lighting['clear_count']} Clear lighting variants still warned in this development grid.",
        f'{known_unknown} partly closing-door Open/blocked sources retain the previous door head Unknown result; these are not audible Blocked warnings.']
    evaluations={
        'final_recorded_and_quality_replay':{'predictions':rows,'metrics':metrics,'kind':'in_sample',
            'scope':f'Current reviewed originals plus quality probes. Final Open-source replay overlaps fitting; {known_unknown} existing door Unknown outcomes are explicitly retained.'},
        'matched_event_prototype_clearance':{'metrics':pair_metrics,
            'predictions':[r for r in paired['conditional_clearance']['candidate'] if r['split']=='evaluation'],
            'kind':'development','scope':f"{prototype_sources}-source fitting prototype; event-separated from that fit but consumed during development. Edge-only baseline accepted {pair_old['clear_accepted']}/{pair_old['clear_count']} Clear and missed {pair_old['false_clear']}/{pair_old['blocked_count']} conditional obstacles. Not final-refit holdout accuracy."},
        'clearance_lighting_grid':{'metrics':lighting,'kind':'regression',
            'scope':f"Common lighting grid on {fit_sources} reviewed Open sources; conditional clearance only. {lighting['false_warning']}/{lighting['clear_count']} false warnings versus {old_lighting['false_warning']}/{old_lighting['clear_count']} before, and {lighting['false_clear']}/{lighting['blocked_count']} false Clear obstacle variants. Sources overlap final fitting; transformations were consumed in development."},
        'consumed_obstacle_bank':{'metrics':comparison['bank_summary']['candidate'],
            'predictions':comparison['banks']['candidate'],'kind':'regression',
            'scope':'Historical consumed synthetic bank, not a fresh or physical validation set.'},
        'ordered_clear_and_closing_sequence':{**sequence['candidate'],'kind':'regression',
            'scope':'Consumed ordered regression: Clear confirmation followed by a static scene, then closing-door observations. Not an independent session.'}}
    report={'model_id':model['model_id'],'trained_at':model['trained_at'],
        'training':{'architecture':head['training']['architecture']+' + independent veto',
                    'veto_architecture':head['guard_model']['training'].get('architecture','HOG/grayscale ExtraTrees'),
                    'door_head':'Unchanged v19 normalized logistic regression with references and quality guard',
                    'encoder_fitting_originals':prototype_sources,'final_clearance_fitting_originals':fit_sources,
                    'final_fit_counts':head['training']['fit_counts'],'final_fusion_examples':head['training']['fit_examples'],
                    'fusion_threshold':head['fusion_threshold'],'edge_veto_threshold':head['guard_threshold'],
                    'limitations':limitations},
        'evaluations':evaluations,'deployment':{**deployment,'live_checks':deployment['checks']},
        'limitations':limitations,'source_hashes':{name:sha(getattr(args,name)) for name in ('model','audit','comparison','paired','sequence','deployment')}}
    output=args.model.parent/'training-report.json'
    output.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({'report':str(output.resolve()),'model_id':model['model_id'],'evaluations':len(evaluations)}))


if __name__=='__main__':main()
