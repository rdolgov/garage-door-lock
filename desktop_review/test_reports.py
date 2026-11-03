import json
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from desktop_review.reports import get_case_image, get_model, list_models


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.folder = self.root/'data/models/clear-scene-v2'
        self.folder.mkdir(parents=True)
        (self.folder/'clear-scene-model.json').write_text(json.dumps({
            'model_id':'fixture','feature_schema':'test','trained_at':'2026-11-02',
            'weights':[1234567.1234], 'references':[[8765432.1234]],
            'thresholds':{'clear_min':.1}, 'training':{'fit_clear':14}}))
    def tearDown(self): self.temp.cleanup()

    def test_report_does_not_publish_weight_or_reference_arrays(self):
        model=get_model(self.root,'clear-scene-v2')
        self.assertNotIn('1234567.1234',json.dumps(model))
        self.assertNotIn('8765432.1234',json.dumps(model))
        self.assertEqual(model['training']['fit_clear'],14)
        self.assertEqual(len(list_models(self.root)['items']),1)

    def test_cnn_reports_hide_embedded_runtime_model_bytes(self):
        (self.folder/'report.json').write_text(json.dumps({'training':{
            'architecture':'MobileNetV3-Small',
            'encoder':{'onnx_base64':'private-model-bytes','onnx_sha256':'public-digest',
                       'trees':[{'weights':[1234567.1234]}]}}}))
        detail=get_model(self.root,'clear-scene-v2')
        serialized=json.dumps(detail)
        self.assertNotIn('private-model-bytes',serialized)
        self.assertNotIn('1234567.1234',serialized)
        self.assertEqual(detail['training']['encoder']['onnx_sha256'],'public-digest')

    def test_model_index_skips_case_processing_without_poisoning_detail_cache(self):
        (self.folder/'report.json').write_text(json.dumps({'evaluations':{'sample':{
            'predictions':[{'id':'case','expected':'open_clear','state':'open_clear'}]}}}))
        with patch('desktop_review.reports._lookups',side_effect=AssertionError('Model cards must not load image cases')):
            card=list_models(self.root)['items'][0]
        self.assertEqual(card['model_id'],'fixture')
        detail=get_model(self.root,'clear-scene-v2')
        self.assertEqual(len(detail['evaluations'][0]['cases']),1)

    def test_path_traversal_and_external_case_images_are_not_served(self):
        for name in ('../clear-scene-v2','clear-scene-v2/../../','C:/Windows','bad%2fname'):
            self.assertIsNone(get_model(self.root,name))
        outside=self.root/'secret.jpg'; outside.write_bytes(b'secret')
        (self.folder/'report.json').write_text(json.dumps({'evaluations':{'sample':{
            'predictions':[{'id':'outside','path':str(outside),'expected':'blocked','state':'clear'}]}}}))
        model=get_model(self.root,'clear-scene-v2'); evaluation=model['evaluations'][0]
        self.assertIsNone(evaluation['cases'][0]['image_url'])
        self.assertEqual(evaluation['cases'][0]['result'],'FALSE_CLEAR')
        self.assertIsNone(get_case_image(self.root,'clear-scene-v2',evaluation['id'],0))

    def test_allowed_case_can_be_inspected_without_changing_frozen_source(self):
        image=self.root/'data/recordings/batch/images/frame.jpg'; image.parent.mkdir(parents=True);image.write_bytes(b'jpeg-fixture')
        report={'evaluations':{'sample':{'clear_count':1,'clear_accepted':1,'predictions':[
            {'id':'case','path':str(image),'expected':'clear','state':'clear'}]}}}
        file=self.folder/'report.json'; original=json.dumps(report);file.write_text(original)
        detail=get_model(self.root,'clear-scene-v2'); evaluation=detail['evaluations'][0]
        self.assertEqual(get_case_image(self.root,'clear-scene-v2',evaluation['id'],0),image.resolve())
        self.assertEqual(evaluation['cases'][0]['result'],'matched_expected')
        self.assertIsNone(evaluation['cases'][0]['image_id'])
        self.assertEqual(file.read_text(),original)
        self.assertIsNone(get_case_image(self.root,'clear-scene-v2',evaluation['id'],-1))

    def test_only_indexed_images_link_to_annotation_editor(self):
        image=self.root/'data/audit/development/synthetic.jpg'
        image.parent.mkdir(parents=True); image.write_bytes(b'synthetic-fixture')
        recorded=self.root/'data/recordings/batch/images/frame.jpg'
        recorded.parent.mkdir(parents=True); recorded.write_bytes(b'recorded-fixture')
        recorded_id=hashlib.sha256(recorded.read_bytes()).hexdigest()
        copied=self.root/'data/desktop-review/images'/f'{recorded_id}.jpg'
        copied.parent.mkdir(parents=True); copied.write_bytes(recorded.read_bytes())
        (self.folder/'report.json').write_text(json.dumps({'evaluations':{'sample':{
            'predictions':[{'path':str(image),'synthetic':True}, {'path':str(recorded)}]}}}))
        cases=get_model(self.root,'clear-scene-v2')['evaluations'][0]['cases']
        self.assertIsNone(cases[0]['image_id'])
        self.assertIsNotNone(cases[0]['image_url'])
        self.assertEqual(cases[1]['image_id'],recorded_id)

    def test_verified_deployment_updates_selected_models_without_restart(self):
        folder=self.root/'data/models/door-first-v8';folder.mkdir()
        (folder/'active.json').write_text(json.dumps({'model_id':'new-cascade'}))
        self.assertEqual(get_model(self.root,'door-first-v8')['status'],'superseded')
        deployment=self.root/'data/models/deployment.json'
        deployment.write_text(json.dumps({'all_checks_passed':True,'model_folder':'door-first-v8',
            'component_folders':['clear-scene-v2'],'checked_at':'2026-11-02T01:00:00Z'}))
        self.assertEqual(list_models(self.root)['active_model_id'],'door-first-v8')
        self.assertEqual(get_model(self.root,'door-first-v8')['status'],'selected')
        self.assertEqual(get_model(self.root,'clear-scene-v2')['status'],'selected_component')

    def test_full_reviewed_replay_and_canonical_case_images_are_available(self):
        image_id='a'*64
        image=self.root/'data/desktop-review/images'/f'{image_id}.jpg'
        image.parent.mkdir(parents=True);image.write_bytes(b'indexed-frame')
        other=image.parent/'private.jpg';other.write_bytes(b'not-an-indexed-id')
        predictions=[{'id':str(i),'path':str(image),'expected':'closed','state':'closed'} for i in range(329)]
        predictions.append({'id':'noncanonical','path':str(other)})
        (self.folder/'report.json').write_text(json.dumps({'evaluations':{'replay':{'predictions':predictions}}}))
        evaluation=get_model(self.root,'clear-scene-v2')['evaluations'][0]
        self.assertEqual(len(evaluation['cases']),330)
        self.assertEqual(get_case_image(self.root,'clear-scene-v2',evaluation['id'],328),image.resolve())
        self.assertIsNone(get_case_image(self.root,'clear-scene-v2',evaluation['id'],329))

    def test_reviewed_audit_retains_evidence_scope_and_false_warning_count(self):
        (self.folder/'report.json').write_text(json.dumps({'evaluations':{'recorded_replay':{
            'kind':'in_sample','scope':'All frames were fitted; reused data.',
            'metrics':{'clear_count':16,'clear_accepted':9,'clear_false_warning':7}}}}))
        evaluation=get_model(self.root,'clear-scene-v2')['evaluations'][0]
        self.assertEqual(evaluation['kind'],'in_sample')
        self.assertIn('fitted',evaluation['scope'])
        self.assertIn({'label':'Clear-scene warnings','value':'7 / 16','description':''},evaluation['metrics'])

    def test_verified_pi_benchmark_is_labeled_as_reused_data(self):
        (self.folder/'report.json').write_text(json.dumps({'deployment':{'all_checks_passed':True,
            'pi_replay':{'desktop_policy_matches':329,'count':329,'maximum_score_difference':0.,
                         'median_ms_by_expected_state':{'closed':44.65}},
            'live_checks':{'service_unchanged':True}}}))
        evaluation=get_model(self.root,'clear-scene-v2')['evaluations'][0]
        self.assertEqual(evaluation['kind'],'benchmark')
        self.assertIn('reused',evaluation['scope'])
        self.assertEqual(evaluation['metrics'][0]['value'],'329 / 329')

    def test_night_replay_exposes_closed_and_actual_unknown_counts(self):
        (self.folder/'report.json').write_text(json.dumps({'evaluations':{'night':{'metrics':{
            'count':20,'closed_count':4,'closed_correct':4,
            'confusion':{'closed':{'closed':4},'open_clear':{'open_clear':12},
                         'open_blocked':{'open_blocked':2},'unknown':{'unknown':2}}}}}}))
        metrics=get_model(self.root,'clear-scene-v2')['evaluations'][0]['metrics']
        self.assertEqual(next(m['value'] for m in metrics if m['label']=='Closed scenes recognized'),'4 / 4')
        self.assertEqual(next(m['value'] for m in metrics if m['label']=='Unknown results'),'2 / 20')

    def test_temporal_results_show_flicker_and_closing_permissions(self):
        (self.folder/'report.json').write_text(json.dumps({'evaluations':{'sequence':{'metrics':{
            'static_frames':16,'static_false_warnings':0,'after_warmup_frames':14,'stable_clear_after_warmup':14,
            'state_changes_after_warmup':0,'closing_frames':8,'closing_clear_permissions':0}}}}))
        metrics={m['label']:m['value'] for m in get_model(self.root,'clear-scene-v2')['evaluations'][0]['metrics']}
        self.assertEqual(metrics['State changes after confirmation'],'0')
        self.assertEqual(metrics['Clear frames after confirmation'],'14 / 14')
        self.assertEqual(metrics['Closing frames wrongly clear'],'0 / 8')

    def test_flat_experiment_confusion_retains_actual_unknown_count(self):
        (self.folder/'report.json').write_text(json.dumps({'evaluations':{'experiment':{'metrics':{
            'count':6,'confusion':{'closed -> closed':1,'open_blocked -> unknown':2,'unknown -> unknown':3}}}}}))
        metrics=get_model(self.root,'clear-scene-v2')['evaluations'][0]['metrics']
        self.assertEqual(next(m['value'] for m in metrics if m['label']=='Unknown results'),'5 / 6')

    def test_feature_cache_is_not_listed_as_a_trained_model(self):
        cache=self.root/'data/models/features-only';cache.mkdir()
        (cache/'feature-cache-report.json').write_text(json.dumps({'training':{'real_rows':110}}))
        self.assertNotIn('features-only',[item['id'] for item in list_models(self.root)['items']])

    def test_experiment_ledger_is_easy_to_find_after_selected_artifacts(self):
        ledger=self.root/'data/models/gpu-v27-comparison';ledger.mkdir()
        (ledger/'training-report.json').write_text(json.dumps({'model_id':'ledger','trained_at':'2026-11-03'}))
        archived=self.root/'data/models/aaa-old-run';archived.mkdir()
        (archived/'model.json').write_text(json.dumps({'model_id':'old'}))
        (self.root/'data/models/deployment.json').write_text(json.dumps({'all_checks_passed':True,'model_folder':'clear-scene-v2'}))
        ids=[row['id'] for row in list_models(self.root)['items']]
        self.assertEqual(ids[:2],['clear-scene-v2','gpu-v27-comparison'])

    def test_previous_deployment_is_superseded_but_retained_component_stays_selected(self):
        for name in ['door-first-mobilenet-v26','next-release']:
            folder=self.root/'data/models'/name;folder.mkdir()
            (folder/'active.json').write_text(json.dumps({'model_id':name}))
        (self.root/'data/models/deployment.json').write_text(json.dumps({'all_checks_passed':True,
            'model_folder':'next-release','component_folders':['clear-scene-v2'],
            'previous_model_folder':'door-first-mobilenet-v26','previous_component_folders':['clear-scene-v2']}))
        self.assertEqual(get_model(self.root,'door-first-mobilenet-v26')['status'],'superseded')
        self.assertEqual(get_model(self.root,'clear-scene-v2')['status'],'selected_component')


if __name__=='__main__': unittest.main()
