from contextlib import contextmanager
import hashlib
import http.client
import json
from pathlib import Path
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import MagicMock, patch

from desktop_review.catalog import Catalog
from desktop_review.server import ReviewServer, Handler, home_interface
from desktop_review.test_catalog import Fixture, review_payload, jpeg


class HTTPTests(unittest.TestCase):
    bind_address='127.0.0.1'
    lan_address=None
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(); self.fixture=Fixture(self.directory.name)
        self.catalog=Catalog(self.directory.name); self.catalog.reindex()
        self.image_id=hashlib.sha256(self.fixture.first.read_bytes()).hexdigest()
        self.server=ReviewServer((self.bind_address,0),self.catalog,lan_address=self.lan_address)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        self.catalog.close(); self.directory.cleanup()

    def request(self,path,payload=None,headers=None,token=True):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=3)
        request_headers=dict(headers or {})
        if payload is not None:
            request_headers.setdefault('Content-Type','application/json')
            if token: request_headers.setdefault('X-CSRF-Token',self.server.csrf_token)
        try:
            connection.request('POST' if payload is not None else 'GET',path,
                               json.dumps(payload).encode() if payload is not None else None,request_headers)
            response=connection.getresponse();data=response.read();kind=response.getheader('Content-Type','')
            return response.status,json.loads(data) if 'application/json' in kind else data,dict(response.getheaders())
        finally:
            connection.close()

    def test_summary_media_detail_edit_conflict_and_export(self):
        code,summary,_=self.request('/api/summary')
        self.assertEqual(code,200);self.assertEqual(summary['csrf_token'],self.server.csrf_token)
        code,image,_=self.request('/media/'+self.image_id)
        self.assertEqual(code,200);self.assertTrue(image.startswith(b'\xff\xd8'))
        self.assertEqual(self.request('/thumbs/'+self.image_id)[0],200)
        code,saved,_=self.request('/api/images/'+self.image_id+'/review',review_payload())
        self.assertEqual(code,200);self.assertEqual(saved['item']['revision'],1)
        self.assertTrue(saved['item']['history']);self.assertTrue(saved['item']['provenance'])
        code,conflict,_=self.request('/api/images/'+self.image_id+'/review',review_payload())
        self.assertEqual(code,409);self.assertEqual(conflict['code'],'revision_conflict')
        self.assertEqual(conflict['current']['revision'],1)
        self.assertEqual(self.request('/api/export?format=jsonl')[0],200)

    def test_live_trial_proxies_only_fixed_read_routes(self):
        worker = MagicMock()
        reply = worker.getresponse.return_value.__enter__.return_value
        reply.status = 200
        reply.getheader.return_value = 'originals-only-v1'
        reply.read.return_value = b'{"state":"closed"}'
        with patch('desktop_review.server.HTTPConnection', return_value=worker) as connect:
            status, data, headers = self.request('/model-trial/status')
            self.assertEqual((status, data),(200, {'state':'closed'}))
            self.assertEqual(headers['Cache-Control'],'no-store')
            connect.assert_called_once_with('127.0.0.1',8782,timeout=2)
            worker.request.assert_called_once_with('GET','/model-trial/status')
            self.assertEqual(self.request('/model-trial/status?url=http://example.com')[0],400)
            self.assertEqual(self.request('/model-trial/other')[0],404)
            self.assertEqual(self.request('/model-trial/status',{})[0],404)
            self.assertEqual(connect.call_count,1)
            reply.status = 404
            self.assertEqual(self.request('/model-trial/frame.jpg?sample=123')[0],404)
            worker.request.assert_called_with('GET','/model-trial/frame.jpg?sample=123')
            reply.getheader.return_value = None
            self.assertEqual(self.request('/model-trial/status')[0],503)

    def test_csrf_origin_host_and_path_security(self):
        endpoint='/api/images/'+self.image_id+'/review'
        self.assertEqual(self.request(endpoint,review_payload(),token=False)[0],403)
        self.assertEqual(self.request(endpoint,review_payload(),headers={'Origin':'https://evil.example'})[0],403)
        self.assertEqual(self.request(endpoint,review_payload(),headers={'Sec-Fetch-Site':'cross-site'})[0],403)
        self.assertEqual(self.request('/api/summary',headers={'Host':'evil.example:'+str(self.server.server_port)})[0],403)
        for path in ('/media/%2e%2e%2fsecret','/thumbs/../secret','/static/../../catalog.py','/api/models/%2e%2e'):
            self.assertEqual(self.request(path)[0],404)
        self.assertEqual(self.request('/api/reindex',{'path':'C:/secret'})[0],400)
        self.assertEqual(self.catalog.get_image(self.image_id)['revision'],0)

    def test_health_does_not_wait_for_catalog_lock(self):
        with self.catalog._lock:
            started=time.monotonic();code,health,_=self.request('/api/health')
            self.assertLess(time.monotonic()-started,.3)
            self.assertEqual(code,200);self.assertEqual(health['app'],'garage-desktop-review')
            self.assertEqual(len(health['project_hash']),64)

    def test_private_explorer_fixed_routes_and_unchanged_security(self):
        self.assertEqual(self.request('/model-explorer')[0],404)
        root=self.server.project_root/'review/model-explorer';root.mkdir(parents=True)
        (root/'index.html').write_text('<!doctype html><title>Snapshot</title>')
        (root/'garage-model-explorer.html').write_text('<!doctype html><title>Offline</title>')
        code,body,headers=self.request('/model-explorer')
        self.assertEqual(code,200);self.assertIn(b'Snapshot',body)
        self.assertIn("script-src 'self';",headers['Content-Security-Policy'])
        self.assertNotIn('unsafe-inline',headers['Content-Security-Policy'])
        code,body,headers=self.request('/model-explorer/download')
        self.assertEqual(code,200);self.assertIn(b'Offline',body)
        self.assertEqual(headers['Content-Disposition'],'attachment; filename="garage-model-explorer.html"')
        self.assertEqual(self.request('/model-explorer?file=../../secret')[0],400)
        self.assertEqual(self.request('/model-explorer/../../secret')[0],404)
        for path in ('/static/model-explorer.js','/static/model-explorer.css','/static/model-guide.js'):
            self.assertEqual(self.request(path)[0],200)
        with patch('desktop_review.server.MAX_EXPLORER',4):
            self.assertEqual(self.request('/model-explorer')[0],413)

    def test_training_queue_api_requires_csrf_and_never_executes_jobs(self):
        self.assertEqual(self.request('/static/workbench.css')[0],200)
        self.assertEqual(self.request('/api/training/requests',{'kind':'retrain'},token=False)[0],403)
        code,result,_=self.request('/api/training/requests',{'kind':'retrain'})
        self.assertEqual(code,202);job=result['job'];self.assertEqual(job['status'],'queued')
        self.assertEqual(self.request('/api/training/requests',{'kind':'retrain','command':'bad'})[0],400)
        self.assertEqual(self.request('/api/training')[1]['jobs'][0]['id'],job['id'])
        self.assertEqual(self.request('/api/training/requests/'+job['id']+'/cancel',{})[0],200)
        self.assertEqual(self.request('/api/training/requests/'+job['id']+'/cancel',{})[0],409)

    def test_spot_check_requests_require_one_catalog_id_and_explicit_consent(self):
        route = '/api/spot-checks'
        before = self.request(route)[1]
        self.assertFalse(before['sample_on_import'])
        self.assertEqual(before['checks'], [])
        self.assertEqual(self.request(route+'?url=https://example.com')[0], 400)
        with patch.object(self.server.spot_checks, 'request', return_value={'id': self.image_id}) as submit:
            self.assertEqual(self.request(route, {'image_id': self.image_id}, token=False)[0], 403)
            self.assertEqual(self.request(route, {'image_id': '../private.jpg'})[0], 400)
            self.assertEqual(self.request(route, {'image_id': self.image_id, 'prompt': 'custom'})[0], 400)
            submit.assert_not_called()
            code, response, _ = self.request(route, {'image_id': self.image_id})
            self.assertEqual(code, 202)
            self.assertEqual(response['check']['id'], self.image_id)
            submit.assert_called_once_with(self.image_id)
        self.assertEqual(self.catalog.get_image(self.image_id)['revision'], 0)
        self.assertEqual(self.request('/api/training')[1]['jobs'], [])

    def test_reindex_sampling_requires_import_and_valid_settings(self):
        settings = '/api/spot-checks/settings'
        self.assertEqual(self.request(settings, {'sample_on_import': 'true'})[0], 400)
        self.assertEqual(self.request(settings, {'sample_on_import': True}, token=False)[0], 403)
        with patch.object(self.server.spot_checks, 'after_import') as sample:
            self.assertEqual(self.request(settings, {'sample_on_import': False})[1], {'sample_on_import': False})
            self.assertEqual(self.request('/api/spot-checks')[0], 200)
            self.assertEqual(self.request('/api/reindex', {}, token=False)[0], 403)
            sample.assert_not_called()
            self.assertEqual(self.request('/api/reindex', {})[0], 200)
            sample.assert_called_once_with()

    def test_model_case_adapter_cannot_serve_outside_workspace(self):
        with tempfile.TemporaryDirectory() as outside:
            image=Path(outside)/'private.jpg';image.write_bytes(jpeg('yellow'))
            adapter=types.SimpleNamespace(get_case_image=lambda *args:image)
            with patch.object(Handler,'_models',return_value=adapter):
                self.assertEqual(self.request('/api/models/example/cases/test/0/image')[0],404)

    def test_shutdown_requires_csrf_and_completes_normally(self):
        self.assertEqual(self.request('/api/shutdown',{},token=False)[0],403)
        code,result,_=self.request('/api/shutdown',{})
        self.assertEqual(code,200);self.assertTrue(result['shutting_down'])
        self.thread.join(timeout=1);self.assertFalse(self.thread.is_alive())


