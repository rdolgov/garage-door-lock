from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, Mock, patch

from detection import MAX_FRAME_AGE
from shutter_follow import FOLLOW_SPEED_RPM, STARTUP_ADAPTER_GRACE, ShutterFollow, shutter_decision
from shutter_test import ShutterAdapterUnavailable, ShutterTest


CLEAR = {
    'operation_mode': 'detect', 'state': 'open_clear', 'can_close': True,
    'view_match': True, 'door_motion': {'active': False},
    'frame_age_seconds': 1.0, 'error': None,
}
STATIONARY = CLEAR | {'door_motion': {'active': False, 'score': .03}}


class ShutterFollowPolicyTests(unittest.TestCase):
    def test_only_fresh_stationary_confirmed_clear_raises(self):
        self.assertEqual(shutter_decision(CLEAR), 'clear')
        self.assertEqual(shutter_decision(CLEAR | {'frame_age_seconds': MAX_FRAME_AGE}), 'clear')
        for change in ({'state': 'closed'}, {'state': 'open_blocked'}, {'state': 'unknown'},
                       {'view_match': False}, {'can_close': None}, {'door_motion': None},
                       {'frame_age_seconds': MAX_FRAME_AGE + .1}, {'frame_age_seconds': None},
                       {'frame_age_seconds': float('nan')}, {'frame_age_seconds': True},
                       {'error': 'Waiting for a fresh camera frame.'}):
            with self.subTest(change=change):
                self.assertEqual(shutter_decision(CLEAR | change), 'block')

    def test_travel_holds_then_stationary_unknown_commands_block(self):
        servo = Mock()
        servo.follow_position.return_value = {'position': 2046, 'moving': False}
        follow = ShutterFollow(servo, detector=None, data_dir=None)
        follow.positions = {'block': 1044, 'clear': 2046}
        follow.armed = True
        unknown = CLEAR | {'state': 'unknown', 'can_close': None}

        follow.observe_once(unknown | {'door_motion': {'active': True}})
        follow.observe_once(unknown | {'operation_mode': 'collect'})
        servo.follow_position.assert_not_called()

        follow.observe_once(unknown)
        servo.follow_position.assert_called_with(follow.positions, target=1044, speed_rpm=FOLLOW_SPEED_RPM)
        self.assertEqual(follow.action, 'block')
        servo.follow_position.reset_mock()
        follow.observe_once(unknown)
        servo.follow_position.assert_called_once_with(follow.positions)

        servo.follow_position.return_value = {'position': 1044, 'moving': False}
        follow.observe_once(CLEAR)
        servo.follow_position.assert_called_with(follow.positions, target=2046, speed_rpm=FOLLOW_SPEED_RPM)


class ShutterFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.servo = Mock()
        self.detector = Mock()
        self.detector.status.return_value = CLEAR
        self.follow = ShutterFollow(self.servo, self.detector, data_dir=None)
        self.follow.positions = {'block': 1044, 'clear': 2046}
        self.follow.armed = True
        self.clock = self.enterContext(patch('shutter_follow.time.monotonic'))

    def sample(self, when, position, moving=False, state=CLEAR, torque=1):
        self.clock.return_value = when
        self.servo.follow_position.return_value = {'position': position, 'moving': moving, 'torque': torque}
        self.follow.observe_once(state)

    def goals(self):
        return [call.kwargs['target'] for call in self.servo.follow_position.call_args_list if 'target' in call.kwargs]

    def test_missed_command_recovers_with_one_correction_and_verifies_endpoint(self):
        self.sample(0, 1044)
        self.assertEqual(self.follow.read()['alignment'], 'pending')
        self.sample(1.6, 1044)
        self.sample(2.5, 1045)
        self.assertEqual(self.follow.read()['retry_count'], 1)
        self.sample(3.3, 1750, moving=True)
        self.assertEqual(self.follow.read()['alignment'], 'moving')
        self.sample(4.1, 2044)
        self.assertEqual(self.follow.read()['alignment'], 'aligned')
        self.assertEqual(self.follow.read()['encoder_position'], 2044)
        self.assertEqual(self.goals(), [2046, 2046])
        self.clock.return_value = 8
        self.assertEqual(self.follow.read()['alignment'], 'pending')
        self.assertIsNone(self.follow.read()['encoder_position'])

    def test_stationary_jam_stops_torque_on_original_deadline(self):
        self.sample(0, 1044)
        for when in (1, 2.5, 4, 6, 8, 9):
            self.sample(when, 1045)
        with self.assertRaisesRegex(RuntimeError, 'clear .*Encoder: 1045.*retries: 1'):
            self.sample(10, 1045)
        self.assertEqual(self.goals(), [2046, 2046])
        self.servo.command.assert_called_once_with({'action': 'stop'})

    def test_no_corrective_move_during_travel_or_on_moving_or_stale_feedback(self):
        self.sample(0, 1044)
        self.sample(1, 1044)
        self.sample(3, 1044, state=CLEAR | {'door_motion': {'active': True}})
        self.sample(5, 1044)
        self.sample(6, 1055, moving=True)
        self.sample(7, 1150)
        self.assertEqual(self.goals(), [2046])

    def test_reversal_replaces_outstanding_goal_even_when_at_requested_endpoint(self):
        self.sample(0, 1044)
        blocked = CLEAR | {'state': 'open_blocked', 'can_close': False}
        self.sample(.8, 1044, state=blocked)
        self.detector.status.return_value = blocked
        self.assertEqual(self.follow.read()['alignment'], 'pending')
        self.sample(1.6, 1044, state=blocked)
        self.assertEqual(self.follow.read()['alignment'], 'aligned')
        self.assertEqual(self.goals(), [2046, 1044])
        self.detector.status.return_value = CLEAR
        self.assertEqual(self.follow.read()['alignment'], 'pending')

    def test_resumption_after_idle_torque_release_gets_one_fresh_attempt(self):
        travel = CLEAR | {'door_motion': {'active': True}}
        self.sample(0, 1044)
        self.sample(1, 1044, state=travel)
        self.sample(40, 1044, torque=0)
        self.assertEqual(self.goals(), [2046, 2046])
        self.sample(41, 1044, state=travel)
        with self.assertRaisesRegex(RuntimeError, 'retries: 1'):
            self.sample(80, 1044, torque=0)
        self.assertEqual(self.goals(), [2046, 2046])

    def test_hold_does_not_extend_energized_stall(self):
        self.sample(0, 1044)
        self.sample(1, 1044, state=CLEAR | {'operation_mode': 'collect'})
        with self.assertRaisesRegex(RuntimeError, 'retries: 0'):
            self.sample(12, 1044, torque=1)
        self.assertEqual(self.goals(), [2046])
        self.servo.command.assert_called_once_with({'action': 'stop'})

    def test_old_arm_session_cannot_move_or_latch_a_fault_after_rearming(self):
        def replace_session():
            self.follow.disarm()
            self.follow.armed = True
            raise RuntimeError('Old detector status failed.')

        old_session = self.follow.arm_session
        self.detector.status.side_effect = replace_session
        self.follow.stop.wait = Mock(side_effect=[False, True])
        self.follow.run()
        self.assertTrue(self.follow.armed)
        self.assertIsNone(self.follow.error)
        self.follow.observe_once(CLEAR, old_session)
        self.servo.follow_position.assert_not_called()

    def test_driver_writes_explicit_goal_at_current_encoder_position(self):
        driver = ShutterTest()
        driver.connect = MagicMock()
        driver.dial = Mock(return_value={'position': 1044, 'moving': False, 'minimum': 0, 'maximum': 4095,
                                         'multi_turn': False, 'release_error': None})
        driver.move = Mock()
        driver.follow_position(self.follow.positions, target=1044, speed_rpm=FOLLOW_SPEED_RPM)
        self.assertEqual(driver.move.call_count, 1)
        self.assertEqual(driver.move.call_args.args[1:], (1044, driver.dial.return_value, FOLLOW_SPEED_RPM))


class ShutterStartupTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.path = Path(self.directory)/'shutter-endpoints.json'
        self.path.write_text('{"block": 1044, "clear": 2046}', encoding='utf-8')
        self.servo = Mock(configured=True)
        self.servo.follow_position.return_value = {'position': 1044, 'moving': False, 'torque': 0}
        self.detector = Mock()
        self.detector.status.return_value = {}
        self.thread = self.enterContext(patch('shutter_follow.threading.Thread'))
        self.follow = ShutterFollow(self.servo, self.detector, self.directory)

    def test_restart_reuses_calibration_and_waits_for_genuine_stationary_view(self):
        self.follow.start()
        self.thread.return_value.start.assert_called_once()
        self.assertTrue(self.follow.read()['armed'])
        self.assertEqual(self.follow.read()['alignment'], 'starting')
        for state in ({}, CLEAR, STATIONARY | {'operation_mode': 'collect'},
                      STATIONARY | {'frame_age_seconds': MAX_FRAME_AGE + .1},
                      STATIONARY | {'door_motion': {'active': True, 'score': .2}}):
            self.follow.observe_once(state)
        self.servo.follow_position.assert_not_called()

        self.detector.status.return_value = STATIONARY
        self.follow.observe_once(STATIONARY)
        self.servo.follow_position.assert_called_with(self.follow.positions, target=2046, speed_rpm=FOLLOW_SPEED_RPM)
        self.servo.follow_position.return_value = {'position': 2046, 'moving': False, 'torque': 1}
        self.follow.observe_once(STATIONARY)
        self.assertEqual(self.follow.read()['alignment'], 'aligned')

        self.follow.configure({'armed': False})
        self.assertEqual(self.follow.read()['alignment'], 'preview')
        self.servo.reset_mock()
        self.follow.observe_once(STATIONARY)
        self.servo.follow_position.assert_not_called()
        restarted = ShutterFollow(self.servo, self.detector, self.directory)
        restarted.start()
        self.assertTrue(restarted.read()['armed'])
        self.assertEqual(restarted.read()['alignment'], 'starting')

    def test_boot_stationary_blocked_closed_and_unknown_lower_the_shutter(self):
        self.servo.follow_position.return_value = {'position': 2046, 'moving': False, 'torque': 0}
        for state in ('open_blocked', 'closed', 'unknown'):
            with self.subTest(state=state):
                follow = ShutterFollow(self.servo, self.detector, self.directory)
                follow.start()
                follow.observe_once(STATIONARY | {'state': state, 'can_close': None})
                self.servo.follow_position.assert_called_with(follow.positions, target=1044, speed_rpm=FOLLOW_SPEED_RPM)
                self.servo.reset_mock()

    def test_incomplete_or_invalid_calibration_still_requires_setup(self):
        for endpoints in ('{"block": 1044}', '{"block": 1044, "clear": 1046}'):
            with self.subTest(endpoints=endpoints), patch('shutter_follow.LOG'):
                self.path.write_text(endpoints, encoding='utf-8')
                follow = ShutterFollow(self.servo, self.detector, self.directory)
                follow.start()
                self.assertFalse(follow.read()['armed'])
        self.thread.assert_not_called()
        self.servo.follow_position.assert_not_called()

    def test_boot_adapter_can_arrive_late_but_expired_retry_disarms(self):
        self.follow.start()
        self.servo.follow_position.side_effect = ShutterAdapterUnavailable('Configured USB adapter unavailable.')
        self.detector.status.return_value = STATIONARY
        with patch('shutter_follow.time.monotonic', return_value=10) as clock:
            self.follow.observe_once(STATIONARY)
            self.assertEqual(self.follow.read()['alignment'], 'starting')
            clock.return_value = 11
            self.servo.follow_position.side_effect = None
            self.follow.observe_once(STATIONARY)
            self.assertEqual(self.follow.read()['alignment'], 'pending')

            follow = ShutterFollow(self.servo, self.detector, self.directory)
            follow.start()
            self.servo.follow_position.side_effect = ShutterAdapterUnavailable('Configured USB adapter unavailable.')
            follow.observe_once(STATIONARY)
            clock.return_value = 11 + STARTUP_ADAPTER_GRACE
            follow.stop.wait = Mock(side_effect=[False, True])
            with patch('shutter_follow.LOG'):
                follow.run()
            self.assertFalse(follow.read()['armed'])
            self.assertEqual(follow.read()['alignment'], 'fault')


if __name__ == '__main__':
    unittest.main()
