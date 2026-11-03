import unittest
import numpy as np

from tools.experiment_night_clearance import model_for, obstacle_cost_weights


class ObstacleCostTests(unittest.TestCase):
    def test_default_cost_reproduces_existing_forest(self):
        x=np.random.default_rng(7).normal(size=(40,6))
        y=np.asarray([0,1]*20); weights=np.linspace(.5,2.,40)
        old=model_for(128,4).fit(x,y,sample_weight=weights)
        new=model_for(128,4).fit(x,y,sample_weight=obstacle_cost_weights(weights,y,1.))
        for before,after in zip(old.estimators_,new.estimators_):
            np.testing.assert_array_equal(before.tree_.threshold,after.tree_.threshold)
            np.testing.assert_array_equal(before.tree_.value,after.tree_.value)
        # Parallel probability summation can differ in its last FP64 bit.
        np.testing.assert_allclose(old.predict_proba(x),new.predict_proba(x),rtol=0,atol=1e-15)

    def test_cost_changes_only_blocked_fitting_mass(self):
        weights=np.asarray([1.,2.,3.,4.]); labels=np.asarray([0,1,0,1])
        np.testing.assert_array_equal(obstacle_cost_weights(weights,labels,4.),[1.,8.,3.,16.])
        np.testing.assert_array_equal(weights,[1.,2.,3.,4.])
        for value in (float('nan'),float('inf'),-1.,0.,.5):
            with self.assertRaises(ValueError):obstacle_cost_weights(weights,labels,value)


if __name__=='__main__':unittest.main()