class LANHTTPTests(HTTPTests):
    bind_address='0.0.0.0'
    lan_address='192.168.1.54/24'

    def test_phone_origin_can_read_images_and_save_with_conflict_protection(self):
        host='192.168.1.54:'+str(self.server.server_port)
        headers={'Host':host,'Origin':'http://'+host}
        code,summary,_=self.request('/api/summary',headers=headers)
        self.assertEqual(code,200)
        self.assertEqual(self.request('/media/'+self.image_id,headers=headers)[0],200)
        endpoint='/api/images/'+self.image_id+'/review'
        self.assertEqual(self.request(endpoint,review_payload(),headers=headers,token=False)[0],403)
        self.assertEqual(self.request(endpoint,review_payload(),headers={**headers,'Origin':'http://127.0.0.1:'+str(self.server.server_port)})[0],403)
        self.assertEqual(self.request(endpoint,review_payload(),headers=headers)[0],200)
        self.assertEqual(self.request(endpoint,review_payload(),headers=headers)[0],409)
        self.assertEqual(self.request('/api/summary',headers={'Host':'192.168.1.55:'+str(self.server.server_port)})[0],403)
        with patch.object(self.server,'client_allowed',return_value=False):
            self.assertEqual(self.request('/api/summary',headers=headers)[0],403)
        self.assertTrue(summary['csrf_token'])

    def test_only_explicit_home_subnet_and_loopback_clients_are_accepted(self):
        for address in ('127.0.0.1','192.168.1.47','192.168.1.100'):
            self.assertTrue(self.server.client_allowed(address))
        for address in ('192.168.2.3','10.2.3.4','8.8.8.8'):
            self.assertFalse(self.server.client_allowed(address))
        code,health,_=self.request('/api/health')
        self.assertEqual(code,200);self.assertEqual(health['access_mode'],'lan')
        self.assertEqual(health['lan_url'],f'http://192.168.1.54:{self.server.server_port}/')

    def test_lan_client_cannot_stop_server_even_with_valid_csrf(self):
        original=Handler._target
        def remote_peer(handler):
            handler.client_address=('192.168.1.99',12345)
            return original(handler)
        with patch.object(Handler,'_target',remote_peer):
            code,result,_=self.request('/api/shutdown',{})
        self.assertEqual(code,403);self.assertEqual(result['code'],'local_control_only')
        self.assertEqual(self.request('/api/health')[0],200)


class LANConfigurationTests(unittest.TestCase):
    def test_wildcard_requires_explicit_private_subnet(self):
        for invalid in ('0.0.0.0/0','8.8.8.8/24','127.0.0.1/8','192.168.1.54/32',
                        '192.168.1.0/24','192.168.1.255/24','192.168.1.54/8','::1/128'):
            with self.assertRaises(ValueError):home_interface(invalid)
        self.assertEqual(str(home_interface('192.168.1.54/24').network),'192.168.1.0/24')
        with self.assertRaises(ValueError):ReviewServer(('0.0.0.0',0),None)


if __name__=='__main__':
    unittest.main()
