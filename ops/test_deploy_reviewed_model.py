from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from ops.deploy_reviewed_model import assessment_healthy,preservation_checks,replay_passed,settled_inventory,validate_inputs


class DeploymentGateTests(unittest.TestCase):
    def test_status_speech_can_finish_but_stuck_audio_or_other_failures_still_fail(self):
        from copy import deepcopy
        status={'settings':{},'capture':{'running':False,'session_id':'s'},
                'camera':{'connected':True,'error':None,'last_frame_at':datetime.now(timezone.utc).isoformat()},
                'detection':{'operation_mode':'detect','state':'closed','can_close':None,'clearance_evaluated':False,
                             'model':{'available':True,'error':None},'error':None,'audio':{'busy':False,'pending':None}}}
        before={'status':status,'service_enabled':'enabled','service_active':'active','service_pid':'42','release':'r',
                'config':{},'frame_count':1,'session_count':1,'files':{'images/f.jpg':'x'}}
        idle=deepcopy(before);idle['active_model_sha256']='candidate'
        busy=deepcopy(idle);busy['status']['detection']['audio']['busy']=True
        samples=iter([busy,busy,idle]);now=[0.]
        def pause(seconds):now[0]+=seconds
        after,checks,observations=settled_inventory(lambda:deepcopy(next(samples)),before,'candidate',clock=lambda:now[0],pause=pause)
        self.assertTrue(all(checks.values()));self.assertEqual(len(observations),3)
        self.assertFalse(after['status']['detection']['audio']['busy'])
        _,checks,observations=settled_inventory(lambda:deepcopy(busy),before,'candidate',timeout=1.,clock=lambda:now[0],pause=pause)
        self.assertFalse(checks['closed_music_silent']);self.assertEqual(len(observations),2)
        changed=deepcopy(busy);changed['status']['settings']={'changed':True}
        _,checks,observations=settled_inventory(lambda:changed,before,'candidate',clock=lambda:now[0],pause=pause)
        self.assertFalse(checks['settings_preserved']);self.assertEqual(len(observations),1)

    def test_existing_door_abstention_cannot_hide_new_or_clearance_failures(self):
        from ops.replay_composite_candidate import unchanged_unconfirmed_door
        row={'state':'unknown','can_close':None,'door_state':'unknown','pipeline_stage':'door_position',
             'clearance_evaluated':False,'error':'Door position could not be confirmed.'}
        self.assertTrue(unchanged_unconfirmed_door(row,row))
        for changed in ({'state':'open_clear','can_close':True},{'state':'closed'},{'door_state':'open'},
                        {'pipeline_stage':'clearance','clearance_evaluated':True},{'error':'Inference failed.'}):
            self.assertFalse(unchanged_unconfirmed_door({**row,**changed},row))
            self.assertFalse(unchanged_unconfirmed_door(row,{**row,**changed}))

    def test_valid_abstention_is_healthy_without_granting_permission(self):
        from copy import deepcopy
        status={'detection':{'state':'unknown','can_close':None,'door_state':'unknown',
            'pipeline_stage':'door_position','clearance_evaluated':False,
            'error':'Door position could not be confirmed.',
            'model':{'available':True,'error':None}}}
        self.assertTrue(assessment_healthy(status))
        for change in ({'can_close':True}, {'error':'Inference failed.'},
                       {'model':{'available':False,'error':'Missing model'}},
                       {'door_state':'closed'}, {'clearance_evaluated':True}):
            altered=deepcopy(status);altered['detection'].update(change)
            self.assertFalse(assessment_healthy(altered),change)

    def test_failed_or_unrelated_audit_cannot_authorize_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);model=root/'model.json';model.write_text('{"model_id":"candidate"}')
            image=root/'frame.jpg';image.write_bytes(b'image')
            manifest=root/'manifest.json';manifest.write_text(json.dumps({'cases':[{'id':'1','path':str(image),
                'image_sha256':hashlib.sha256(image.read_bytes()).hexdigest(),'expected':'closed','desktop_state':'closed','desktop_score':None}]}))
            audit=root/'audit.json'
            audit.write_text(json.dumps({'all_checks_passed':False,'candidate_sha256':hashlib.sha256(model.read_bytes()).hexdigest()}))
            with self.assertRaisesRegex(ValueError,'did not pass'):validate_inputs(model,audit,manifest)
            audit.write_text(json.dumps({'all_checks_passed':True,'candidate_sha256':'0'*64}))
            with self.assertRaisesRegex(ValueError,'checksum'):validate_inputs(model,audit,manifest)
            audit.write_text(json.dumps({'all_checks_passed':True,'candidate_sha256':hashlib.sha256(model.read_bytes()).hexdigest()}))
            validate_inputs(model,audit,manifest)
            image.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'image checksum'):validate_inputs(model,audit,manifest)

    def test_pi_replay_must_match_hash_count_policy_and_scores(self):
        report=dict(all_checks_passed=True,hardware_actions=False,model_sha256='candidate',count=2,
                    desktop_policy_matches=2,maximum_score_difference=0.)
        self.assertTrue(replay_passed(report,'candidate',2))
        for changed in (dict(desktop_policy_matches=1),dict(model_sha256='old'),dict(count=1),
                        dict(maximum_score_difference=.1),dict(hardware_actions=True)):
            self.assertFalse(replay_passed(dict(report,**changed),'candidate',2))

    def test_fp32_tolerance_requires_exact_decisions_and_stays_bounded(self):
        report=dict(all_checks_passed=True,hardware_actions=False,model_sha256='candidate',count=2,
                    desktop_policy_matches=2,maximum_score_difference=5e-9)
        self.assertFalse(replay_passed(report,'candidate',2))
        self.assertTrue(replay_passed(report,'candidate',2,1e-8))
        self.assertFalse(replay_passed(dict(report,desktop_policy_matches=1),'candidate',2,1e-8))
        for tolerance in (True, 1e-10, 1e-5, float('nan'), float('inf')):
            self.assertFalse(replay_passed(report,'candidate',2,tolerance))

    def test_model_swap_cannot_hide_settings_image_or_service_changes(self):
        status={'settings':{'rotation_degrees':90},'capture':{'running':False,'session_id':'session'},
            'camera':{'connected':True,'error':None,'last_frame_at':datetime.now(timezone.utc).isoformat()},
            'detection':{'operation_mode':'detect','state':'closed','can_close':None,'clearance_evaluated':False,
                         'model':{'available':True,'error':None},'error':None,'audio':{'pending':None,'busy':False}}}
        before={'status':status,'service_enabled':'enabled','service_active':'active','service_pid':'42','release':'release',
                'config':{'settings':'same'},'frame_count':2,'session_count':1,'files':{'images/frame.jpg':'original'}}
        after=dict(before,active_model_sha256='candidate')
        self.assertTrue(all(preservation_checks(before,after,'candidate').values()))
        changed=dict(after,files={'images/frame.jpg':'changed'},service_pid='43')
        checks=preservation_checks(before,changed,'candidate')
        self.assertFalse(checks['original_images_preserved']);self.assertFalse(checks['service_unchanged'])

    def test_user_can_move_door_and_transport_delay_does_not_age_remote_frame(self):
        from copy import deepcopy
        status={'settings':{},'capture':{'running':False,'session_id':'s'},
            'camera':{'connected':True,'error':None,'last_frame_at':'2026-11-01T20:00:00+00:00'},
            'detection':{'operation_mode':'detect','state':'closed','can_close':None,'clearance_evaluated':False,
                         'model':{'available':True,'error':None},'error':None,'audio':{'pending':None,'busy':False}}}
        before={'status':status,'service_enabled':'enabled','service_active':'active','service_pid':'42','release':'r',
                'config':{},'frame_count':1,'session_count':1,'files':{'images/f.jpg':'x'}}
        after=deepcopy(before);after.update(active_model_sha256='candidate',checked_at='2026-11-01T20:00:01+00:00')
        after['status']['detection'].update(state='open_blocked',can_close=False,clearance_evaluated=True)
        self.assertTrue(all(preservation_checks(before,after,'candidate').values()))


if __name__ == '__main__':unittest.main()
