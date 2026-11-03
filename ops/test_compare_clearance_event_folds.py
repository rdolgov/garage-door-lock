import unittest
from ops.compare_clearance_event_folds import aligned_provenance,compare_scores


class PairedEventChecks(unittest.TestCase):
    def test_renaming_an_event_keeps_the_original_and_derivatives_in_one_current_group(self):
        original=[{'source_id':'a','event_id':'old','augmentation':'original'},
                  {'source_id':'a','event_id':'old','augmentation':'shadow'},
                  {'source_id':'b','event_id':'other','augmentation':'original'}]
        aligned=aligned_provenance(original,{'a':'merged'})
        self.assertEqual([r['source_id'] for r in aligned if r['event_id']!='merged'],['b'])
        self.assertEqual(original[0]['event_id'],'old')

    def test_equal_total_misses_cannot_hide_a_new_missed_obstacle(self):
        baseline=[{'id':'a','expected':'open_blocked','blocked_score':.01},
                  {'id':'b','expected':'open_blocked','blocked_score':.8},
                  {'id':'c','expected':'open_clear','blocked_score':.8}]
        candidate=[dict(r) for r in baseline];candidate[0]['blocked_score']=.8;candidate[1]['blocked_score']=.01;candidate[2]['blocked_score']=.01
        threshold={'clear_max':.05,'blocked_min':.050001}
        result=compare_scores(baseline,candidate,threshold,threshold)
        self.assertEqual(result['baseline']['false_clear'],result['candidate']['false_clear'])
        self.assertFalse(result['no_new_obstacle_misses']);self.assertEqual(result['new_obstacle_miss_ids'],['b'])
        self.assertTrue(result['clear_coverage_not_reduced'])

    def test_missing_or_relabelled_sources_cannot_appear_as_improvement(self):
        rows=[{'id':'a','expected':'open_blocked','blocked_score':.8}];threshold={'clear_max':.05,'blocked_min':.050001}
        for changed in ([],[dict(rows[0],expected='open_clear')],rows+rows):
            with self.assertRaises(ValueError):compare_scores(rows,changed,threshold,threshold)
        self.assertTrue(compare_scores(rows,rows,threshold,threshold)['no_new_obstacle_misses'])


if __name__=='__main__':unittest.main()
