import unittest
from tools.select_clearance_boundary import select_boundary


class BoundarySelectionTests(unittest.TestCase):
    def test_does_not_trade_obstacle_misses_or_clear_coverage_for_an_attractive_cutoff(self):
        experiments=[];paired=[]
        for value,fit,obstacles,clear in ((.02,True,True,False),(.04,True,True,True),(.06,True,False,True),(.01,False,True,True)):
            limits={'clear_max':value,'blocked_min':value+.000001}
            experiments.append({'thresholds':limits,'admissible':fit})
            paired.append({'thresholds':limits,'fitting_admissible':fit,'comparison':{'no_new_obstacle_misses':obstacles,'clear_coverage_not_reduced':clear}})
        self.assertEqual(select_boundary(experiments,paired)['thresholds']['clear_max'],.04)
        paired[1]['comparison']['no_new_obstacle_misses']=False
        with self.assertRaises(ValueError):select_boundary(experiments,paired)


if __name__=='__main__':unittest.main()
