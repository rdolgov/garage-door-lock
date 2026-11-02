"""Checks for evaluation truth and gate accounting, without fitting a model."""
import copy
import unittest

from ops.audit_reviewed_models import current_expected, grouped_evaluations, hard_gates, summary


def case(expected, state, *, reviewed_by='assistant', event_id='recorded', door=None, calls=0):
    return {'expected': expected, 'state': state, 'reviewed_by': reviewed_by,
            'event_id': event_id, 'door_label': door or ('open' if expected.startswith('open_') else expected),
            'source_kind': 'current_reviewed_recorded', 'clearance_call_count': calls,
            'raw_prediction': {'door_state': door or ('open' if expected.startswith('open_') else expected)}}


class AuditReviewedModelsTests(unittest.TestCase):
    def test_current_ui_labels_override_historical_imported_seed(self):
        row = {'door_state': 'open', 'clearance': 'blocked',
               'imported_label': {'door_state': 'open', 'clearance': 'clear'},
               'expected_state': 'open_clear'}
        self.assertEqual(current_expected(row), 'open_blocked')
        row.update(door_state='closed', clearance='not_applicable')
        self.assertEqual(current_expected(row), 'closed')
        row['clearance'] = 'clear'
        with self.assertRaises(ValueError):
            current_expected(row)

    def test_false_clear_and_silent_false_closed_are_counted_separately(self):
        rows = [case('open_blocked', 'open_clear'), case('open_blocked', 'closed'),
                case('open_blocked', 'unknown'), case('open_blocked', 'open_blocked'),
                case('open_clear', 'open_blocked'), case('unknown', 'open_clear')]
        result = summary(rows)
        self.assertEqual(result['false_clear'], 1)
        self.assertEqual(result['blocked_false_closed_silent'], 1)
        self.assertEqual(result['blocked_unconfirmed_silent'], 1)
        self.assertEqual(result['blocked_warned'], 1)
        self.assertEqual(result['clear_false_warning'], 1)
        self.assertEqual(result['unknown_transition_false_clear'], 1)

    def test_always_blocking_cannot_pass_non_degenerate_clear_gate(self):
        rows = [case('open_blocked', 'open_blocked', reviewed_by='user') for _ in range(35)]
        rows += [case('open_clear', 'open_blocked', reviewed_by='user') for _ in range(9)]
        rows += [case('closed', 'closed', event_id='closed-dusk-test') for _ in range(4)]
        rows += [case('unknown', 'unknown') for _ in range(35)]
        gates = hard_gates(grouped_evaluations(rows))
        self.assertTrue(gates['human35_zero_false_clear'])
        self.assertFalse(gates['human_clear_not_degenerate'])

    def test_clearance_call_gate_catches_invocation_after_closed_head(self):
        rows = [case('closed', 'closed', calls=4)]
        result = summary(rows)
        self.assertEqual(result['clearance_calls_on_closed_or_unknown_head'], 4)
        self.assertEqual(result['clearance_evaluated_on_expected_closed'], 1)
        clean = copy.deepcopy(rows)
        clean[0]['clearance_call_count'] = 0
        self.assertEqual(summary(clean)['clearance_calls_on_closed_or_unknown_head'], 0)


if __name__ == '__main__':
    unittest.main()
