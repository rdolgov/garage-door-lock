import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT=Path(__file__).resolve().parents[1]


class DatasetHoldoutTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        self.rows=[]

    def add_row(self,event,door='open',clearance='clear',**extra):
        index=len(self.rows)
        raw=('hash-verified source '+str(index)).encode()
        path=self.root/(str(index)+'.jpg')
        path.write_bytes(raw)
        row={'id':hashlib.sha256(raw).hexdigest(),'image_path':str(path),
             'event_id':event,'door_state':door,'clearance':clearance,
             'review_status':'reviewed','width':720,'height':1280,**extra}
        self.rows.append(row)
        return row

    def run_freezer(self,*groups,output=None):
        source=self.root/'reviews.jsonl'
        source.write_text(''.join(json.dumps(r)+'\n' for r in self.rows),encoding='utf-8')
        output=output or self.root/'frozen.json'
        command=[sys.executable,str(ROOT/'tools/prepare_mobilenet_dataset.py'),
                 '--export',str(source),'--output',str(output)]
        for group in groups:command.extend(['--holdout-group',group])
        return subprocess.run(command,capture_output=True,text=True,cwd=ROOT),output

    def test_repeated_holdouts_exclude_whole_canonical_groups_and_update_counts(self):
        source=self.add_row('night-closed-first','closed','not_applicable')
        self.add_row('night-closed-second','closed','not_applicable')
        # Related derivatives retain their source event; aliases canonicalize
        # together before the complete group is excluded from calibration.
        self.add_row('night-closed-first','closed','not_applicable',
                     source_id=source['id'],variant='gamma')
        morning=self.add_row('new-morning')
        self.add_row('new-morning',source_id=morning['id'],variant='shadow')
        self.add_row('remaining-fit',clearance='blocked')
        self.add_row('bike-and-person',clearance='blocked')
        result,path=self.run_freezer('night-closed-cycle','new-morning')
        self.assertEqual(result.returncode,0,result.stderr)
        frozen=json.loads(path.read_bytes())
        self.assertEqual(frozen['holdout_groups'],['new-morning','night-closed-cycle'])
        held=[r for r in frozen['items'] if r['group'] in frozen['holdout_groups']]
        self.assertEqual(len(held),5)
        self.assertTrue(all(r['split']=='evaluation' for r in held))
        self.assertEqual(frozen['counts'],{
            'evaluation':{'closed/not_applicable':3,'open/clear':2},
            'fit':{'open/blocked':1},'calibration':{'open/blocked':1}})
        # No source or derivative from either held group reaches a fitting or
        # calibration partition consumed by the downstream trainers.
        self.assertFalse(any(r['group'] in frozen['holdout_groups']
                             for r in frozen['items'] if r['split']!='evaluation'))
        self.assertEqual(json.loads(result.stdout)['counts'],frozen['counts'])

    def test_nonexistent_group_rejects_before_creating_output_or_parent(self):
        self.add_row('new-morning')
        output=self.root/'not-created'/'frozen.json'
        result,path=self.run_freezer('new-morning-typo',output=output)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('new-morning-typo',result.stderr)
        self.assertFalse(path.exists())
        self.assertFalse(path.parent.exists())

    def test_default_partitions_and_payload_are_unchanged(self):
        self.add_row('new-morning')
        self.add_row('bike-and-person',clearance='blocked')
        self.add_row('night-closed-first','closed','not_applicable')
        self.add_row('clear-flicker-first')
        self.add_row('unassigned','closed','not_applicable')
        result,path=self.run_freezer()
        self.assertEqual(result.returncode,0,result.stderr)
        frozen=json.loads(path.read_bytes())
        self.assertNotIn('holdout_groups',frozen)
        self.assertEqual([(r['group'],r['split']) for r in frozen['items']],
            [('new-morning','fit'),('bike-and-person','calibration'),
             ('night-closed-cycle','calibration'),('night-flicker-cycle','evaluation'),
             ('closed-hourly-later','evaluation')])
        self.assertEqual(frozen['counts'],{
            'fit':{'open/clear':1},
            'calibration':{'open/blocked':1,'closed/not_applicable':1},
            'evaluation':{'open/clear':1,'closed/not_applicable':1}})
        self.assertEqual(frozen['split_policy'],
            'Fixed event groups declared before fitting; all photometric derivatives inherit their original split. Later hourly Closed block and complete night flicker cycle excluded from fitting/calibration.')
        self.assertTrue(frozen['items'][0]['door_eligible'])
        self.assertTrue(frozen['items'][0]['clearance_eligible'])
        self.assertFalse(frozen['items'][2]['clearance_eligible'])


if __name__=='__main__':unittest.main()
