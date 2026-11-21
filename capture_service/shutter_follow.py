"""Follow stationary camera assessments with two locally taught shutter positions."""
import json
import logging
import math
from pathlib import Path
import threading
import time

from detection import MAX_FRAME_AGE
from shutter_test import POSITION_TOLERANCE, SPEED_RPM, STEPS_PER_TURN

LOG = logging.getLogger(__name__)
MAX_TRAVEL = STEPS_PER_TURN * 135 // 360
FOLLOW_SPEED_RPM = SPEED_RPM['maximum']
ENDPOINTS = ('block', 'clear')


def shutter_decision(detection):
    """Raise on fresh confirmed Clear, and block uncertain stationary views."""
    age = detection.get('frame_age_seconds')
    motion = detection.get('door_motion') or {}
    if detection.get('operation_mode') != 'detect' or motion.get('active') is True:
        return 'hold'
    if (motion.get('active') is False and not detection.get('error')
            and type(age) in (int, float) and math.isfinite(age) and 0 <= age <= MAX_FRAME_AGE
            and detection.get('state') == 'open_clear'
            and detection.get('can_close') is True and detection.get('view_match') is True):
        return 'clear'
    return 'block'


def validate_endpoints(positions):
    if (not isinstance(positions, dict) or set(positions) - set(ENDPOINTS)
            or any(type(value) is not int or not 0 <= value < STEPS_PER_TURN for value in positions.values())):
        raise ValueError('Invalid saved shutter positions.')
    if len(positions) == 2:
        travel = abs(positions['block'] - positions['clear'])
        if not 2 * POSITION_TOLERANCE < travel <= MAX_TRAVEL:
            raise ValueError('Choose two distinct positions within the shutter’s 135° travel in one encoder turn.')


class ShutterFollow:
    def __init__(self, shutter, detector, data_dir):
        self.shutter = shutter
        self.detector = detector
        self.path = Path(data_dir) / 'shutter-endpoints.json' if data_dir else None
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None
        self.armed = False
        self.action = None
        self.deadline = None
        self.error = None
        self.positions = {}
        if self.path is not None:
            try:
                positions = json.loads(self.path.read_text(encoding='utf-8'))
                validate_endpoints(positions)
                self.positions = positions
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                LOG.exception('Invalid shutter endpoint file')
                self.error = 'Saved shutter positions could not be loaded.'

    def read(self):
        detection = self.detector.status() if self.detector is not None else {}
        with self.lock:
            return {'available': self.path is not None and self.detector is not None and self.shutter.configured,
                    'armed': self.armed, 'positions': dict(self.positions),
                    'decision': shutter_decision(detection), 'detection': detection.get('state'),
                    'speed_rpm': FOLLOW_SPEED_RPM,
                    'action': self.action, 'error': self.error}

    def disarm(self):
        self.armed = False
        self.action = self.deadline = None

    def manual(self, payload):
        if payload == {'action': 'read'}:
            return self.shutter.command(payload)
        with self.lock:
            self.disarm()
            return self.shutter.command(payload)

    def configure(self, payload):
        if self.path is None or self.detector is None or not self.shutter.configured:
            raise RuntimeError('Detection-following shutter is unavailable.')
        with self.lock:
            if payload in ({'save': 'block'}, {'save': 'clear'}):
                self.disarm()
                feedback = self.shutter.command({'action': 'read'})
                if feedback['moving'] or feedback['multi_turn']:
                    raise RuntimeError('Wait for the servo to stop in single-turn mode before saving.')
                positions = {**self.positions, payload['save']: feedback['position']}
                validate_endpoints(positions)
                tmp = self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps(positions) + '\n', encoding='utf-8')
                tmp.replace(self.path)
                self.positions = positions
            elif set(payload) == {'armed'} and type(payload['armed']) is bool:
                if payload['armed'] and not self.armed:
                    if set(self.positions) != set(ENDPOINTS):
                        raise RuntimeError('Save the blocked and clear positions first.')
                    # Only read the servo when enabling. The worker uses the
                    # next live camera assessment before it can request a move.
                    self.shutter.follow_position(self.positions)
                    self.armed = True
                    if self.thread is None:
                        self.thread = threading.Thread(target=self.run, name='shutter-follow', daemon=True)
                        self.thread.start()
                elif not payload['armed']:
                    self.disarm()
            else:
                raise ValueError('Invalid detection-following shutter command.')
            self.error = None
        return self.read()

    def observe_once(self, detection):
        decision = shutter_decision(detection)
        with self.lock:
            if not self.armed or decision == 'hold':
                return
            feedback = self.shutter.follow_position(self.positions)
            target = self.positions[decision]
            if abs(feedback['position'] - target) <= POSITION_TOLERANCE and not feedback['moving']:
                self.action, self.deadline = decision, None
                return
            now = time.monotonic()
            if self.action == decision and self.deadline is not None:
                if now >= self.deadline:
                    raise RuntimeError('Shutter did not reach its taught position. Check the flag and linkage.')
                return
            self.shutter.follow_position(self.positions, target=target, speed_rpm=FOLLOW_SPEED_RPM)
            self.action, self.deadline = decision, now + 10

    def run(self):
        while not self.stop.wait(.8):
            with self.lock:
                armed = self.armed
            if armed:
                try:
                    self.observe_once(self.detector.status())
                except Exception as exc:
                    LOG.exception('Detection-following shutter stopped')
                    with self.lock:
                        if self.armed:
                            self.disarm()
                            self.error = str(exc)

    def close(self):
        with self.lock:
            self.disarm()
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=2)
