"""Manual speaker playback tests; subprocess is always mocked, never audible."""
from array import array
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio import SpeakerOutput, test_chime
import server


class SpeakerOutputTests(unittest.TestCase):
    def test_chime_has_quiet_faded_priming_and_three_bounded_beeps(self):
        with wave.open(BytesIO(test_chime()), 'rb') as stream:
            self.assertEqual((stream.getnchannels(), stream.getsampwidth(), stream.getframerate()), (2, 2, 48000))
            self.assertAlmostEqual(stream.getnframes()/stream.getframerate(), 5.8)
            samples = array('h', stream.readframes(stream.getnframes()))
            if sys.byteorder != 'little':
                samples.byteswap()
        left, right = samples[::2], samples[1::2]
        self.assertEqual(left, right)
        self.assertGreater(max(left), 7000)
        self.assertLessEqual(max(abs(value) for value in left), round(32767*.23))
        segment = lambda start, end: left[round(start*48000):round(end*48000)]
        priming = segment(0, 2)
        self.assertGreater(max(priming), 600)
        self.assertLessEqual(max(abs(value) for value in priming), round(32767*.02))
        self.assertLess(max(abs(value) for value in segment(0, .01)), 70)
        self.assertLess(max(abs(value) for value in segment(1.99, 2)), 70)
        for start, end in ((2, 2.4), (3, 3.4), (4, 4.4), (5, 5.8)):
            self.assertFalse(any(segment(start, end)), (start, end))
        for start in (2.4, 3.4, 4.4):
            self.assertGreater(max(segment(start+.03, start+.54)), 7000)
            self.assertLess(max(abs(v) for v in segment(start, start+.01)), 2600)
            self.assertLess(max(abs(v) for v in segment(start+.59, start+.6)), 1400)
        middle = segment(2.45, 2.9)
        positive_crossings = sum(a <= 0 < b for a, b in zip(middle, middle[1:]))
        self.assertAlmostEqual(positive_crossings/.45, 700, delta=3)

    def test_disabled_status_and_test_never_execute_program(self):
        output = SpeakerOutput()
        with patch('audio.shutil.which') as which, patch('audio.subprocess.run') as run:
            self.assertEqual(output.status()['state'], 'disabled')
            self.assertFalse(output.status()['available'])
            with self.assertRaisesRegex(RuntimeError, 'not configured'):
                output.test()
            which.assert_not_called()
            run.assert_not_called()

    def test_missing_tool_is_distinct_and_does_not_play(self):
        output = SpeakerOutput('configured-device')
        with patch('audio.shutil.which', return_value=None), patch('audio.subprocess.run') as run:
            status = output.status()
            self.assertTrue(status['configured'])
            self.assertFalse(status['available'])
            self.assertEqual(status['state'], 'unavailable')
            with self.assertRaisesRegex(RuntimeError, 'not installed'):
                output.test()
            run.assert_not_called()

    def test_status_does_not_play_and_test_uses_fixed_argv_and_in_memory_wav(self):
        output = SpeakerOutput('plughw:CARD=ChosenSpeaker,DEV=0')
        with patch('audio.shutil.which', return_value='/usr/bin/aplay'), \
             patch('audio.subprocess.run', return_value=SimpleNamespace(returncode=0, stderr=b'')) as run:
            self.assertEqual(output.status()['state'], 'configured')
            run.assert_not_called()
            result = output.test()
            args, kwargs = run.call_args
            self.assertEqual(args[0], ['/usr/bin/aplay', '-q', '-D', output.device, '-t', 'wav', '-'])
            self.assertEqual(kwargs['timeout'], 10)
            self.assertTrue(kwargs['capture_output'])
            self.assertNotIn('shell', kwargs)
            self.assertTrue(kwargs['input'].startswith(b'RIFF'))
            self.assertTrue(result['last_test_ok'])
            self.assertIsNotNone(result['last_test_at'])
            self.assertIsNone(result['error'])
            self.assertFalse(result['busy'])

    def test_failure_records_error_releases_lock_and_allows_retry(self):
        output = SpeakerOutput('configured-device')
        with patch('audio.shutil.which', return_value='/usr/bin/aplay'), \
             patch('audio.subprocess.run', side_effect=[SimpleNamespace(returncode=1, stderr=b'ALSA: device unavailable'),
                                                       SimpleNamespace(returncode=0, stderr=b'')]):
            with self.assertRaisesRegex(RuntimeError, 'device unavailable'):
                output.test()
            self.assertFalse(output.status()['last_test_ok'])
            self.assertFalse(output.status()['busy'])
            self.assertEqual(output.status()['state'], 'error')
            self.assertTrue(output.test()['last_test_ok'])
            self.assertIsNone(output.status()['error'])

    def test_timeout_and_program_start_failure_release_lock(self):
        for failure, message in [(subprocess.TimeoutExpired('/usr/bin/aplay', 10), 'timed out'),
                                 (FileNotFoundError('Playback program disappeared'), 'Could not run')]:
            with self.subTest(message=message):
                output = SpeakerOutput('configured-device')
                with patch('audio.shutil.which', return_value='/usr/bin/aplay'), \
                     patch('audio.subprocess.run', side_effect=failure):
                    with self.assertRaisesRegex(RuntimeError, message):
                        output.test()
                    status = output.status()
                    self.assertFalse(status['busy'])
                    self.assertFalse(status['last_test_ok'])
                    self.assertIn(message, status['error'])

    def test_overlapping_request_is_rejected_without_second_playback(self):
        output = SpeakerOutput('configured-device')
        def playing(*args, **kwargs):
            self.assertTrue(output.status()['busy'])
            with self.assertRaisesRegex(RuntimeError, 'already running'):
                output.test()
            return SimpleNamespace(returncode=0, stderr=b'')
        with patch('audio.shutil.which', return_value='/usr/bin/aplay'), patch('audio.subprocess.run', side_effect=playing) as run:
            output.test()
            self.assertEqual(run.call_count, 1)
            self.assertFalse(output.status()['busy'])

    def test_empty_cli_audio_values_are_disabled_without_starting_real_service(self):
        for args in (['--audio-device='], ['--audio-device', ''], ['--audio-device']):
            with self.subTest(args=args), patch.object(sys, 'argv', ['server.py', *args]), \
                 patch('server.CameraStream'), patch('server.CaptureManager'), \
                 patch('server.StatusAnnouncer'), \
                 patch('server.create_server') as capture_server, patch('server.signal.signal'), \
                 patch('server.logging.basicConfig'), patch('audio.subprocess.run') as run:
                server.main()
                speaker = capture_server.call_args.args[4]
                self.assertFalse(speaker.status()['configured'])
                run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
