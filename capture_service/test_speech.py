"""Offline voice checks: all synthesis/playback programs are mocked."""
from array import array
from io import BytesIO
import math
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio import SpeakerOutput, prepare_speech_wav, DETECTION_MESSAGES
import threading


def voice_wav(rate=8000, channels=1, width=2, silent=False):
    data = array('h', (0 if silent else round(1200*math.sin(2*math.pi*400*i/rate))
                       for i in range(rate//5) for _ in range(channels)))
    if sys.byteorder != 'little':
        data.byteswap()
    b = BytesIO()
    with wave.open(b, 'wb') as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return b.getvalue()


class SpeechTests(unittest.TestCase):
    def test_detection_phrases_use_cached_local_synthesis_and_cancellable_output(self):
        speaker = SpeakerOutput('garage_speaker')
        synthesis = SimpleNamespace(returncode=0, stdout=voice_wav(), stderr=b'')
        cancel = threading.Event()
        def playback(make_data, event):
            self.assertIs(event, cancel)
            self.assertTrue(make_data().startswith(b'RIFF'))
            return True
        with patch('audio.shutil.which', return_value='/tool'), \
             patch('audio.subprocess.run', return_value=synthesis) as run, \
             patch.object(speaker, '_play_cancellable_wav', side_effect=playback):
            for state, phrase in DETECTION_MESSAGES.items():
                self.assertTrue(speaker.play_detection_status(state, cancel))
                self.assertTrue(speaker.play_detection_status(state, cancel))
                self.assertEqual(speaker.status()['last_spoken_text'], phrase)
            self.assertEqual(run.call_count, len(DETECTION_MESSAGES))
            self.assertEqual([call.args[0][-1] for call in run.call_args_list], list(DETECTION_MESSAGES.values()))

    def test_cancelled_detection_speech_never_launches_audio_or_records_completion(self):
        speaker = SpeakerOutput('garage_speaker')
        cancel = threading.Event()
        def synthesis(*args, **kwargs):
            cancel.set()  # State changed while the local synthesizer was running.
            return SimpleNamespace(returncode=0, stdout=voice_wav(), stderr=b'')
        with patch('audio.shutil.which', return_value='/tool'), \
             patch('audio.subprocess.run', side_effect=synthesis), \
             patch('audio.subprocess.Popen') as popen:
            self.assertFalse(speaker.play_detection_status('closed', cancel))
            popen.assert_not_called()
            self.assertIsNone(speaker.status()['last_spoken_text'])
            self.assertFalse(speaker._play_lock.locked())

    def test_detection_voice_rejects_arbitrary_text_and_shares_audio_lock(self):
        speaker = SpeakerOutput('garage_speaker')
        with patch('audio.shutil.which', return_value='/tool'), patch('audio.subprocess.run') as run:
            for state in ('not_a_state', '--help', 'Say anything'):
                with self.assertRaises(ValueError):
                    speaker.play_detection_status(state, threading.Event())
            speaker._play_lock.acquire()
            try:
                with self.assertRaisesRegex(RuntimeError, 'already running'):
                    speaker.play_detection_status('closed', threading.Event())
            finally:
                speaker._play_lock.release()
            run.assert_not_called()

    def test_pcm_has_quiet_nonzero_prime_gap_voice_and_tail_with_bounded_peak(self):
        for channels in (1, 2):
            with self.subTest(channels=channels):
                data = prepare_speech_wav(voice_wav(channels=channels))
                with wave.open(BytesIO(data), 'rb') as w:
                    self.assertEqual((w.getframerate(), w.getnchannels(), w.getsampwidth()), (8000, channels, 2))
                    self.assertAlmostEqual(w.getnframes()/8000, 3)
                    samples = array('h', w.readframes(w.getnframes()))
                if sys.byteorder != 'little':
                    samples.byteswap()
                left = samples[::channels]
                self.assertGreater(max(left[:16000]), 600)
                self.assertLessEqual(max(abs(v) for v in left[:16000]), round(32767*.02))
                self.assertFalse(any(left[16000:19200]))
                self.assertGreater(max(left[19200:20800]), 13000)
                self.assertLessEqual(max(abs(v) for v in left), round(32767*.4))
                self.assertFalse(any(left[20800:]))
                if channels == 2:
                    self.assertEqual(left, samples[1::2])

    def test_bad_synthesis_data_is_rejected(self):
        for data in (voice_wav(silent=True), voice_wav(width=1), b'x'*2_000_001):
            with self.subTest(bytes=len(data)), self.assertRaises(RuntimeError):
                prepare_speech_wav(data)

    def test_only_fixed_status_phrases_can_reach_local_tools(self):
        speaker = SpeakerOutput('garage_speaker')
        with patch('audio.subprocess.run') as run:
            for text in ('--help', 'Say anything from the browser', 'Image collection started.\nextra'):
                with self.assertRaises(ValueError):
                    speaker.speak(text)
            run.assert_not_called()

    def test_boot_readiness_and_resumed_phrases_use_local_speech_allowlist(self):
        speaker = SpeakerOutput('garage_speaker')
        success = SimpleNamespace(returncode=0, stderr=b'')
        synthesis = SimpleNamespace(returncode=0, stdout=voice_wav(), stderr=b'')
        with patch('audio.shutil.which', return_value='/tool'), \
             patch('audio.subprocess.run', side_effect=[synthesis, success, synthesis, success]) as run:
            for phrase in ('Ready to start collection.', 'Image collection resumed.'):
                speaker.speak(phrase)
            self.assertEqual([call.args[0][-1] for call in run.call_args_list[::2]],
                             ['Ready to start collection.', 'Image collection resumed.'])
            self.assertEqual(speaker.status()['last_spoken_text'], 'Image collection resumed.')

    def test_speech_uses_fixed_local_tools_output_and_cached_wav(self):
        speaker = SpeakerOutput('garage_speaker')
        success = SimpleNamespace(returncode=0, stderr=b'')
        synthesis = SimpleNamespace(returncode=0, stdout=voice_wav(), stderr=b'')
        with patch('audio.shutil.which', return_value='/tool'), \
             patch('audio.subprocess.run', side_effect=[synthesis, success, success]) as run:
            speaker.speak('Image collection started.')
            speaker.speak('Image collection started.')
            calls = run.call_args_list
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[0].args[0], ['/usr/bin/espeak-ng', '--stdout', '-v', 'en-us', '-s', '165', '-a', '100', 'Image collection started.'])
            self.assertEqual(calls[0].kwargs['timeout'], 5)
            self.assertEqual(calls[1].args[0], ['/usr/bin/aplay', '-q', '-D', 'garage_speaker', '-t', 'wav', '-'])
            self.assertEqual(calls[1].kwargs['timeout'], 12)
            self.assertEqual(calls[1].kwargs['input'], calls[2].kwargs['input'])
            self.assertTrue(calls[1].kwargs['input'].startswith(b'RIFF'))
            self.assertTrue(all('shell' not in call.kwargs for call in calls))
            self.assertEqual(speaker.status()['last_spoken_text'], 'Image collection started.')
            self.assertIsNotNone(speaker.status()['last_spoken_at'])
            self.assertIsNone(speaker.status()['speech_error'])
            self.assertFalse(speaker.status()['busy'])

    def test_missing_speech_tool_leaves_manual_test_available(self):
        speaker = SpeakerOutput('garage_speaker')
        with patch('audio.shutil.which', side_effect=lambda tool: tool if tool.endswith('/aplay') else None), \
             patch('audio.subprocess.run') as run:
            self.assertTrue(speaker.status()['available'])
            self.assertFalse(speaker.status()['speech_available'])
            with self.assertRaisesRegex(RuntimeError, 'tools are not installed'):
                speaker.speak('Camera ready.')
            run.assert_not_called()

    def test_speech_and_manual_test_share_nonblocking_playback_lock(self):
        speaker = SpeakerOutput('garage_speaker')
        def synthesizing(*args, **kwargs):
            with self.assertRaisesRegex(RuntimeError, 'already running'):
                speaker.test()
            with self.assertRaisesRegex(RuntimeError, 'already running'):
                speaker.speak('Image collection stopped.')
            return SimpleNamespace(returncode=0, stdout=voice_wav(), stderr=b'')
        def run_program(*args, **kwargs):
            if args[0][0].endswith('espeak-ng'):
                return synthesizing(*args, **kwargs)
            return SimpleNamespace(returncode=0, stderr=b'')
        with patch('audio.shutil.which', return_value='/tool'), \
             patch('audio.subprocess.run', side_effect=run_program) as run:
            speaker.speak('Camera ready.')
            self.assertEqual(run.call_count, 2)
            self.assertFalse(speaker.status()['busy'])

    def test_failures_release_lock_record_error_and_preserve_manual_test_result(self):
        speaker = SpeakerOutput('garage_speaker')
        speaker._last_test_ok = True
        errors = [SimpleNamespace(returncode=1, stderr=b'failed'), subprocess.TimeoutExpired('espeak-ng', 5), FileNotFoundError('gone')]
        with patch('audio.shutil.which', return_value='/tool'):
            for error in errors:
                with self.subTest(error=type(error).__name__), patch('audio.subprocess.run', side_effect=error if isinstance(error, Exception) else None, return_value=error):
                    with self.assertRaises(Exception):
                        speaker.speak('Camera ready.')
                    self.assertFalse(speaker.status()['busy'])
                    self.assertTrue(speaker.status()['last_test_ok'])
                    self.assertIsNotNone(speaker.status()['speech_error'])


if __name__ == '__main__':
    unittest.main()
