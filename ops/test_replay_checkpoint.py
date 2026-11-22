from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from ops.deploy_reviewed_model import PREVIEW_REQUIRED, validated_replay_checkpoint


class ReplayCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.digest = 'a'*64
        self.path = self.root/'report.json'
        self.folder = self.root/('deployment-'+self.digest[:16])
        self.folder.mkdir()
        self.before = {'release': '/immutable/release', 'active_model_sha256': 'b'*64,
                       'host': '192.168.1.47', 'username': 'robot',
                       'config': {'capture': 'motion'},
                       'status': {'settings': {'rotation_degrees': 90},
                                  'detection': {'operation_mode': 'detect'}}}
        self.manifest = {'cases': [
            {'id': 'clear', 'image_sha256': 'c'*64, 'expected': 'open_clear',
             'desktop_state': 'open_clear', 'desktop_score': .05},
            {'id': 'blocked', 'image_sha256': 'd'*64, 'expected': 'open_blocked',
             'desktop_state': 'open_blocked', 'desktop_score': .9}]}
        rows = [dict(r, state=r['desktop_state'], matches_desktop_policy=True,
                     can_close=r['desktop_state'] == 'open_clear',
                     blocked_score=r['desktop_score'], score_difference=0., path='/old/'+r['id'])
                for r in self.manifest['cases']]
        self.replay = {'all_checks_passed': True, 'hardware_actions': False,
                       'model_sha256': self.digest, 'count': 2, 'desktop_policy_matches': 2,
                       'maximum_score_difference': 0., 'fresh_observations_per_case': 3,
                       'checks': {'all_obstacles_warned': True}, 'results': rows}
        self.thermal = {'all_checks_passed': True, 'events': []}
        self.checkpoint = {'candidate_sha256': self.digest, 'rolled_back': True,
                           'hardware_actions': False, 'service_restart': False,
                           'error': 'The installed model did not produce three consecutive fresh, healthy assessments.',
                           'rollback_model_sha256': self.before['active_model_sha256']}

    def save(self):
        self.checkpoint['pi_replay'] = {k:v for k,v in self.replay.items() if k != 'results'}
        self.checkpoint['thermal_replay'] = self.thermal
        for path, value in [(self.path, self.checkpoint), (self.folder/'baseline.json', self.before),
                            (self.folder/'pi-replay.json', self.replay),
                            (self.folder/'thermal-replay.json', self.thermal)]:
            path.write_text(json.dumps(value))

    def validate(self, before=None, manifest=None):
        return validated_replay_checkpoint(self.path, self.digest,
                                           manifest or self.manifest, before or self.before, 1e-8)

    def test_complete_evidence_reuses_inference_but_never_live_gates(self):
        self.save()
        replay, thermal, proof = self.validate()
        self.assertEqual(replay, self.replay)
        self.assertTrue(thermal['all_checks_passed'])
        self.assertFalse(proof['additional_inference_run'])
        self.assertFalse(proof['live_and_preservation_gates_reused'])
        self.assertEqual(len(proof['replay_sha256']), 64)

    def test_new_baseline_release_settings_or_mode_requires_new_replay(self):
        self.save()
        variants = [deepcopy(self.before) for _ in range(5)]
        variants[0]['release'] = '/different-release'
        variants[1]['active_model_sha256'] = 'e'*64
        variants[2]['status']['settings']['rotation_degrees'] = 0
        variants[3]['status']['detection']['operation_mode'] = 'collect'
        variants[4]['config']['capture'] = 'interval'
        for value in variants:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.validate(before=value)

    def test_new_image_labels_or_desktop_result_cannot_reuse_old_evidence(self):
        self.save()
        for field, value in [('image_sha256', 'e'*64), ('expected', 'open_blocked'),
                              ('desktop_state', 'open_blocked'), ('desktop_score', .99)]:
            manifest = deepcopy(self.manifest)
            manifest['cases'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate(manifest=manifest)

    def test_a_different_device_cannot_inherit_the_original_device_replay(self):
        self.save()
        changed = deepcopy(self.before)
        changed['host'] = '192.168.1.61'
        with self.assertRaisesRegex(ValueError, 'original verified Pi 3'):
            self.validate(before=changed)
        self.before['ssh_host_key_sha256'] = 'e'*64
        self.save()
        changed = deepcopy(self.before)
        changed['ssh_host_key_sha256'] = 'f'*64
        with self.assertRaisesRegex(ValueError, 'SSH host identity'):
            self.validate(before=changed)

    def test_missing_duplicate_or_changed_result_is_rejected(self):
        original = deepcopy(self.replay)
        for change in ('missing', 'duplicate', 'state', 'permission', 'score'):
            self.replay = deepcopy(original)
            if change == 'missing': self.replay['results'].pop()
            if change == 'duplicate': self.replay['results'][1] = deepcopy(self.replay['results'][0])
            if change == 'state': self.replay['results'][1]['state'] = 'open_clear'
            if change == 'permission': self.replay['results'][1]['can_close'] = True
            if change == 'score': self.replay['results'][1]['blocked_score'] = .1
            self.save()
            with self.subTest(change=change), self.assertRaises(ValueError): self.validate()

    def test_partial_replay_or_failed_guard_never_qualifies(self):
        self.replay['fresh_observations_per_case'] = 2
        self.save()
        with self.assertRaises(ValueError): self.validate()
        self.replay['fresh_observations_per_case'] = 3
        self.thermal['all_checks_passed'] = False
        self.save()
        with self.assertRaises(ValueError): self.validate()

    def test_unconfirmed_rollback_or_other_failure_cannot_resume(self):
        for key, value in [('rolled_back', False), ('candidate_sha256', 'e'*64),
                           ('rollback_model_sha256', 'e'*64), ('error', 'Model accuracy failed')]:
            original = deepcopy(self.checkpoint)
            self.checkpoint[key] = value
            self.save()
            with self.subTest(key=key), self.assertRaises(ValueError): self.validate()
            self.checkpoint = original

    def test_preview_block_can_reuse_verified_pi4_replay(self):
        self.before.update(host='192.168.1.61', username='rd', ssh_host_key_sha256='f'*64)
        self.checkpoint.update(error=PREVIEW_REQUIRED, rolled_back=False, installed=False,
                               all_checks_passed=False)
        self.checkpoint.pop('rollback_model_sha256')
        self.save()
        with self.assertRaises(ValueError):
            self.validate()
        replay, _, evidence = validated_replay_checkpoint(
            self.path, self.digest, self.manifest, self.before, 1e-8, allow_preview=True)
        self.assertEqual(self.replay, replay)
        self.assertFalse(evidence['live_and_preservation_gates_reused'])
        self.before.pop('ssh_host_key_sha256')
        self.save()
        with self.assertRaisesRegex(ValueError, 'host fingerprint'):
            validated_replay_checkpoint(
                self.path, self.digest, self.manifest, self.before, 1e-8, allow_preview=True)


if __name__ == '__main__':
    unittest.main()
