import unittest

from tools.calibrate_door_quality_guard import guarded_radius


class GuardedRadiusTests(unittest.TestCase):
    def test_overlapping_derivative_can_remain_unknown_while_originals_stay_supported(self):
        radius = guarded_radius([.1, .15], [.2, .6], [.4, .8], .9)
        self.assertAlmostEqual(radius, .3)
        self.assertGreaterEqual(radius, .15)
        self.assertLess(radius, .4)

    def test_original_positive_overlap_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'overlap'):
            guarded_radius([.5], [.1], [.4], 1)

    def test_calibration_never_expands_the_existing_radius(self):
        self.assertEqual(guarded_radius([.1], [.2], [.8], .25), .25)
        with self.assertRaisesRegex(ValueError, 'shrinking'):
            guarded_radius([.3], [], [.8], .2)

    def test_missing_or_nonfinite_evidence_is_refused(self):
        for args in (([], [], [.5], 1), ([.1], [], [], 1), ([float('nan')], [], [.5], 1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                guarded_radius(*args)


if __name__ == '__main__':
    unittest.main()
