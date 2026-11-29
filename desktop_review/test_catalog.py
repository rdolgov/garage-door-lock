from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import threading
import unittest

from PIL import Image

from desktop_review.catalog import Catalog, RevisionConflict


def jpeg(color):
    stream = BytesIO(); Image.new('RGB',(640,480),color).save(stream,'JPEG')
    return stream.getvalue()


class Fixture:
    def __init__(self,root):
        self.root = Path(root)
        self.first = self.root/'data/recordings/a/images/20260101T010101_000001Z_deadbeef.jpg'
        self.first.parent.mkdir(parents=True)
        self.first.write_bytes(jpeg('gray'))
        self.second = self.first.with_name('20260101T010102_000001Z_feedbeef.jpg')
        self.second.write_bytes(jpeg('blue'))
        duplicate = self.root/'data/recordings/b/images'/self.first.name
        duplicate.parent.mkdir(parents=True); duplicate.write_bytes(self.first.read_bytes())
        thumbs = self.root/'data/recordings/a/thumbs'; thumbs.mkdir()
        (thumbs/'ignored.jpg').write_bytes(jpeg('red'))
        (self.first.parent.parent/'contact.jpg').write_bytes(jpeg('red'))
        self.gold = self.root/'data/audit/manual-labels.json'; self.gold.parent.mkdir()
        self.gold.write_text(json.dumps({'items':[{'id':'gold1','path':str(self.first),'filename':self.first.name,
                                                  'label':'closed','expected_state':'closed','confidence':'high',
                                                  'evaluation_tier':'strict','event_id':'closed-event','reason':'Visually closed.'}]}))
        self.prediction = self.root/'data/models/model/predictions.json'; self.prediction.parent.mkdir(parents=True)
        self.prediction.write_text(json.dumps({'items':[{'path':str(self.second),'label':'clear','expected_state':'open_clear'}]}))


