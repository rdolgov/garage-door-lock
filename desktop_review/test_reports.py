import json
import hashlib
from pathlib import Path
import tempfile
import unittest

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


if __name__=='__main__': unittest.main()
