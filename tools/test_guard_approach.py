"""Tests for source exclusion and masked estimator export, without photos."""
import copy
import unittest

import numpy as np

from tools.train_guard_approach import (RECIPES, FEATURE_COUNT, feature_mask,
    selected_sources, fitting_mask, stable_gradient_mask, estimator_for,
    export_model, verify_export, reporting_scope, event_mass_weights)
from tools.train_reviewed_clearance import event_class_weights


class GuardApproachTests(unittest.TestCase):
    def test_default_and_identity_event_mass_preserve_exact_legacy_weights(self):
        pv = [{'event_id': event, 'label': label} for event, label in
              [('old', 0), ('new', 0), ('old', 1), ('new', 1)]]
        base = np.array([1., .5, .7, .3])
        expected = event_class_weights(pv, base)
        for mapping in (None, {}, {'new': 1.}):
            np.testing.assert_array_equal(event_mass_weights(pv, base, mapping), expected)

    def test_event_mass_treats_derivatives_together_and_preserves_each_class_total(self):
        pv = [{'event_id': event, 'label': label, 'augmentation': variant}
              for event, label, variant in [('old', 0, 'original'), ('new', 0, 'original'),
                  ('new', 0, 'shadow'), ('old', 1, 'original'),
                  ('new', 1, 'assumed_depth_occlusion'), ('new', 1, 'shadow_of_obstacle')]]
        base = np.array([1., 1., .5, 1., .7, .35])
        legacy = event_class_weights(pv, base)
        changed = event_mass_weights(pv, base, {'new': .1})
        labels = np.array([row['label'] for row in pv])
        for label in (0, 1):
            self.assertAlmostEqual(changed[labels == label].sum(), legacy[labels == label].sum())
        self.assertAlmostEqual(changed[1]/changed[2], legacy[1]/legacy[2])
        self.assertAlmostEqual(changed[4]/changed[5], legacy[4]/legacy[5])
        self.assertAlmostEqual((changed[1]/legacy[1])/(changed[0]/legacy[0]), .1)
        self.assertAlmostEqual((changed[4]/legacy[4])/(changed[3]/legacy[3]), .1)

    def test_event_mass_refuses_missing_events_and_invalid_factors(self):
        pv = [{'event_id':'fit', 'label':0}, {'event_id':'fit', 'label':1}]
        for mapping in ([], {'held': .1}, {'fit': 0}, {'fit': -1}, {'fit': 1.1},
                        {'fit': True}, {'fit': float('nan')}, {'fit': float('inf')}, {'fit':'0.5'}):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                event_mass_weights(pv, np.ones(2), mapping)

    def test_reports_distinguish_cache_integrity_from_fitting_and_selection(self):
        prototype = reporting_scope('prototype')
        final = reporting_scope('final')
        self.assertTrue(prototype['held_sources_read_for_integrity'])
        self.assertFalse(prototype['held_sources_used_for_fitting'])
        self.assertTrue(final['held_sources_used_for_fitting'])
        self.assertTrue(final['final_fitting_overlaps_calibration_and_evaluation'])
        self.assertFalse(prototype['held_performance_used_for_training_or_selection'])
        self.assertFalse(final['held_performance_used_for_training_or_selection'])
        self.assertIn('External candidate comparisons', prototype['held_data_use_scope'])
        self.assertNotIn('evaluation_opened', prototype)

    def test_feature_masks_retain_schema_and_critical_regions(self):
        all_columns = feature_mask('all')
        gradients = feature_mask('gradients')
        lower = feature_mask('threshold-floor')
        self.assertEqual(len(all_columns), FEATURE_COUNT)
        self.assertEqual(int(all_columns.sum()), 6076)
        self.assertEqual(int(gradients.sum()), 5292)
        self.assertEqual(int(lower.sum()), 3024)
        self.assertFalse(gradients[1404:1628].any())  # Threshold gray cells.
        self.assertFalse(lower[3488:].any())  # Entire hatch view excluded.
        self.assertTrue(lower[:1404].all())
        with self.assertRaises(ValueError):
            feature_mask('unknown')

    def test_whole_event_and_all_derivative_exclusion(self):
        row = dict(clearance_eligible=True, door_state='open', clearance='clear')
        doc = {'items': [dict(row, id='fit', group='earlier', split='fit'),
                         dict(row, id='held', group='morning', split='evaluation')]}
        selected = selected_sources(doc, 'prototype')
        pv = [{'source_id':'held', 'augmentation':'original'},
              {'source_id':'fit', 'augmentation':'original'},
              {'source_id':'held', 'augmentation':'assumed_depth_occlusion'},
              {'source_id':'fit', 'augmentation':'shadow_left'}]
        np.testing.assert_array_equal(fitting_mask(pv, selected), [False, True, False, True])
        self.assertEqual(len(selected_sources(doc, 'final')), 2)
        broken = copy.deepcopy(doc)
        broken['items'][1]['group'] = 'earlier'
        with self.assertRaisesRegex(ValueError, 'Whole event'):
            selected_sources(broken, 'prototype')

    def test_stability_mask_is_balanced_across_all_rois(self):
        # Make the first half of each ROI's HOG columns invariant, the second
        # half change under photometric nuisance. Grayscale is never eligible.
        original = np.arange(FEATURE_COUNT, dtype=float)/10000
        expected = np.zeros(FEATURE_COUNT, dtype=bool)
        expected[:702] = True
        expected[1628:2438] = True
        expected[3488:4622] = True
        noise = np.where(expected, 0., .4)
        x = np.array([original, original+.2, original+noise, original+.2+noise])
        pv = [{'source_id':'a','augmentation':'original'},
              {'source_id':'b','augmentation':'original'},
              {'source_id':'a','augmentation':'shadow_left'},
              {'source_id':'b','augmentation':'gamma_1.6'}]
        actual, ratio = stable_gradient_mask(x, pv)
        np.testing.assert_array_equal(actual, expected)
        self.assertEqual(int(actual.sum()), 2646)
        self.assertTrue(np.isfinite(ratio).all())

    def test_runtime_parity_and_disabled_feature_invariance_for_all_learners(self):
        rng = np.random.default_rng(84)
        raw = rng.normal(size=(40, FEATURE_COUNT))
        y = (raw[:,0] > 0).astype(int)
        mask = feature_mask('gradients')
        x = raw.copy(); x[:,~mask] = 0.
        mean = x.mean(0); scale = np.maximum(x.std(0), .05)
        for name in ('gradient', 'gradient-randomforest', 'gradient-linear-001'):
            with self.subTest(name=name):
                recipe = dict(RECIPES[name])
                if recipe['trees']:
                    recipe.update(trees=6, depth=3)
                model = estimator_for(recipe, jobs=1)
                model.fit((x-mean)/scale, y)
                kind = 'linear' if recipe['learner'] == 'LogisticRegression' else 'forest'
                payload = export_model(model, kind, mean, scale, {'clear_max':.299999,'blocked_min':.3}, {})
                error, invariant = verify_export(model, payload, raw[:8], mask)
                self.assertLess(error, 1e-8)
                self.assertEqual(invariant, 0)
                bad = copy.deepcopy(payload)
                if kind == 'linear':
                    bad['weights'][1404] = .1
                else:
                    # Replace a genuine root split with a prohibited gray cell.
                    index = next(i for i,v in enumerate(bad['trees'][0]['feature']) if v >= 0)
                    bad['trees'][0]['feature'][index] = 1404
                with self.assertRaisesRegex(RuntimeError, 'disabled feature'):
                    verify_export(model, bad, raw[:8], mask)


if __name__ == '__main__':
    unittest.main()