def review_payload(revision=0,**changes):
    return dict(door_state='open',clearance='clear',review_status='reviewed',notes='User checked the doorway.',
                expected_revision=revision,**changes)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(); self.fixture=Fixture(self.directory.name)
        self.catalog=Catalog(self.directory.name); self.index=self.catalog.reindex()
        self.image_id=hashlib.sha256(self.fixture.first.read_bytes()).hexdigest()
        self.second_id=hashlib.sha256(self.fixture.second.read_bytes()).hexdigest()

    def tearDown(self):
        self.catalog.close(); self.directory.cleanup()

    def test_content_dedup_only_full_images_and_closed_is_not_clear(self):
        self.assertEqual(self.index['added'],2); self.assertEqual(self.index['deduplicated'],1)
        self.assertEqual(self.catalog.summary()['total_images'],2)
        record=self.catalog.get_image(self.image_id)
        self.assertEqual(record['source_count'],2)
        self.assertEqual(record['door_state'],'closed'); self.assertEqual(record['clearance'],'not_applicable')
        self.assertEqual(record['reviewed_by'],'assistant')
        self.assertEqual(self.catalog.get_image(self.second_id)['review_status'],'unreviewed')
        self.assertEqual(self.catalog.media_path(self.image_id).read_bytes(),self.fixture.first.read_bytes())

    def test_category_moves_after_correction_and_restoration(self):
        self.assertEqual(self.catalog.list_images(category='closed')['total'],1)
        self.catalog.review(self.image_id,review_payload())
        self.assertEqual(self.catalog.list_images(category='closed')['total'],0)
        self.assertEqual(self.catalog.summary()['categories']['open_clear'],1)
        self.catalog.review(self.image_id,{**review_payload(1),'door_state':'closed','clearance':'not_applicable'})
        self.assertEqual(self.catalog.list_images(category='closed')['total'],1)
        self.assertEqual(self.catalog.summary()['categories']['open_clear'],0)
        with self.assertRaises(ValueError):self.catalog.list_images(category='anything')

    def test_audit_flag_preserves_human_label_and_can_be_resolved_or_restored(self):
        saved = self.catalog.review(self.image_id, review_payload())
        flag = {**saved, 'reason':'Confirm that the leading panel is fully raised.'}
        self.assertEqual(self.catalog.flag_audit([flag]), {'flagged':[self.image_id], 'stale':[]})
        current = self.catalog.get_image(self.image_id)
        for field in ('door_state','clearance','notes','revision','reviewed_by'):
            self.assertEqual(current[field],saved[field])
        self.assertEqual(current['review_status'],'needs_review')
        self.assertEqual(current['audit_reason'],flag['reason'])
        self.assertEqual(self.catalog.summary()['categories']['audit_flags'],1)
        self.assertNotIn(self.image_id.encode(),self.catalog.export(reviewed_only=True))
        checked = self.catalog.review(self.image_id,review_payload(1))
        self.assertIsNone(checked['audit_reason'])
        self.assertEqual(self.catalog.list_images(category='audit_flags')['total'],0)
        self.assertEqual(self.catalog.flag_audit([flag]),{'flagged':[],'stale':[self.image_id]})
        restored = self.catalog.review(self.image_id,{**review_payload(2),'review_status':'needs_review'})
        self.assertEqual(restored['audit_reason'],flag['reason'])

    def test_newest_captured_images_first_with_added_time_fallback_and_pagination(self):
        self.assertEqual([r['id'] for r in self.catalog.list_images()['items']],
                         [self.second_id,self.image_id])
        snapshot=self.fixture.root/'review/reported-failure/latest.jpg'
        snapshot.parent.mkdir(parents=True);snapshot.write_bytes(jpeg('purple'))
        latest_id=hashlib.sha256(snapshot.read_bytes()).hexdigest()
        self.catalog.reindex()
        self.assertEqual([r['id'] for r in self.catalog.list_images(limit=2)['items']],
                         [latest_id,self.second_id])
        self.assertEqual(self.catalog.list_images(limit=1,offset=2)['items'][0]['id'],self.image_id)

    def test_user_overlay_persistence_seed_reason_history_and_conflict(self):
        gold=self.fixture.gold.read_bytes(); predictions=self.fixture.prediction.read_bytes()
        saved=self.catalog.review(self.image_id,review_payload(event_id='user-event'))
        self.assertEqual(saved['revision'],1); self.assertEqual(saved['reviewed_by'],'user')
        self.assertEqual(saved['imported_label']['door_state'],'closed')
        self.assertEqual(saved['assistant_reason'],'Visually closed.')
        self.assertEqual(saved['history'][0]['actor'],'user')
        with self.assertRaises(RevisionConflict) as conflict:
            self.catalog.review(self.image_id,review_payload())
        self.assertEqual(conflict.exception.current['revision'],1)
        self.catalog.reindex(); self.catalog.close(); self.catalog=Catalog(self.directory.name)
        self.assertEqual(self.catalog.get_image(self.image_id)['event_id'],'user-event')
        self.assertEqual(self.fixture.gold.read_bytes(),gold)
        self.assertEqual(self.fixture.prediction.read_bytes(),predictions)

    def test_explicit_visual_annotation_corrects_derived_door_and_cannot_overwrite_user(self):
        annotation=self.catalog.data_dir/'assistant-annotations.json'
        annotation.write_text(json.dumps({'items':[{'image_sha256':self.image_id,'door_state':'open',
                    'clearance':'uncertain','confidence':'high','needs_user_review':True,'reason':'Door visibly open; depth ambiguous.'}]}))
        self.catalog.reindex()
        result=self.catalog.get_image(self.image_id)
        self.assertEqual(result['door_state'],'open'); self.assertEqual(result['clearance'],'uncertain')
        self.assertEqual(result['review_status'],'needs_review'); self.assertTrue(result['has_conflicts'])
        self.catalog.review(self.image_id,review_payload())
        self.catalog.reindex()
        self.assertEqual(self.catalog.get_image(self.image_id)['clearance'],'clear')
        self.assertEqual(self.catalog.get_image(self.image_id)['reviewed_by'],'user')

    def test_invalid_closed_clear_and_revision_types_do_not_mutate(self):
        for payload in [dict(review_payload(),door_state='closed'),dict(review_payload(),expected_revision=True),
                        dict(review_payload(),door_state='unknown'),dict(review_payload(),notes=42)]:
            with self.assertRaises(ValueError):
                self.catalog.review(self.image_id,payload)
        self.assertEqual(self.catalog.get_image(self.image_id)['revision'],0)

    def test_concurrent_database_connections_have_one_winner(self):
        other=Catalog(self.directory.name); barrier=threading.Barrier(2)
        def save(catalog):
            barrier.wait()
            try:
                return catalog.review(self.image_id,review_payload())['revision']
            except RevisionConflict:
                return 'conflict'
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(save,[self.catalog,other]))
            self.assertCountEqual(results,[1,'conflict'])
            self.assertEqual(len(self.catalog.get_image(self.image_id)['history']),1)
        finally:
            other.close()

    def test_filters_events_export_and_thumbnail_are_bounded(self):
        self.catalog.review(self.image_id,review_payload(event_id='new-event'))
        page=self.catalog.list_images(door_state='open',clearance='clear',q='User checked')
        self.assertEqual(page['total'],1)
        self.assertEqual({r['event_id']:r['count'] for r in self.catalog.summary()['events']},{'new-event':1,'unassigned':1})
        exported=[json.loads(line) for line in self.catalog.export().decode().splitlines()]
        self.assertEqual(len(exported),1); self.assertEqual(exported[0]['reviewed_by'],'user')
        self.assertTrue(exported[0]['annotation_provenance']); self.assertTrue(exported[0]['source_paths'])
        rows=list(csv.DictReader(StringIO(self.catalog.export(format='csv').decode('utf-8-sig'))))
        self.assertEqual(rows[0]['clearance'],'clear')
        with Image.open(self.catalog.media_path(self.image_id,thumbnail=True)) as image:
            self.assertLessEqual(max(image.size),320)
        self.assertIsNone(self.catalog.media_path('../secret'))


if __name__=='__main__':
    unittest.main()
