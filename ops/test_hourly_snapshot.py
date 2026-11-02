from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest

from ops.hourly_snapshot import capture_hour


class HourlyCaptureTests(unittest.TestCase):
    def test_loopback_snapshot_is_persisted_once_without_changing_modes_or_labeling(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'images').mkdir();calls=[]
            class Handler(BaseHTTPRequestHandler):
                def log_message(self,*args):pass
                def send(self,data):
                    raw=json.dumps(data).encode();self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
                def do_GET(self):
                    calls.append(('GET',self.path));self.send({'csrf_token':'fixture','camera':{'connected':True,'error':None},'detection':{'operation_mode':'detect'}})
                def do_POST(self):
                    calls.append(('POST',self.path))
                    self.server.case.assertEqual(self.path,'/api/snapshot')
                    self.server.case.assertEqual(self.headers.get('X-CSRF-Token'),'fixture')
                    self.server.case.assertEqual(self.headers.get('Origin'),self.server.origin)
                    self.server.case.assertEqual(json.loads(self.rfile.read(int(self.headers['Content-Length']))),{})
                    stamp=datetime.now(timezone.utc);name=stamp.strftime('%Y%m%dT%H%M%S_%fZ')+'_1234abcd.jpg'
                    (root/'images'/name).write_bytes(b'persisted camera bytes')
                    self.send({'item':{'id':1,'filename':name,'captured_at':stamp.isoformat()}})
            server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.case=self;server.origin=f'http://127.0.0.1:{server.server_port}'
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            try:
                slot=datetime.now(timezone.utc)
                first=capture_hour(root,server.origin,now=slot)
                self.assertTrue(first['saved']);self.assertEqual(first['door_state'],'unreviewed')
                self.assertEqual(calls,[('GET','/api/status'),('POST','/api/snapshot')])
                second=capture_hour(root,server.origin,now=slot)
                self.assertFalse(second['saved']);self.assertEqual(len(calls),2)
                self.assertEqual(len((root/'hourly-snapshots.jsonl').read_text().splitlines()),1)
            finally:server.shutdown();server.server_close();worker.join()

    def test_non_loopback_and_corrupt_receipts_fail_without_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            for url in ('https://127.0.0.1:8080','http://192.168.1.47:8080','http://user:secret@localhost:8080','http://localhost:8080/other'):
                with self.subTest(url=url),self.assertRaises(ValueError):capture_hour(directory,url)
            (Path(directory)/'hourly-snapshot.json').write_text('{bad')
            with self.assertRaises(ValueError):capture_hour(directory)


if __name__=='__main__':unittest.main()
