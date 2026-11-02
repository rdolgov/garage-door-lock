"""Local ALSA chime and fixed English status speech. Import/status stay silent."""
from array import array
from datetime import datetime, timezone
from io import BytesIO
import math
import shutil
import subprocess
import sys
import threading
import time
import wave

SPOKEN_MESSAGES = frozenset({
    'Image collection started.', 'Image collection stopped.',
    'Image collection is paused.', 'Motion detected. Recording images.',
    'Ready to start collection.', 'Image collection resumed.',
    'Motion stopped. Waiting for motion.', 'Camera ready.',
    'Camera disconnected.', 'Image collection paused. Storage is full.',
    'Image collection paused. Disk space is low.',
    'Image collection paused. Check the dashboard.',
})
DETECTION_PLAYBACK_TIMEOUT = 10.0
DETECTION_MESSAGES = {
    'closed': 'Door closed.',
    'open_blocked': 'Door open and blocked.',
    'open_clear': 'Door open and clear.',
    'unknown': 'Door status unknown. Do not close the door.',
}


def prepare_speech_wav(data):
    """Bound and normalize local TTS PCM; prime the Bluetooth speaker first."""
    if len(data) > 2_000_000:
        raise RuntimeError('Speech output is too large.')
    with wave.open(BytesIO(data), 'rb') as stream:
        rate, channels = stream.getframerate(), stream.getnchannels()
        if stream.getsampwidth() != 2 or channels not in (1, 2) or not 8000 <= rate <= 48000:
            raise RuntimeError('Unsupported speech audio format.')
        # espeak's stdout WAV uses a streaming frame count; bound actual bytes.
        raw = stream.readframes(rate*10+1)
        if not raw or len(raw) > rate*10*channels*2 or len(raw) % (channels*2):
            raise RuntimeError('Invalid speech audio length.')
    voice = array('h', raw)
    if sys.byteorder != 'little':
        voice.byteswap()
    peak = max(abs(value) for value in voice)
    if not peak:
        raise RuntimeError('Speech synthesis returned silence.')
    gain = 32767*.4/peak
    voice = array('h', (round(value*gain) for value in voice))
    samples = array('h')
    for index in range(rate*2):
        t = index/rate
        envelope = max(0, min(1, t/.1, (2-t)/.1))
        value = round(32767*.02*envelope*math.sin(2*math.pi*700*t))
        samples.extend((value,)*channels)
    samples.extend([0]*(round(rate*.4)*channels))
    samples.extend(voice)
    samples.extend([0]*(round(rate*.4)*channels))
    if sys.byteorder != 'little':
        samples.byteswap()
    output = BytesIO()
    with wave.open(output, 'wb') as stream:
        stream.setnchannels(channels)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(samples.tobytes())
    return output.getvalue()


def test_chime():
    """A quiet priming tone and three enveloped beeps, generated without files."""
    rate = 48000
    prime_frames, lead_frames, slot_frames, beep_frames = (round(rate*seconds) for seconds in (2, 2.4, 1, .6))
    samples = array('h')
    for index in range(round(rate*5.8)):
        value = 0
        if index < prime_frames:
            local_time = index/rate
            envelope = max(0, min(1, local_time/.1, (2-local_time)/.1))
            value = round(32767*.02*envelope*math.sin(2*math.pi*700*local_time))
        elif lead_frames <= index < lead_frames+3*slot_frames:
            beep_frame = (index-lead_frames) % slot_frames
            if beep_frame < beep_frames:
                local_time = beep_frame/rate
                envelope = max(0, min(1, local_time/.03, (.6-local_time)/.06))
                value = round(32767*.23*envelope*math.sin(2*math.pi*700*local_time))
        samples.extend((value, value))
    if sys.byteorder != 'little':
        samples.byteswap()
    output = BytesIO()
    with wave.open(output, 'wb') as stream:
        stream.setnchannels(2)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(samples.tobytes())
    return output.getvalue()


def detection_chime(state):
    """Happy notes or three warning beeps, with the Bluetooth warm-up."""
    if state not in ('open_clear', 'open_blocked', 'unknown'):
        raise ValueError('Unknown detection cue.')
    rate = 24000
    notes = ([(523.25, 659.25), (659.25, 783.99), (783.99, 1046.50)]
             if state == 'open_clear' else
             [(880.,), (880.,), (880.,)])
    duration = .22 if state == 'open_clear' else .28
    gap = .10 if state == 'open_clear' else .18
    samples = array('h')
    for index in range(rate*2):
        t = index/rate
        envelope = max(0, min(1, t/.1, (2-t)/.1))
        value = round(32767*.02*envelope*math.sin(2*math.pi*700*t))
        samples.extend((value, value))
    samples.extend([0]*(round(rate*.4)*2))
    for frequencies in notes:
        for index in range(round(rate*duration)):
            t = index/rate
            envelope = max(0, min(1, t/.025, (duration-t)/.07))
            tone = sum(math.sin(2*math.pi*frequency*t) for frequency in frequencies)/len(frequencies)
            value = round(32767*.25*envelope*tone)
            samples.extend((value, value))
        samples.extend([0]*(round(rate*gap)*2))
    samples.extend([0]*(round(rate*.2)*2))
    if sys.byteorder != 'little':
        samples.byteswap()
    output = BytesIO()
    with wave.open(output, 'wb') as stream:
        stream.setnchannels(2)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(samples.tobytes())
    return output.getvalue()


