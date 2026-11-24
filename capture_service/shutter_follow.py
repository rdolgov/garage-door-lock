"""Follow stationary camera assessments with two locally taught shutter positions."""
import json
import logging
import math
from pathlib import Path
import threading
import time

from detection import MAX_FRAME_AGE
from shutter_test import POSITION_TOLERANCE, SPEED_RPM, STEPS_PER_TURN, ShutterAdapterUnavailable

LOG = logging.getLogger(__name__)
MAX_TRAVEL = STEPS_PER_TURN * 135 // 360
FOLLOW_SPEED_RPM = SPEED_RPM['maximum']
ENDPOINTS = ('block', 'clear')
FOLLOW_INTERVAL = .8
MOVE_TIMEOUT = 10.0
RETRY_DELAY = 2.4  # Normal taught travel takes less than two polls at 45 RPM.
FEEDBACK_MAX_AGE = 3 * FOLLOW_INTERVAL
STARTUP_ADAPTER_GRACE = 15.0


def fresh_frame(detection):
    age = detection.get('frame_age_seconds')
    return type(age) in (int, float) and math.isfinite(age) and 0 <= age <= MAX_FRAME_AGE


def startup_ready(detection):
    motion = detection.get('door_motion') or {}
    score = motion.get('score')
    return (detection.get('operation_mode') == 'detect' and fresh_frame(detection)
            and motion.get('active') is False
            and type(score) in (int, float) and math.isfinite(score))


