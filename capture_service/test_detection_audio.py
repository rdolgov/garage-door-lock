"""State speech and tones stay local, serialized, bounded and cancellable."""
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
from audio import SpeakerOutput, detection_chime, DETECTION_MESSAGES
from detection_audio import (CLEAR_INTERRUPTION_SECONDS, CLEAR_RECENT_SECONDS, DetectionAudio,
                             WARNING_REPEAT_SECONDS, WARNING_RETRY_SECONDS)


class FakeSpeaker:
    def __init__(self):
        self.calls = []
        self.messages = []
        self.action = None
        self.speech_action = None

    def status(self):
        return {'available': True}

    def play_detection_cue(self, state, cancel):
        self.calls.append(state)
        if self.action:
            return self.action(state, cancel)
        return True

    def play_detection_status(self, state, cancel):
        self.messages.append(DETECTION_MESSAGES[state])
        return self.speech_action(state, cancel) if self.speech_action else True


class DetectionAudioTests(unittest.TestCase):
    def setUp(self):
        self.speaker = FakeSpeaker()
        self.now = 0.0
        self.audio = DetectionAudio(self.speaker, autostart=False, clock=lambda: self.now)

    def tearDown(self):
        self.audio.close()

    def test_only_distinct_states_queue_and_closed_has_voice_only(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        self.audio.set_state('open_clear')
        self.assertTrue(self.audio._deliver_one())
        self.assertFalse(self.audio._deliver_one())
        self.assertEqual(self.speaker.calls, ['open_clear'])
        self.audio.set_state('open_blocked')
        self.audio.set_state('closed')
        self.speaker.action = None
        self.assertTrue(self.audio._deliver_one())
        self.assertFalse(self.audio._deliver_one())
        self.assertEqual(self.speaker.calls, ['open_clear'])
        self.assertEqual(self.speaker.messages, ['Door open and clear.', 'Door closed.'])

    def test_newest_state_replaces_queued_cue_and_unknown_warns_instead_of_clear(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        self.audio.set_state('open_blocked')
        self.audio._deliver_one()
        self.assertEqual(self.speaker.calls, ['open_blocked'])
        self.audio.set_state('open_clear')
        self.audio.set_state('unknown')
        self.assertTrue(self.audio._deliver_one())
        self.assertEqual(self.speaker.calls, ['open_blocked'])
        self.assertEqual(self.speaker.messages[-1], 'Door status unknown. Do not close the door.')

    def test_unheard_transient_states_do_not_repeat_recent_clear_audio(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        self.assertTrue(self.audio._deliver_one())
        for interrupted_state in ('unknown', 'open_blocked'):
            with self.subTest(interruption=interrupted_state):
                self.now += 1
                self.audio.set_state(interrupted_state)
                self.assertEqual(self.audio.status()['pending'], interrupted_state)
                self.now += 1.5
                self.audio.set_state('open_clear')
                self.assertFalse(self.audio._deliver_one())
                self.assertIsNone(self.audio.status()['pending'])
        self.assertEqual(self.speaker.messages, [DETECTION_MESSAGES['open_clear']])
        self.assertEqual(self.speaker.calls, ['open_clear'])

    def test_interrupted_unknown_speech_leaves_confirmed_clear_quiet(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        self.audio._deliver_one()
        self.now += 1
        self.audio.set_state('unknown')

        def interrupt(state, cancel):
            self.assertEqual(state, 'unknown')
            self.now += 1
            self.audio.set_state('open_clear')
            self.assertTrue(cancel.is_set())
            return False

        self.speaker.speech_action = interrupt
        self.assertTrue(self.audio._deliver_one())
        self.assertFalse(self.audio._deliver_one())
        self.assertEqual(self.audio.status()['last_message'], DETECTION_MESSAGES['open_clear'])
        self.assertEqual(self.speaker.calls, ['open_clear'])

    def test_completed_nonclear_audio_rearms_clear_without_delaying_warning(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        self.audio._deliver_one()
        for state in ('unknown', 'open_blocked'):
            with self.subTest(state=state):
                self.now += 1
                self.audio.set_state(state)
                self.assertTrue(self.audio._deliver_one())
                self.assertEqual(self.audio.status()['last_message'], DETECTION_MESSAGES[state])
                self.assertFalse(self.audio._deliver_one())
                self.audio.set_state('open_clear')
                self.assertTrue(self.audio._deliver_one())
        self.assertEqual(self.speaker.messages, [DETECTION_MESSAGES[state] for state in
                         ('open_clear', 'unknown', 'open_clear', 'open_blocked', 'open_clear')])
        self.assertEqual(self.speaker.calls, ['open_clear', 'open_clear', 'open_blocked', 'open_clear'])

    def test_sustained_blockage_closing_and_older_notice_rearm_clear(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        self.audio._deliver_one()
        for state, wait_before, wait_during in (
                ('open_blocked', 0, CLEAR_INTERRUPTION_SECONDS),
                ('closed', 0, 0),
                ('unknown', CLEAR_RECENT_SECONDS, 0)):
            with self.subTest(interruption=state):
                self.now += wait_before
                self.audio.set_state(state)
                self.now += wait_during
                self.audio.set_state('open_clear')
                self.assertTrue(self.audio._deliver_one())
        self.assertEqual(self.speaker.messages, [DETECTION_MESSAGES['open_clear']]*4)
        self.assertEqual(self.speaker.calls, ['open_clear']*4)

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
        self.assertTrue(self.audio._deliver_one())
        self.assertFalse(self.audio._deliver_one())
        self.assertIsNone(self.audio.status()['pending'])

    def test_blocked_repeats_after_pause_but_clear_chimes_only_once(self):
        self.audio.set_active(True)
        self.audio.set_state('open_blocked')
        for _ in range(3):
            self.assertTrue(self.audio._deliver_one())
            self.assertTrue(self.audio.status()['warning_repeating'])
            self.assertEqual(self.audio.status()['next_cue_in_seconds'], WARNING_REPEAT_SECONDS)
            self.assertFalse(self.audio._deliver_one())
            self.now += WARNING_REPEAT_SECONDS
            self.audio.set_state('open_blocked')  # Fresh observations do not reset the timer.
        self.audio.set_state('open_clear')
        self.assertTrue(self.audio._deliver_one())  # Clear does not wait for the warning timer.
        self.now += 100
        self.assertFalse(self.audio._deliver_one())
        self.assertFalse(self.audio.status()['warning_repeating'])
        self.assertEqual(self.speaker.calls, ['open_blocked']*3+['open_clear'])
        self.assertEqual(self.speaker.messages, ['Door open and blocked.', 'Door open and clear.'])

    def test_mute_collection_and_shutdown_cancel_delayed_repeats(self):
        for action in (lambda: self.audio.set_enabled(False),
                       lambda: self.audio.set_active(False), lambda: self.audio.close()):
            with self.subTest(action=action):
                self.audio.close()
                self.audio = DetectionAudio(self.speaker, autostart=False, clock=lambda: self.now)
                self.audio.set_active(True)
                self.audio.set_state('open_blocked')
                self.audio._deliver_one()
                count = len(self.speaker.calls)
                action()
                self.now += 100
                self.assertFalse(self.audio._deliver_one())
                self.assertEqual(len(self.speaker.calls), count)
                self.assertFalse(self.audio.status()['warning_repeating'])

    def test_failed_warning_retries_with_backoff_and_recovers(self):
        self.audio.set_active(True)
        self.audio.set_state('open_blocked')
        self.speaker.action = lambda *args: (_ for _ in ()).throw(RuntimeError('Bluetooth disconnected'))
        self.audio._deliver_one()
        self.assertEqual(self.audio.status()['error'], 'Bluetooth disconnected')
        self.assertEqual(self.audio.status()['next_cue_in_seconds'], WARNING_RETRY_SECONDS)
        self.assertFalse(self.audio._deliver_one())
        self.now += WARNING_RETRY_SECONDS
        self.speaker.action = None
        self.assertTrue(self.audio._deliver_one())
        self.assertIsNone(self.audio.status()['error'])
        self.assertEqual(self.speaker.calls, ['open_blocked', 'open_blocked'])

    def test_busy_warning_retry_budget_then_backoff_is_bounded(self):
        self.audio.set_active(True)
        self.audio.set_state('open_blocked')
        self.speaker.action = lambda *args: (_ for _ in ()).throw(RuntimeError('Audio playback is already running.'))
        self.audio._deliver_one()
        self.assertEqual(self.audio.status()['next_cue_in_seconds'], .25)
        self.assertFalse(self.audio._deliver_one())
        self.now = 9
        self.audio._deliver_one()
        self.assertIn('already running', self.audio.status()['error'])
        self.assertEqual(self.audio.status()['next_cue_in_seconds'], WARNING_RETRY_SECONDS)
        self.audio.set_state('closed')
        self.now += WARNING_RETRY_SECONDS
        self.assertTrue(self.audio._deliver_one())
        self.assertFalse(self.audio._deliver_one())

    def test_speech_failure_does_not_prevent_warning_and_does_not_repeat_speech(self):
        self.audio.set_active(True)
        self.audio.set_state('open_blocked')
        self.speaker.speech_action = lambda *args: (_ for _ in ()).throw(RuntimeError('TTS unavailable'))
        self.audio._deliver_one()
        self.now += WARNING_REPEAT_SECONDS
        self.audio._deliver_one()
        self.assertEqual(self.speaker.messages, ['Door open and blocked.'])
        self.assertEqual(self.speaker.calls, ['open_blocked', 'open_blocked'])
        self.assertEqual(self.audio.status()['speech_error'], 'TTS unavailable')
        self.assertIsNone(self.audio.status()['last_message'])

    def test_closed_voice_replaces_repeating_warning_without_a_closed_tone(self):
        self.audio.set_active(True)
        self.audio.set_state('open_blocked')
        self.audio._deliver_one()
        self.audio.set_state('closed')
        self.audio._deliver_one()
        self.now += 100
        self.assertFalse(self.audio._deliver_one())
        self.assertEqual(self.speaker.calls, ['open_blocked'])
        self.assertEqual(self.speaker.messages, ['Door open and blocked.', 'Door closed.'])
        self.assertEqual(self.audio.status()['last_message'], 'Door closed.')
        self.assertFalse(self.audio.status()['warning_repeating'])

    def test_stale_spoken_status_cancels_before_its_tone_and_latest_state_wins(self):
        self.audio.set_active(True)
        self.audio.set_state('open_clear')
        def speak(state, cancel):
            self.audio.set_state('open_blocked')
            self.assertTrue(cancel.is_set())
            return False
        self.speaker.speech_action = speak
        self.audio._deliver_one()
        self.assertEqual(self.speaker.calls, [])
        self.assertIsNone(self.audio.status()['last_message'])
        self.speaker.speech_action = None
        self.audio._deliver_one()
        self.assertEqual(self.speaker.calls, ['open_blocked'])
        self.assertEqual(self.audio.status()['last_message'], 'Door open and blocked.')

    def test_worker_interrupts_warning_then_plays_happy_without_stale_repeat(self):
        entered, cancelled, happy = threading.Event(), threading.Event(), threading.Event()
        def playback(state, cancel):
            if state == 'open_blocked':
                entered.set()
                if not cancel.wait(2):
                    raise AssertionError('Warning was not cancelled')
                cancelled.set()
                return False
            happy.set()
            return True
        self.speaker.action = playback
        self.audio.close()
        self.audio = DetectionAudio(self.speaker)
        self.audio.set_active(True)
        self.audio.set_state('open_blocked')
        self.assertTrue(entered.wait(2))
        self.audio.set_state('open_clear')
        self.assertTrue(cancelled.wait(1))
        self.assertTrue(happy.wait(1))
        self.audio.close()
        self.assertEqual(self.speaker.calls, ['open_blocked', 'open_clear'])
        self.assertIsNone(self.audio.status()['pending'])

    def test_invalid_values_never_play(self):
        for state in ('', 'CLOSED', 'arbitrary text'):
            with self.assertRaises(ValueError):
                self.audio.set_state(state)
        for method in (self.audio.set_enabled, self.audio.set_active):
            with self.assertRaises(ValueError):
                method(1)
        self.assertEqual(self.speaker.calls, [])

    def test_initial_unknown_speaks_once_without_tones_or_repeats(self):
        self.audio.set_active(True)
        self.audio.set_state('unknown')  # Also works as the first observed state.
        self.assertTrue(self.audio._deliver_one())
        for _ in range(3):
            self.now += 100
            self.audio.set_state('unknown')
            self.assertFalse(self.audio._deliver_one())
            self.assertFalse(self.audio.status()['warning_repeating'])
        self.audio.set_state('open_clear')
        self.audio._deliver_one()
        self.now += 100
        self.assertFalse(self.audio._deliver_one())
        self.assertEqual(self.speaker.calls, ['open_clear'])
        self.assertEqual(self.speaker.messages, [DETECTION_MESSAGES['unknown'], DETECTION_MESSAGES['open_clear']])

    def test_failed_unknown_speech_is_reported_without_tones_or_repeats(self):
        self.audio.set_active(True)
        self.audio.set_state('unknown')
        self.speaker.speech_action = lambda *args: (_ for _ in ()).throw(RuntimeError('Bluetooth disconnected'))
        self.audio._deliver_one()
        self.assertEqual(self.audio.status()['speech_error'], 'Bluetooth disconnected')
        self.assertIsNone(self.audio.status()['next_cue_in_seconds'])
        self.speaker.speech_action = None
        self.now += 100
        self.assertFalse(self.audio._deliver_one())
        self.audio.set_state('closed')
        self.audio._deliver_one()
        self.now += 100
        self.assertFalse(self.audio._deliver_one())
        self.assertFalse(self.audio.status()['warning_repeating'])
        self.assertEqual(self.speaker.calls, [])
        self.assertEqual(self.speaker.messages, [DETECTION_MESSAGES['unknown'], 'Door closed.'])

    def test_unknown_mode_and_mute_cancel_inflight_speech(self):
        self.audio.set_active(True)
        self.audio.set_state('unknown')
        def speech(state, cancel):
            self.audio.set_enabled(False)
            self.assertTrue(cancel.is_set())
            return False
        self.speaker.speech_action = speech
        self.audio._deliver_one()
        self.assertEqual(self.speaker.calls, [])
        self.assertFalse(self.audio.status()['warning_repeating'])
        self.speaker.speech_action = None
        self.audio.set_enabled(True)
        self.audio._deliver_one()
        self.assertEqual(self.speaker.calls, [])
        self.audio.set_active(False)
        self.now += 100
        self.assertFalse(self.audio._deliver_one())


class DetectionWavTests(unittest.TestCase):
    def test_unknown_has_no_tone(self):
        with self.assertRaises(ValueError):
            detection_chime('unknown')
        with self.assertRaises(ValueError):
            SpeakerOutput('garage_speaker').play_detection_cue('unknown', threading.Event())

    def test_warning_has_three_separate_audible_beeps(self):
        with wave.open(BytesIO(detection_chime('open_blocked')), 'rb') as stream:
            rate = stream.getframerate()
            left = array('h', stream.readframes(stream.getnframes()))
        if sys.byteorder != 'little':
            left.byteswap()
        left = left[::2]
        for slot in range(3):
            start = 2.4+slot*.46
            beep = left[round(rate*start):round(rate*(start+.28))]
            gap = left[round(rate*(start+.28)):round(rate*(start+.46))]
            self.assertGreater(max(beep), 7000)
            self.assertFalse(any(gap))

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
