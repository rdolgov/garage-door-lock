from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from desktop_review.training_queue import TrainingQueue, schedule_status, AUTOMATION_ID


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.queue=TrainingQueue(self.temp.name,automation_dir=Path(self.temp.name)/'automations')

    def tearDown(self):
        self.queue.close();self.temp.cleanup()

    def test_dedupe_persistence_lease_and_cancel_races(self):
        job=self.queue.enqueue({'kind':'retrain'})
        self.assertEqual(job,self.queue.enqueue({'kind':'retrain'}))
        other=TrainingQueue(self.temp.name)
        try:
            with ThreadPoolExecutor(2) as pool:claims=list(pool.map(lambda q:q.claim(),[self.queue,other]))
            self.assertEqual(sum(c is not None for c in claims),1)
            claimed=next(c for c in claims if c)
            self.assertEqual(other.current()['lease'],claimed['lease'])
            self.assertNotIn('lease',self.queue.status()['jobs'][0])
            with self.assertRaises(RuntimeError):self.queue.cancel(job['id'])
            with self.assertRaises(RuntimeError):self.queue.update(job['id'],'wrong',status='completed')
            waiting=other.enqueue({'kind':'retrain'})
            self.assertNotEqual(waiting['id'],job['id']);self.assertIsNone(other.claim())
            self.queue.update(job['id'],claimed['lease'],status='completed',message='Kept current model; no candidate qualified.')
            self.assertEqual(other.claim()['id'],waiting['id'])
        finally:other.close()

    def test_schedule_supersedes_and_validates_no_commands(self):
        first=self.queue.enqueue({'kind':'schedule','time':'01:30','enabled':True})
        self.queue.enqueue({'kind':'schedule','time':'03:15','enabled':False})
        self.assertEqual(next(j for j in self.queue.status()['jobs'] if j['id']==first['id'])['status'],'superseded')
        for payload in ({'kind':'retrain','command':'anything'}, {'kind':'schedule','time':'24:00','enabled':True},
                        {'kind':'schedule','time':'02:00','enabled':'true'}, {'kind':'shell'}):
            with self.assertRaises(ValueError):self.queue.enqueue(payload)
        claimed=self.queue.claim();self.assertEqual(claimed['payload']['time'],'03:15')

    def test_cancel_persists_and_schedule_reads_actual_configuration(self):
        job=self.queue.enqueue({'kind':'retrain'});self.queue.cancel(job['id']);self.assertIsNone(self.queue.claim())
        folder=Path(self.temp.name)/'automations'/AUTOMATION_ID;folder.mkdir(parents=True)
        (folder/'automation.toml').write_text('rrule="FREQ=DAILY;BYHOUR=2;BYMINUTE=15"\nstatus="ACTIVE"',encoding='utf-8')
        schedule=self.queue.status()['schedule'];self.assertTrue(schedule['enabled']);self.assertEqual(schedule['time'],'02:15')
        self.assertTrue(self.queue.status()['last_checked'])


if __name__=='__main__':unittest.main()