def shutter_decision(detection):
    """Raise on fresh confirmed Clear, and block uncertain stationary views."""
    motion = detection.get('door_motion') or {}
    if detection.get('operation_mode') != 'detect' or motion.get('active') is True:
        return 'hold'
    if (motion.get('active') is False and not detection.get('error')
            and fresh_frame(detection)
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
        self.arm_session = 0
        self.startup_pending = False
        self.adapter_deadline = None
        self.holding = False
        self.action = None
        self.deadline = None
        self.retry_count = 0
        self.feedback = None
        self.feedback_at = None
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

    @property
    def available(self):
        return self.path is not None and self.detector is not None and self.shutter.configured

    def start(self):
        """Start Follow with saved calibration, deferring all movement until a live assessment."""
        with self.lock:
            if (not self.armed and self.available and self.error is None
                    and set(self.positions) == set(ENDPOINTS)):
                self.startup_pending = True
                self._arm()

    def _arm(self):
        self.armed = True
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, name='shutter-follow', daemon=True)
            self.thread.start()

    def read(self):
        detection = self.detector.status() if self.detector is not None else {}
        decision = shutter_decision(detection)
        with self.lock:
            feedback = (self.feedback if self.feedback_at is not None
                        and time.monotonic() - self.feedback_at <= FEEDBACK_MAX_AGE else None)
            if self.error:
                alignment = 'fault'
            elif not self.armed:
                alignment = 'preview'
            elif self.startup_pending:
                alignment = 'starting'
                decision = 'hold'
            elif decision == 'hold':
                alignment = 'hold'
            elif feedback is None or self.action != decision:
                alignment = 'pending'
            elif feedback['moving']:
                alignment = 'moving'
            elif self.deadline is None and abs(feedback['position'] - self.positions[decision]) <= POSITION_TOLERANCE:
                alignment = 'aligned'
            else:
                alignment = 'pending'
            return {'available': self.available,
                    'armed': self.armed, 'positions': dict(self.positions),
                    'decision': decision, 'detection': detection.get('state'), 'alignment': alignment,
                    'encoder_position': feedback['position'] if feedback else None,
                    'encoder_moving': feedback['moving'] if feedback else None, 'retry_count': self.retry_count,
                    'speed_rpm': FOLLOW_SPEED_RPM,
                    'action': self.action, 'error': self.error}

    def disarm(self):
        self.armed = False
        self.arm_session += 1
        self.startup_pending = False
        self.adapter_deadline = None
        self.holding = False
        self.action = self.deadline = None
        self.feedback = self.feedback_at = None
        self.retry_count = 0

    def manual(self, payload):
        if payload == {'action': 'read'}:
            return self.shutter.command(payload)
        with self.lock:
            self.disarm()
            return self.shutter.command(payload)

    def configure(self, payload):
        if not self.available:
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
                    self._arm()
                elif not payload['armed']:
                    self.disarm()
            else:
                raise ValueError('Invalid detection-following shutter command.')
            self.error = None
        return self.read()

    def observe_once(self, detection, arm_session=None):
        decision = shutter_decision(detection)
        with self.lock:
            if not self.armed or (arm_session is not None and arm_session != self.arm_session):
                return
            if self.startup_pending and not startup_ready(detection):
                return
            if decision == 'hold':
                self.holding = True
                return
            resuming = self.holding
            self.holding = False
            try:
                feedback = self.shutter.follow_position(self.positions)
            except ShutterAdapterUnavailable:
                if not self.startup_pending:
                    raise
                now = time.monotonic()
                if self.adapter_deadline is None:
                    self.adapter_deadline = now + STARTUP_ADAPTER_GRACE
                if now >= self.adapter_deadline:
                    raise
                return
            self.startup_pending = False
            self.adapter_deadline = None
            now = time.monotonic()
            previous, previous_at = self.feedback, self.feedback_at
            self.feedback, self.feedback_at = feedback, now
            target = self.positions[decision]
            # The old command may still take effect after this encoder sample.
            # When reversing an in-flight move, replace the servo's goal even
            # if its shaft happens to be at the newly requested endpoint.
            reversing = self.deadline is not None and self.action != decision
            if (not reversing and abs(feedback['position'] - target) <= POSITION_TOLERANCE
                    and not feedback['moving']):
                self.action, self.deadline = decision, None
                self.retry_count = 0
                return
            if self.action == decision and self.deadline is not None:
                if now >= self.deadline:
                    # During travel/collection we cannot observe arrival or
                    # correct drift. The driver's idle timer may already have
                    # released torque. Allow one fresh move in that case;
                    # an energized stall retains its original fault deadline.
                    if resuming and not self.retry_count and feedback['torque'] == 0 and not feedback['moving']:
                        self.retry_count = 1
                        LOG.warning('Resuming shutter %s at encoder %d after torque released during hold',
                                    decision, feedback['position'])
                        self.shutter.follow_position(self.positions, target=target, speed_rpm=FOLLOW_SPEED_RPM)
                        self.deadline = now + MOVE_TIMEOUT
                        return
                    message = (f'Shutter did not settle at {decision} ({target} steps) in {MOVE_TIMEOUT:g}s. '
                               f'Encoder: {feedback["position"]}, moving: {feedback["moving"]}, '
                               f'retries: {self.retry_count}. Check the flag and linkage.')
                    try:
                        self.shutter.command({'action': 'stop'})
                    except (OSError, RuntimeError) as exc:
                        raise RuntimeError(message + ' Torque release was unconfirmed.') from exc
                    raise RuntimeError(message)
                # One corrective command may recover a missed move. Require
                # two recent, stationary readings at the same misplaced angle.
                # The original deadline still bounds torque if the flag is jammed.
                elapsed = now - (self.deadline - MOVE_TIMEOUT)
                if (not self.retry_count and RETRY_DELAY <= elapsed <= MOVE_TIMEOUT - RETRY_DELAY
                        and not feedback['moving'] and previous is not None and not previous['moving']
                        and now - previous_at <= FEEDBACK_MAX_AGE
                        and abs(feedback['position'] - previous['position']) <= 2):
                    self.retry_count = 1
                    LOG.warning('Reissuing shutter %s target %d, stationary encoder %d after %.1fs',
                                decision, target, feedback['position'], elapsed)
                    self.shutter.follow_position(self.positions, target=target, speed_rpm=FOLLOW_SPEED_RPM)
                return
            self.shutter.follow_position(self.positions, target=target, speed_rpm=FOLLOW_SPEED_RPM)
            self.action, self.deadline, self.retry_count = decision, now + MOVE_TIMEOUT, 0

    def run(self):
        while not self.stop.wait(FOLLOW_INTERVAL):
            with self.lock:
                session = self.arm_session if self.armed else None
            if session is not None:
                try:
                    self.observe_once(self.detector.status(), session)
                except Exception as exc:
                    with self.lock:
                        if self.armed and self.arm_session == session:
                            LOG.exception('Detection-following shutter stopped')
                            self.disarm()
                            self.error = str(exc)

    def close(self):
        with self.lock:
            self.disarm()
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=2)
