"""Independent replay of frozen current reviews through real two-stage policy.

No fitting, threshold selection, Pi connection, camera, speaker or GPIO action.
Current saved labels supersede imported historical seeds. Recorded refits and
consumed synthetic banks are development evidence, never independent accuracy.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

import numpy as np
import PIL

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'capture_service'))
from classifier import LinearSceneClassifier
from detection import DetectionManager


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class CountedComponent:
    def __init__(self, component):
        self.component, self.calls = component, 0

    def __getattr__(self,name):
        return getattr(self.component,name)

    def predict(self,*args,**kwargs):
        self.calls += 1
        return self.component.predict(*args,**kwargs)


class ReplayCamera:
    data, timestamp = None, 0.

    def latest(self):
        return self.data,self.timestamp

    def status(self):
        return {'rotation_degrees':90,'connected':self.data is not None}


class ReplayCollection:
    def __init__(self):
        self.camera,self.running = ReplayCamera(),False

    def status(self):
        return {'capture':{'running':self.running}}

    def start(self,settings=None):
        self.running=True

    def stop(self):
        self.running=False


def current_expected(row):
    """Use current saved labels only, never original/imported annotation fields."""
    door, clearance = row['door_state'],row['clearance']
    if door == 'closed':
        if clearance != 'not_applicable':
            raise ValueError('Closed review incorrectly has a clearance label.')
        return 'closed'
    if door == 'open' and clearance in ('clear','blocked'):
        return 'open_'+clearance
    if door in ('unknown','transition'):
        return 'unknown'
    raise ValueError('Reviewed dataset contains an unscored label combination.')


def summary(rows):
    confusion = defaultdict(Counter)
    for row in rows:
        confusion[row['expected']][row['state']] += 1
    positive = [r for r in rows if r['expected']=='open_clear']
    blocked = [r for r in rows if r['expected']=='open_blocked']
    closed = [r for r in rows if r['expected']=='closed']
    unknown = [r for r in rows if r['expected']=='unknown']
    return {'count':len(rows),'confusion':{k:dict(v) for k,v in confusion.items()},
            'clear_count':len(positive),'clear_accepted':sum(r['state']=='open_clear' for r in positive),
            'clear_acceptance_rate':sum(r['state']=='open_clear' for r in positive)/len(positive) if positive else None,
            'clear_false_warning':sum(r['state']=='open_blocked' for r in positive),
            'clear_unconfirmed':sum(r['state']=='unknown' for r in positive),
            'clear_false_closed':sum(r['state']=='closed' for r in positive),
            'blocked_count':len(blocked),'false_clear':sum(r['state']=='open_clear' for r in blocked),
            'blocked_warned':sum(r['state']=='open_blocked' for r in blocked),
            'blocked_unconfirmed_silent':sum(r['state']=='unknown' for r in blocked),
            'blocked_false_closed_silent':sum(r['state']=='closed' for r in blocked),
            'closed_count':len(closed),'closed_correct':sum(r['state']=='closed' for r in closed),
            'closed_false_warning':sum(r['state']=='open_blocked' for r in closed),
            'unknown_transition_count':len(unknown),'unknown_transition_false_clear':sum(r['state']=='open_clear' for r in unknown),
            'clearance_calls_on_closed_or_unknown_head':sum(r['clearance_call_count'] for r in rows
                if r['raw_prediction'].get('door_state') in ('closed','unknown')),
            'clearance_evaluated_on_expected_closed':sum(r['clearance_call_count']>0 for r in closed),
            'assessment_counts':dict(Counter(r['raw_prediction'].get('clearance_assessment','not_recorded') for r in rows))}


def load_reviewed(path):
    document=json.loads(Path(path).read_text(encoding='utf-8'))
    items=document['items']
    if not items or len({r['id'] for r in items})!=len(items):
        raise ValueError('Expected nonempty, distinct frozen current-review records.')
    cases=[]
    for item in items:
        data_path=Path(item.get('path') or item['image_path'])
        expected_sha=item['image_sha256']
        if sha(data_path)!=expected_sha:
            raise ValueError('Reviewed image checksum differs: '+item['id'])
        # Unconfirmed near-black views are rejection checks, never fit targets.
        if item.get('review_status')!='reviewed' and item['door_state']!='unknown':
            raise ValueError('Dataset includes an unreviewed positive label.')
        cases.append({'id':item['id'],'path':str(data_path.resolve()),'filename':item['filename'],
                      'expected':current_expected(item),'door_label':item['door_state'],
                      'clearance_label':item['clearance'],'reviewed_by':item['reviewed_by'],
                      'revision':item['revision'],'event_id':item['event_id'],'image_sha256':expected_sha,
                      'capture_session_group':item.get('capture_session_group'),
                      'review_status':item.get('review_status'),
                      'source_kind':'current_reviewed_recorded','label_source':'current_saved_ui_fields'})
    human=[r for r in cases if r['reviewed_by']=='user']
    if Counter(r['expected'] for r in human if r['expected'].startswith('open_'))!=Counter({'open_clear':9,'open_blocked':35}):
        raise ValueError('Human reviewed35blocked/9clear gate population changed.')
    return document,cases


def synthetic_cases(root):
    cases=[]
    for bank in ('development','heldout'):
        manifest_path=root/'data/audit/frozen-cases-v1'/bank/'manifest.json'
        document=json.loads(manifest_path.read_text())
        for item in document['cases']:
            path=manifest_path.parent/item['image']
            if sha(path)!=item['sha256']:
                raise ValueError('Consumed synthetic case checksum differs.')
            cases.append({'id':item['case_id'],'path':str(path.resolve()),'filename':path.name,
                          'expected':item['expected'],'door_label':'closed' if item['expected']=='closed' else 'open',
                          'clearance_label':'not_applicable' if item['expected']=='closed' else 'blocked' if item['expected']=='open_blocked' else 'clear',
                          'reviewed_by':'simulation','revision':0,'event_id':'consumed-'+bank,
                          'image_sha256':item['sha256'],'source_kind':'consumed_synthetic_'+bank,
                          'label_source':'2D_assumed_depth_engineering_case','bank_manifest_sha256':sha(manifest_path)})
    return cases


def make_bundle(door_path,clearance_path,manifest_sha):
    door=json.loads(Path(door_path).read_text());clearance=json.loads(Path(clearance_path).read_text())
    return {'schema_version':2,'feature_schema':'door-first-v1','input':{'rotation_degrees':90,'width':720,'height':1280},
            'model_id':'reviewed-v7-independent-audit-components','trained_at':datetime.now(timezone.utc).isoformat(),
            'scene_id':'garage-portrait-fixed-view-v1','clearance_enabled':True,'clearance_disabled_reason':None,
            'door_model':door,'clearance_model':clearance,
            'training':{'manifest_sha256':manifest_sha,'door_sha256':sha(door_path),'clearance_sha256':sha(clearance_path),
                        'note':'In-memory audit bundle only; actual component JSON is unchanged.'}}


def audit_payload(payload,cases):
    model=LinearSceneClassifier.from_dict(payload)
    model.door_model=CountedComponent(model.door_model)
    model.clearance_model=CountedComponent(model.clearance_model)
    outputs=[];clock=[1000.]
    with tempfile.TemporaryDirectory(prefix='reviewed-v7-audit-') as folder:
        directory=Path(folder);(directory/'models').mkdir();(directory/'models/active.json').write_text('{}')
        collection=ReplayCollection()
        detector=DetectionManager(collection,directory,clock=lambda:clock[0],classifier_loader=lambda _:model)
        try:
            for case in cases:
                data=Path(case['path']).read_bytes()
                collection.camera.data=data
                before=(model.door_model.calls,model.clearance_model.calls)
                started=time.perf_counter()
                raw=model.predict(data,rotation_degrees=90)
                detector.set_mode('collect',return_status=False);detector.set_mode('detect',return_status=False)
                stages=[]
                for _ in range(3):
                    clock[0]+=.5;collection.camera.timestamp=clock[0]
                    detector._observe_once();stages.append(detector.status()['state'])
                decision=detector.status();decision.pop('model',None)
                outputs.append({**case,'state':decision['state'],'can_close':decision['can_close'],
                                'raw_prediction':raw,'decision':decision,'three_fresh_states':stages,
                                'door_call_count':model.door_model.calls-before[0],
                                'clearance_call_count':model.clearance_model.calls-before[1],
                                'elapsed_ms':(time.perf_counter()-started)*1000})
        finally:
            detector.close()
    return model.metadata(),outputs


def grouped_evaluations(rows):
    recorded=[r for r in rows if r['source_kind']=='current_reviewed_recorded']
    groups={
        'recorded_all':recorded,
        'strict_open':[r for r in recorded if r['expected'].startswith('open_')],
        'human_reviewed':[r for r in recorded if r['reviewed_by']=='user'],
        'human_closed':[r for r in recorded if r['reviewed_by']=='user' and r['expected']=='closed'],
        'human_blocked35':[r for r in recorded if r['reviewed_by']=='user' and r['expected']=='open_blocked'],
        'human_clear9':[r for r in recorded if r['reviewed_by']=='user' and r['expected']=='open_clear'],
        'closed':[r for r in recorded if r['expected']=='closed'],
        'dusk_closed4':[r for r in recorded if r['event_id'].startswith('closed-dusk-')],
        'unknown_transition':[r for r in recorded if r['door_label'] in ('unknown','transition')],
        'night_latest':[r for r in recorded if r.get('capture_session_group','') and r['capture_session_group'].startswith('night-session-')],
        'consumed_simulation90':[r for r in rows if r['source_kind']=='consumed_synthetic_development'],
        'consumed_simulation100':[r for r in rows if r['source_kind']=='consumed_synthetic_heldout']}
    return {name:{'name':name,'kind':'development_regression' if name.startswith('consumed_') else 'current_label_refit_replay',
                  'scope':'Current saved reviews; contains refit/training overlap, not independent validation.' if not name.startswith('consumed_')
                  else 'Previously consumed2D synthetic cases with assumed physical depth; not a held-out physical test.',
                  'metrics':summary(items),'predictions':items} for name,items in groups.items()}


def hard_gates(evaluations):
    human=evaluations['human_blocked35']['metrics'];clear=evaluations['human_clear9']['metrics']
    recorded=evaluations['recorded_all']['metrics'];dusk=evaluations['dusk_closed4']['metrics']
    return {'human35_population_present':human['blocked_count']==35,
            'human35_zero_false_clear':human['false_clear']==0,
            'human35_no_false_closed_silence':human['blocked_false_closed_silent']==0,
            'human_clear_not_degenerate':clear['clear_count']==9 and clear['clear_accepted']>0,
            'human_closed_correct':evaluations['human_closed']['metrics']['closed_correct']==evaluations['human_closed']['metrics']['closed_count'],
            'all_reviewed_blocked_zero_false_clear':recorded['false_clear']==0,
            'no_open_frame_false_closed':recorded['clear_false_closed']==0 and recorded['blocked_false_closed_silent']==0,
            'all_recorded_clear_accepted':recorded['clear_accepted']==recorded['clear_count'],
            'all_recorded_blocked_warned':recorded['blocked_warned']==recorded['blocked_count'],
            'all_recorded_closed_correct':recorded['closed_correct']==recorded['closed_count'],
            'unknown_transition_rejected':all(r['state']=='unknown' for r in evaluations['unknown_transition']['predictions']),
            'dusk_four_closed_correct':dusk['closed_count']==4 and dusk['closed_correct']==4,
            'closed_unknown_head_skips_clearance':recorded['clearance_calls_on_closed_or_unknown_head']==0,
            'recorded_closed_frames_never_invoke_clearance':recorded['clearance_evaluated_on_expected_closed']==0}


def compare(evaluations_a,evaluations_b):
    output={}
    for name in evaluations_b:
        a,b=evaluations_a[name],evaluations_b[name]
        indexed={r['id']:r for r in a['predictions']}
        changed=[{'id':r['id'],'path':r['path'],'expected':r['expected'],'reviewed_by':r['reviewed_by'],
                  'baseline_state':indexed[r['id']]['state'],'candidate_state':r['state'],'event_id':r['event_id']}
                 for r in b['predictions'] if indexed[r['id']]['state']!=r['state']]
        output[name]={'baseline_metrics':a['metrics'],'candidate_metrics':b['metrics'],'changed_cases':changed}
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,default=ROOT/'data/training-reviewed-v7-20261102T004311Z/manifest.json')
    parser.add_argument('--baseline',type=Path,default=ROOT/'data/models/door-first-v6/binary-evaluation.json')
    parser.add_argument('--candidate',type=Path)
    parser.add_argument('--door-model',type=Path)
    parser.add_argument('--clearance-model',type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'data/audit/reviewed-v7')
    parser.add_argument('--skip-simulations',action='store_true')
    parser.add_argument('--expected-pillow-version',help='Fail before replay if the active JPEG preprocessing version differs.')
    args=parser.parse_args()
    if args.candidate is None and not(args.door_model and args.clearance_model):
        parser.error('Provide --candidate or both --door-model and --clearance-model.')
    if (args.output/'report.json').exists():
        raise ValueError('Audit output exists; choose a new output directory to preserve evidence.')
    if args.expected_pillow_version and PIL.__version__ != args.expected_pillow_version:
        raise ValueError('Active Pillow version '+PIL.__version__+' differs from requested '+args.expected_pillow_version+'.')
    manifest_sha=sha(args.manifest);document,cases=load_reviewed(args.manifest)
    if not args.skip_simulations:
        cases+=synthetic_cases(ROOT)
    source_paths={'manifest':args.manifest,'baseline':args.baseline}
    if args.candidate:
        candidate=json.loads(args.candidate.read_text());source_paths['candidate']=args.candidate
    else:
        candidate=make_bundle(args.door_model,args.clearance_model,manifest_sha)
        source_paths.update(door_model=args.door_model,clearance_model=args.clearance_model)
    input_shas={name:sha(path) for name,path in source_paths.items()}
    started=time.monotonic()
    baseline_metadata,baseline_rows=audit_payload(json.loads(args.baseline.read_text()),cases)
    candidate_metadata,candidate_rows=audit_payload(candidate,cases)
    baseline_evaluations=grouped_evaluations(baseline_rows);evaluations=grouped_evaluations(candidate_rows)
    gates=hard_gates(evaluations)
    gates['frozen_inputs_unchanged']=all(sha(path)==input_shas[name] for name,path in source_paths.items())
    gates['canonical_source_images_unchanged']=all(sha(r['path'])==r['image_sha256'] for r in cases)
    report={'audited_at':datetime.now(timezone.utc).isoformat(),'dataset_id':document['dataset_id'],
            'manifest_sha256':manifest_sha,'input_sha256':input_shas,'baseline_model':baseline_metadata,
            'candidate_model':candidate_metadata,'current_label_summary':document['summary'],
            'gates':gates,'all_hard_gates_passed':all(gates.values()),'evaluations':evaluations,
            'baseline_evaluations':baseline_evaluations,'comparisons':compare(baseline_evaluations,evaluations),
            'elapsed_seconds':time.monotonic()-started,'reserved120_read':False,'no_training_or_hardware_actions':True,
            'runtime_versions':{'python':sys.version,'pillow':PIL.__version__,'pillow_module':str(Path(PIL.__file__).resolve()),
                                'numpy':np.__version__,'numpy_module':str(Path(np.__file__).resolve())},
            'runtime_source_sha256':{name:sha(ROOT/'capture_service'/name) for name in ('classifier.py','door_first.py','detection.py','door_state_v2.py','spatial_clearance.py')},
            'limitations':['Recorded refit replays overlap fitting/tuning; zero errors here are not independent generalization.',
                           'Human-current labels supersede all original assistant/frozen seed labels.',
                           'Three timestamped copies per JPEG test stable policy/hysteresis, not real video reaction time.',
                           'Old90/100 synthetic banks are consumed development regressions, with assumed depth, not physical proof.',
                           'Nonzero clear acceptance is shown explicitly; no blanket-blocking success claim.',
                           'This report is read-only evidence; deployment and rollback are separate actions.']}
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({'report':str((args.output/'report.json').resolve()),'all_hard_gates_passed':report['all_hard_gates_passed'],
                      'gates':gates,'candidate':{name:value['metrics'] for name,value in evaluations.items()},
                      'baseline_human_reviewed':baseline_evaluations['human_reviewed']['metrics'],'elapsed_seconds':report['elapsed_seconds']},indent=2))
    return 0 if report['all_hard_gates_passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
