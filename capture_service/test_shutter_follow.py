import unittest
from unittest.mock import Mock

from detection import MAX_FRAME_AGE
from shutter_follow import FOLLOW_SPEED_RPM, ShutterFollow, shutter_decision


CLEAR = {
    'operation_mode': 'detect', 'state': 'open_clear', 'can_close': True,
    'view_match': True, 'door_motion': {'active': False},
    'frame_age_seconds': 1.0, 'error': None,
}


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


if __name__ == '__main__':
    unittest.main()
