"""Manual ST3215 test over the Pi's configured USB serial adapter."""
import logging
import os
import struct
import threading

STEPS_PER_TURN = 4096
TURN_LIMIT = 7 * STEPS_PER_TURN
LEGACY_SPEED = 250
SPEED_RPM = {'minimum': 1, 'maximum': 45, 'default': 15}
RELEASE_AFTER = 25
POSITION_TOLERANCE = 18  # Approximately 1.6 degrees.
LOG = logging.getLogger(__name__)


class ShutterAdapterUnavailable(RuntimeError):
    """The configured USB serial device could not be opened."""


class ServoBus:
    def __init__(self, port, servo_id=1):
        self.port = port
        self.servo_id = servo_id

    def exchange(self, instruction, args, expected):
        data = bytes((self.servo_id, len(args) + 2, instruction)) + args
        self.port.reset_input_buffer()
        self.port.write(b'\xff\xff' + data + bytes((~sum(data) & 255,)))
        header = self.port.read(4)
        if header != bytes((255, 255, self.servo_id, expected + 2)):
            raise RuntimeError('No valid reply from servo ID 1. Check adapter power, jumper B and the bus cable.')
        reply = self.port.read(expected + 2)
        if len(reply) != expected + 2 or (sum(header[2:]) + sum(reply)) & 255 != 255:
            raise RuntimeError('Servo reply was incomplete or failed its checksum.')
        if reply[0]:
            raise RuntimeError(f'Servo reported fault 0x{reply[0]:02x}.')
        return reply[1:-1]

    def read(self, address, length):
        return self.exchange(2, bytes((address, length)), length)

    def write(self, address, data):
        self.exchange(3, bytes((address,)) + data, 0)

    def feedback(self):
        mode = self.read(33, 1)[0]
        torque = self.read(40, 1)[0]
        data = self.read(56, 11)
        raw = int.from_bytes(data[:2], 'little')
        position = raw if raw < 32768 else -(raw & 32767)
        return {'position': position, 'degrees': round(position * 360 / STEPS_PER_TURN, 2),
                'voltage': data[6] / 10, 'temperature': data[7], 'fault': data[9],
                'moving': bool(data[10]), 'mode': mode, 'torque': torque}


