"""Detection audio stays local, serialized, bounded and silent when closed."""
from array import array
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio import SpeakerOutput, detection_chime
from detection_audio import DetectionAudio


class FakeSpeaker:
    def __init__(self):
        self.calls = []
        self.action = None

    def status(self):
        return {'available': True}

    def play_detection_cue(self, state, cancel):
        self.calls.append(state)
        if self.action:
            return self.action(state, cancel)
        return True


class DetectionAudioTests(unittest.TestCase):
    def setUp(self):
        self.speaker = FakeSpeaker()
        self.audio = DetectionAudio(self.speaker, autostart=False)

    def tearDown(self):
        self.audio.close()

    def test_only_distinct_current_open_states_queue_and_closed_is_silent(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        self.audio.set_state('open_clear')
        self.assertTrue(self.audio._deliver_one())
        self.assertFalse(self.audio._deliver_one())
        self.assertEqual(self.speaker.calls, ['open_clear'])
        self.audio.set_state('open_blocked')
        self.audio.set_state('closed')
        self.assertFalse(self.audio._deliver_one())
        self.assertEqual(self.speaker.calls, ['open_clear'])

    def test_newest_state_replaces_queued_cue_and_unknown_cancels_clear(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        self.audio.set_state('open_blocked')
        self.audio._deliver_one()
        self.assertEqual(self.speaker.calls, ['open_blocked'])
        self.audio.set_state('open_clear')
        self.audio.set_state('unknown')
        self.assertFalse(self.audio._deliver_one())

    def test_changed_state_cancels_inflight_cue_and_delivers_newest_after(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        def action(state, cancel):
            self.audio.set_state('open_blocked')
            self.assertTrue(cancel.is_set())
            return False
        self.speaker.action = action
        self.audio._deliver_one()
        self.assertIsNone(self.audio.status()['last_cue'])
        self.speaker.action = None
        self.audio._deliver_one()
        self.assertEqual(self.speaker.calls, ['open_clear', 'open_blocked'])
        self.assertEqual(self.audio.status()['last_cue'], 'open_blocked')

    def test_mode_and_mute_cancel_without_changing_saved_preference(self):
        self.audio.set_state('open_clear')
        self.assertFalse(self.audio._deliver_one())
        self.audio.set_active(True)
        self.assertFalse(self.audio._deliver_one())
        self.audio.set_state('open_clear')
        self.audio.set_enabled(False)
        self.assertFalse(self.audio._deliver_one())
        self.audio.set_active(False)
        self.audio.set_active(True)
        self.assertFalse(self.audio._deliver_one())
        self.audio.set_enabled(True)
        self.assertFalse(self.audio._deliver_one())
        self.audio.set_state('open_clear')
        self.audio._deliver_one()
        self.assertEqual(self.speaker.calls, ['open_clear'])
        self.audio.set_active(False)
        self.assertTrue(self.audio.status()['enabled'])

    def test_shared_speaker_busy_retries_only_same_current_state(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        self.speaker.action = lambda *args: (_ for _ in ()).throw(RuntimeError('Audio playback is already running.'))
        self.audio._deliver_one()
        self.assertEqual(self.audio.status()['pending'], 'open_clear')
        self.audio.set_state('closed')
        self.assertFalse(self.audio._deliver_one())
        self.assertIsNone(self.audio.status()['pending'])

    def test_invalid_values_never_play(self):
        for state in ('', 'CLOSED', 'arbitrary text'):
            with self.assertRaises(ValueError):
                self.audio.set_state(state)
        for method in (self.audio.set_enabled, self.audio.set_active):
            with self.assertRaises(ValueError):
                method(1)
        self.assertEqual(self.speaker.calls, [])


class DetectionWavTests(unittest.TestCase):
    def test_fixed_motifs_are_distinct_bounded_and_include_bluetooth_warmup(self):
        payloads = []
        for state in ('open_clear', 'open_blocked'):
            payload = detection_chime(state)
            payloads.append(payload)
            with wave.open(BytesIO(payload), 'rb') as stream:
                rate = stream.getframerate()
                self.assertEqual((rate, stream.getnchannels(), stream.getsampwidth()), (24000, 2, 2))
                self.assertGreater(stream.getnframes()/rate, 3)
                self.assertLess(stream.getnframes()/rate, 5)
                samples = array('h', stream.readframes(stream.getnframes()))
            if sys.byteorder != 'little':
                samples.byteswap()
            self.assertEqual(samples[::2], samples[1::2])
            left = samples[::2]
            self.assertLessEqual(max(abs(value) for value in left), round(32767*.25))
            self.assertGreater(max(left[:rate*2]), 600)
            self.assertFalse(any(left[rate*2:round(rate*2.4)]))
            self.assertGreater(max(left[round(rate*2.4):]), 5000)
        self.assertNotEqual(payloads[0], payloads[1])
        with self.assertRaises(ValueError):
            detection_chime('closed')

    def test_process_is_cancelled_and_speaker_lock_released(self):
        output = SpeakerOutput('garage_speaker')
        cancel = threading.Event()
        class Process:
            returncode = None
            terminated = False
            stopped = threading.Event()
            def communicate(self, **kwargs):
                cancel.set()
                self.stopped.wait(1)
                return b'', b''
            def terminate(self):
                self.terminated = True
                self.returncode = -15
                self.stopped.set()
            def kill(self):
                self.terminated = True
                self.returncode = -9
                self.stopped.set()
            def poll(self):
                return self.returncode
        process = Process()
        with patch('audio.shutil.which', return_value='/usr/bin/aplay'), \
             patch('audio.subprocess.Popen', return_value=process) as popen:
            self.assertFalse(output.play_detection_cue('open_clear', cancel))
        self.assertTrue(process.terminated)
        self.assertFalse(output._play_lock.locked())
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ['/usr/bin/aplay', '-q', '-D', 'garage_speaker', '-t', 'wav', '-'])
        self.assertNotIn('shell', kwargs)

    def test_existing_playback_lock_rejects_detection_cue(self):
        output = SpeakerOutput('garage_speaker')
        output._play_lock.acquire()
        try:
            with patch('audio.shutil.which', return_value='/usr/bin/aplay'), patch('audio.subprocess.Popen') as popen:
                with self.assertRaisesRegex(RuntimeError, 'already running'):
                    output.play_detection_cue('open_blocked', threading.Event())
                popen.assert_not_called()
        finally:
            output._play_lock.release()

    def test_real_slow_consumer_receives_entire_wav_across_poll_timeouts(self):
        # Reading more slowly than a pipe can hold reproduces the POSIX bug
        # where communicate(input=..., timeout=.1) followed by input=None left
        # aplay waiting for the unwritten remainder forever. No sound is played.
        output = SpeakerOutput('garage_speaker')
        data = detection_chime('open_clear')
        child = (
            'import sys,time; total=0\n'
            'while True:\n'
            ' chunk=sys.stdin.buffer.read(8192)\n'
            ' if not chunk: break\n'
            ' total+=len(chunk); time.sleep(.01)\n'
            'sys.exit(0 if total=='+str(len(data))+' else 7)\n'
        )
        real_popen = subprocess.Popen
        def consumer(argv, **kwargs):
            self.assertEqual(kwargs['stdin'], subprocess.PIPE)
            return real_popen([sys.executable, '-c', child], **kwargs)
        with patch('audio.shutil.which', return_value='/usr/bin/aplay'), \
             patch('audio.subprocess.Popen', side_effect=consumer):
            self.assertTrue(output.play_detection_cue('open_clear', threading.Event()))
        self.assertFalse(output._play_lock.locked())

    def test_timeout_retains_real_child_stderr_and_releases_speaker(self):
        output = SpeakerOutput('garage_speaker')
        child = 'import sys,time; sys.stderr.write("transport diagnostic"); sys.stderr.flush(); time.sleep(10)'
        real_popen = subprocess.Popen
        def stalled(argv, **kwargs):
            return real_popen([sys.executable, '-c', child], **kwargs)
        with patch('audio.shutil.which', return_value='/usr/bin/aplay'), \
             patch('audio.subprocess.Popen', side_effect=stalled), \
             patch('audio.DETECTION_PLAYBACK_TIMEOUT', .25):
            with self.assertRaisesRegex(RuntimeError, 'timed out: transport diagnostic'):
                output.play_detection_cue('open_clear', threading.Event())
        self.assertFalse(output._play_lock.locked())


if __name__ == '__main__':
    unittest.main()
