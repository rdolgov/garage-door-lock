from copy import deepcopy
import unittest

from ops.replay_composite_candidate import compatible_door_calibration
from ops.audit_mobilenet_release import pipeline_bank_checks


class DoorCalibrationContractTests(unittest.TestCase):
    def setUp(self):
        self.old = {'schema_version': 1, 'feature_schema': 'fixed', 'weights': [1, 2],
                    'mean': [0, 0], 'scale': [1, 1], 'bias': 0,
                    'input': {'width': 720, 'height': 1280, 'rotation_degrees': 90},
                    'roi': [0, .03, .4, .4], 'references': [[1, 1], [2, 2]],
                    'reference_labels': [0, 1], 'thresholds': {'min_confidence': .95},
                    'quality': {'reject_uniform_roi': True}}

    def test_closed_reference_and_stricter_quality_are_narrowly_supported(self):
        new = deepcopy(self.old)
        new['references'].append([3, 3]);new['reference_labels'].append(0)
        new['quality']['min_roi_quantile_range'] = .5 / 255
        new['model_id'] = 'calibrated'
        self.assertTrue(compatible_door_calibration(self.old, self.old))
        self.assertTrue(compatible_door_calibration(new, self.old))
        self.assertFalse(compatible_door_calibration(self.old, new))

    def test_learned_or_geometry_or_gate_changes_are_refused(self):
        for key, value in [('weights', [1, 3]), ('mean', [1, 0]), ('scale', [2, 1]),
                           ('bias', 1), ('roi', [0, 0, 1, 1]),
                           ('thresholds', {'min_confidence': .9}),
                           ('feature_schema', 'new'), ('unexpected_key', 'policy')]:
            with self.subTest(key=key):
                new = deepcopy(self.old);new[key] = value
                self.assertFalse(compatible_door_calibration(new, self.old))

    def test_reference_replacement_open_reference_and_weakened_guard_are_refused(self):
        for change in ('replace', 'delete', 'open', 'bool_label', 'disable_uniform', 'bad_quality'):
            with self.subTest(change=change):
                new = deepcopy(self.old)
                if change == 'replace':new['references'][0] = [3, 3]
                elif change == 'delete':new['references'] = new['references'][:1]
                elif change in ('open', 'bool_label'):
                    new['references'].append([3, 3]);new['reference_labels'].append(1 if change=='open' else False)
                elif change == 'disable_uniform':new['quality']['reject_uniform_roi'] = False
                else:new['quality']['min_roi_quantile_range'] = float('nan')
                self.assertFalse(compatible_door_calibration(new, self.old))


class CombinedBankGateTests(unittest.TestCase):
    def rows(self):
        rows=[{'id':'obstacle-'+str(i),'expected':'open_blocked','state':'open_blocked',
               'can_close':False,'source_kind':'consumed_synthetic_heldout',
               'decision':{'clearance_evaluated':True}} for i in range(158)]
        rows += [{'id':'clear-'+str(i),'expected':'open_clear','state':'open_clear' if i<12 else 'open_blocked',
                  'can_close':i<12,'source_kind':'consumed_synthetic_heldout',
                  'decision':{'clearance_evaluated':True}} for i in range(16)]
        rows.append({'id':'closed','expected':'closed','state':'closed','can_close':None,
                     'source_kind':'consumed_synthetic_heldout','decision':{'clearance_evaluated':False}})
        return rows

    def test_false_closed_or_unknown_after_door_head_cannot_hide_in_conditional_scores(self):
        rows=self.rows();old={r['id']:deepcopy(r) for r in rows}
        self.assertTrue(all(pipeline_bank_checks(rows,old).values()))
        for state in ('closed','unknown','open_clear'):
            changed=deepcopy(rows);changed[0]['state']=state
            self.assertFalse(pipeline_bank_checks(changed,old)['full_pipeline_consumed_bank_obstacles_warned'])
        rows[-1]['decision']['clearance_evaluated']=True
        self.assertFalse(pipeline_bank_checks(rows,old)['full_pipeline_bank_closed_skip_clearance'])

    def test_equal_clear_count_cannot_swap_which_bank_cases_are_accepted(self):
        rows=self.rows();old={r['id']:deepcopy(r) for r in rows}
        rows[158]['state']='open_blocked';rows[170]['state']='open_clear'
        self.assertFalse(pipeline_bank_checks(rows,old)['full_pipeline_bank_clear_ids_preserved'])


if __name__ == '__main__':
    unittest.main()