class SpeakerOutput:
    """Serialize manual tests and fixed status speech on one local output.

    ``available`` means a device is configured and the playback program exists;
    it is not a claim that a physical speaker is connected or audible.
    """
    def __init__(self, device=''):
        if not isinstance(device, str) or len(device) > 256 or any(c in device for c in '\0\r\n'):
            raise ValueError('Invalid configured ALSA device')
        self.device = device.strip()
        self._tool = '/usr/bin/aplay'
        self._speech_tool = '/usr/bin/espeak-ng'
        self._play_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._last_test_at = self._last_test_ok = self._error = None
        self._last_spoken_at = self._last_spoken_text = self._speech_error = None
        self._speech_cache = {}
        self._cue_cache = {}

    def status(self):
        configured = bool(self.device)
        tool_available = bool(shutil.which(self._tool)) if configured else False
        speech_available = bool(shutil.which(self._speech_tool)) if tool_available else False
        busy = self._play_lock.locked()
        with self._state_lock:
            error, last_at, last_ok = self._error, self._last_test_at, self._last_test_ok
            spoken_at, spoken_text, speech_error = self._last_spoken_at, self._last_spoken_text, self._speech_error
        if not configured:
            state, message = 'disabled', 'Speaker output is not configured.'
        elif not tool_available:
            state, message = 'unavailable', 'Audio playback tool is not installed.'
        elif busy:
            state, message = 'testing', 'Playing audio…'
        elif error:
            state, message = 'error', error
        elif last_ok:
            state, message = 'configured', 'Last playback test completed. Confirm that you heard the chime.'
        else:
            state, message = 'configured', 'Audio output is configured; use Test speaker to check it.'
        return {'configured': configured, 'available': configured and tool_available,
                'state': state, 'message': message, 'device': self.device or None,
                'backend': 'alsa', 'busy': busy, 'last_test_at': last_at,
                'last_test_ok': last_ok, 'error': error,
                'speech_available': speech_available, 'last_spoken_at': spoken_at,
                'last_spoken_text': spoken_text, 'speech_error': speech_error}

    def speak(self, text):
        if text not in SPOKEN_MESSAGES:
            raise ValueError('Unknown status announcement.')
        if not self.device:
            raise RuntimeError('Speaker output is not configured.')
        if not shutil.which(self._tool) or not shutil.which(self._speech_tool):
            raise RuntimeError('English speech playback tools are not installed.')
        if not self._play_lock.acquire(blocking=False):
            raise RuntimeError('Audio playback is already running.')
        try:
            data = self._speech_wav(text)
            result = subprocess.run([self._tool, '-q', '-D', self.device, '-t', 'wav', '-'],
                                    input=data, capture_output=True, timeout=12, check=False)
            if result.returncode:
                detail = result.stderr.decode('utf-8', 'replace').strip()[:400]
                raise RuntimeError('Spoken status playback failed'+(': '+detail if detail else '.'))
            with self._state_lock:
                self._last_spoken_at = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
                self._last_spoken_text, self._speech_error = text, None
        except subprocess.TimeoutExpired:
            with self._state_lock:
                self._speech_error = 'Spoken status playback timed out.'
            raise RuntimeError('Spoken status playback timed out.') from None
        except Exception as exc:
            with self._state_lock:
                self._speech_error = str(exc) or type(exc).__name__
            raise
        finally:
            self._play_lock.release()
        return self.status()

    def test(self):
        if not self.device:
            raise RuntimeError('Speaker output is not configured.')
        if not shutil.which(self._tool):
            raise RuntimeError('Audio playback tool is not installed.')
        if not self._play_lock.acquire(blocking=False):
            raise RuntimeError('Audio playback is already running.')
        with self._state_lock:
            self._last_test_at = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
            self._last_test_ok, self._error = None, None
        try:
            result = subprocess.run([self._tool, '-q', '-D', self.device, '-t', 'wav', '-'],
                                    input=test_chime(), capture_output=True, timeout=10, check=False)
            if result.returncode:
                detail = result.stderr.decode('utf-8', 'replace').strip()[:400]
                raise RuntimeError('Speaker playback failed'+(': '+detail if detail else '.'))
            with self._state_lock:
                self._last_test_ok = True
        except subprocess.TimeoutExpired:
            self._failed('Speaker playback timed out. Check the audio connection.')
            raise RuntimeError(self.status()['error']) from None
        except OSError as exc:
            self._failed('Could not run speaker playback: '+str(exc)[:300])
            raise RuntimeError(self.status()['error']) from None
        except Exception as exc:
            self._failed(str(exc) or type(exc).__name__)
            raise
        finally:
            self._play_lock.release()
        return self.status()

    def _speech_wav(self, text):
        """Called only with the shared playback lock held; cached and local."""
        if not shutil.which(self._speech_tool):
            raise RuntimeError('English speech playback tools are not installed.')
        data = self._speech_cache.get(text)
        if data is None:
            result = subprocess.run([self._speech_tool, '--stdout', '-v', 'en-us',
                                     '-s', '165', '-a', '100', text],
                                    capture_output=True, timeout=5, check=False)
            if result.returncode:
                raise RuntimeError('English speech synthesis failed.')
            data = prepare_speech_wav(result.stdout)
            self._speech_cache[text] = data
        return data

    def play_detection_status(self, state, cancel_event):
        """Speak one fixed state phrase with the same cancellation as beeps."""
        if state not in DETECTION_MESSAGES:
            raise ValueError('Unknown spoken detection state.')
        text = DETECTION_MESSAGES[state]
        try:
            completed = self._play_cancellable_wav(lambda: self._speech_wav(text), cancel_event)
            if completed:
                with self._state_lock:
                    self._last_spoken_at = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
                    self._last_spoken_text, self._speech_error = text, None
            return completed
        except Exception as exc:
            with self._state_lock:
                self._speech_error = str(exc) or type(exc).__name__
            raise

    def play_detection_cue(self, state, cancel_event):
        """Play a fixed motif; cancel stale audio without interrupting other uses.

        Returns False if cancelled. The caller owns a worker thread: inference
        and HTTP handlers never wait for Bluetooth playback.
        """
        if state not in ('open_clear', 'open_blocked', 'unknown'):
            raise ValueError('Unknown detection cue.')
        def make_data():
            data = self._cue_cache.get(state)
            if data is None:
                data = detection_chime(state)
                self._cue_cache[state] = data
            return data
        return self._play_cancellable_wav(make_data, cancel_event)

    def _play_cancellable_wav(self, make_data, cancel_event):
        if cancel_event.is_set():
            return False
        if not self.device:
            raise RuntimeError('Speaker output is not configured.')
        if not shutil.which(self._tool):
            raise RuntimeError('Audio playback tool is not installed.')
        if not self._play_lock.acquire(blocking=False):
            raise RuntimeError('Audio playback is already running.')
        process = None
        io_worker = None
        finished, result = threading.Event(), {}
        try:
            data = make_data()
            if cancel_event.is_set():
                return False
            process = subprocess.Popen([self._tool, '-q', '-D', self.device, '-t', 'wav', '-'],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE)
            # Feed the pipe with one communicate() call, matching normal test
            # and speech playback. Repeated communicate timeouts on POSIX can
            # leave the input pipe partially written. A separate I/O thread
            # lets us cancel without stopping the feed or changing WAV input.
            def communicate_once():
                try:
                    _, result['stderr'] = process.communicate(input=data)
                except Exception as exc:
                    result['error'] = exc
                finally:
                    finished.set()
            io_worker = threading.Thread(target=communicate_once, name='detection-audio-io', daemon=True)
            io_worker.start()
            deadline = time.monotonic()+DETECTION_PLAYBACK_TIMEOUT
            while not finished.is_set():
                if cancel_event.is_set():
                    process.terminate()
                    if not finished.wait(.5):
                        process.kill()
                        finished.wait(.5)
                    return False
                remaining = deadline-time.monotonic()
                if remaining <= 0:
                    process.kill()
                    finished.wait(.5)
                    detail = result.get('stderr', b'').decode('utf-8', 'replace').strip()[:400]
                    raise RuntimeError('Detection audio timed out'+(': '+detail if detail else '.'))
                finished.wait(min(.1, remaining))
            if cancel_event.is_set():
                return False
            if result.get('error'):
                raise RuntimeError('Detection audio I/O failed: '+str(result['error'])[:300])
            if process.returncode:
                detail = result.get('stderr', b'').decode('utf-8', 'replace').strip()[:400]
                raise RuntimeError('Detection audio failed'+(': '+detail if detail else '.'))
            return True
        finally:
            try:
                if process is not None and process.poll() is None:
                    process.kill()
                if io_worker is not None:
                    io_worker.join(timeout=1)
            finally:
                self._play_lock.release()

    def _failed(self, message):
        with self._state_lock:
            self._last_test_ok, self._error = False, message