class ShutterTest:
    def __init__(self):
        self.device = os.environ.get('GARAGE_SHUTTER_PORT')
        self.lock = threading.Lock()
        self.timer = None
        self.torque_limit = None
        self.release_error = None
        self.single_turn_limits = None

    @property
    def configured(self):
        return bool(self.device)

    def connect(self):
        try:
            import serial
            return serial.Serial(self.device, 1000000, timeout=.14, write_timeout=.14, exclusive=True)
        except ImportError as exc:
            raise RuntimeError('Cannot open the configured servo adapter. Check the USB connection and service access.') from exc
        except OSError as exc:
            raise ShutterAdapterUnavailable(
                'Cannot open the configured servo adapter. Check the USB connection and service access.') from exc

    def release(self, bus):
        bus.write(40, b'\0')
        if self.torque_limit is not None:
            bus.write(48, self.torque_limit)
        self.torque_limit = None
        self.release_error = None
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    def release_after_idle(self):
        with self.lock:
            if self.timer is not threading.current_thread():
                return
            try:
                with self.connect() as port:
                    self.release(ServoBus(port))
            except (OSError, RuntimeError):
                self.release_error = 'Torque release was unconfirmed. Switch off servo power before handling it.'

    def close(self):
        with self.lock:
            if self.timer is None and self.single_turn_limits is None:
                return
            try:
                with self.connect() as port:
                    bus = ServoBus(port)
                    self.release(bus)
                    if self.single_turn_limits is not None:
                        limits = struct.unpack('<HH', bus.read(9, 4))
                        self.change_range(bus, limits, False, bus.feedback())
            except (OSError, RuntimeError):
                LOG.exception('Could not reset the shutter servo during shutdown')

    def move(self, bus, target, feedback, speed_rpm, *, bench=False):
        # Give the servo its speed and torque-limited target before enabling torque.
        if self.release_error:
            raise RuntimeError(self.release_error)
        if self.torque_limit is None:
            self.torque_limit = bus.read(48, 2)
        saved_torque_limit = int.from_bytes(self.torque_limit, 'little')
        torque_limit = saved_torque_limit if bench and speed_rpm is not None else min(saved_torque_limit, 220)
        speed = LEGACY_SPEED if speed_rpm is None else round(speed_rpm * STEPS_PER_TURN / 60)
        # The ST3215 uses increments of 100 encoder steps/s² for acceleration.
        # Ramp up in about 0.35 s at high speeds so short moves can gain speed.
        acceleration = 5 if speed_rpm is None else max(5, (speed + 34) // 35)
        duration = abs(target - feedback['position']) / speed + speed / (100 * acceleration)
        release_after = RELEASE_AFTER + duration
        timer = threading.Timer(release_after, self.release_after_idle)
        timer.daemon = True
        if self.timer is not None:
            self.timer.cancel()
        self.timer = timer
        timer.start()
        try:
            encoded = abs(target) | (0x8000 if target < 0 else 0)
            bus.write(41, struct.pack('<BHHHH', acceleration, encoded, 0, speed, torque_limit))
            if feedback['torque'] != 1:
                bus.write(40, b'\x01')
        except (OSError, RuntimeError) as exc:
            try:
                self.release(bus)
            except (OSError, RuntimeError):
                self.release_error = 'Torque release was unconfirmed. Switch off servo power before handling it.'
            raise RuntimeError(self.release_error or 'Move was interrupted. Check the current angle before retrying.') from exc
        return release_after

    def change_range(self, bus, limits, multi_turn, feedback):
        """Use volatile angle-limit registers while keeping position mode."""
        if multi_turn == (limits == (0, 0)):
            return limits
        if feedback['moving'] or feedback['torque']:
            self.release(bus)
            if bus.feedback()['moving']:
                raise RuntimeError('Wait for the shaft to stop, then try again.')
        # With the EEPROM lock enabled, Feetech documents these writes as
        # volatile. Never unlock the EEPROM to change the travel limits.
        if bus.read(55, 1) != b'\x01':
            raise RuntimeError('Servo settings are unlocked. Power-cycle the servo before changing the dial range.')
        if multi_turn:
            self.single_turn_limits = limits
        new_limits = (0, 0) if multi_turn else self.single_turn_limits or (0, STEPS_PER_TURN - 1)
        try:
            bus.write(9, struct.pack('<HH', *new_limits))
            if bus.read(9, 4) != struct.pack('<HH', *new_limits):
                raise RuntimeError('The servo did not accept the new limits.')
        except (OSError, RuntimeError):
            bus.write(9, struct.pack('<HH', *limits))
            raise
        if not multi_turn:
            self.single_turn_limits = None
        return new_limits

    def command(self, payload):
        if not self.configured:
            raise RuntimeError('Shutter test is unavailable on this Pi.')
        action = payload.get('action')
        target = payload.get('position')
        speed_rpm = payload.get('speed_rpm')
        multi_turn = payload.get('multi_turn')
        fields = set(payload)
        valid_speed = ('speed_rpm' not in fields or
                       (type(speed_rpm) is int and SPEED_RPM['minimum'] <= speed_rpm <= SPEED_RPM['maximum']))
        valid = (payload in ({'action': 'read'}, {'action': 'stop'}) or
                 (action == 'move' and fields in ({'action', 'position'}, {'action', 'position', 'speed_rpm'})
                  and type(target) is int and valid_speed) or
                 (action == 'range' and fields == {'action', 'multi_turn'} and type(multi_turn) is bool))
        if not valid:
            raise ValueError('Invalid shutter test command.')
        try:
            with self.lock, self.connect() as port:
                return self.dial(ServoBus(port), target, speed_rpm=speed_rpm,
                                 multi_turn=multi_turn, stop=action == 'stop')
        except OSError as exc:
            raise RuntimeError('The USB connection dropped. Check the servo before retrying.') from exc

    def dial(self, bus, target=None, *, speed_rpm=None, multi_turn=None, stop=False):
        if stop:
            self.release(bus)
        feedback = bus.feedback()
        limits = struct.unpack('<HH', bus.read(9, 4))
        if feedback['mode'] != 0 or feedback['fault'] or not (
                limits == (0, 0) or 0 <= limits[0] < limits[1] < STEPS_PER_TURN):
            raise RuntimeError('Check the servo’s position mode, encoder limits and fault status.')
        if multi_turn is not None:
            limits = self.change_range(bus, limits, multi_turn, feedback)
            feedback = bus.feedback()
        is_multi_turn = limits == (0, 0)
        minimum, maximum = (-TURN_LIMIT, TURN_LIMIT) if is_multi_turn else limits
        release_after = None
        if target is not None:
            if not minimum <= target <= maximum:
                raise ValueError('Position is outside the servo’s configured range.')
            if target != feedback['position'] or feedback['moving']:
                release_after = self.move(bus, target, feedback, speed_rpm, bench=is_multi_turn)
        return {**feedback, 'minimum': minimum, 'maximum': maximum,
                'multi_turn': is_multi_turn, 'release_error': self.release_error,
                'release_after_seconds': release_after}

    def follow_position(self, positions, *, target=None, speed_rpm=None):
        """Read or move strictly within the two taught physical endpoints."""
        low, high = sorted(positions.values())
        if target is not None and target not in positions.values():
            raise ValueError('Automatic shutter targets must be taught endpoints.')
        try:
            with self.lock, self.connect() as port:
                bus = ServoBus(port)
                feedback = self.dial(bus)
                if (feedback['multi_turn'] or feedback['release_error']
                        or not feedback['minimum'] <= low < high <= feedback['maximum']
                        or not low - POSITION_TOLERANCE <= feedback['position'] <= high + POSITION_TOLERANCE):
                    raise RuntimeError('The servo is outside its taught arc or single-turn configuration.')
                # A requested endpoint replaces the servo's prior goal, even
                # when the encoder is momentarily at the new goal in transit.
                if target is not None:
                    self.move(bus, target, feedback, speed_rpm)
                return feedback
        except OSError as exc:
            raise RuntimeError('The shutter USB connection dropped.') from exc
