"""Desktop review server with optional access from one trusted home subnet."""
import argparse
import hashlib
from http.client import HTTPConnection, HTTPException
import ipaddress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import secrets
import threading
from urllib.parse import parse_qs, unquote, urlsplit

from .catalog import Catalog, RevisionConflict, utc
from .spot_checks import SpotChecks
from .training_queue import TrainingQueue

LOG = logging.getLogger(__name__)
STATIC = Path(__file__).resolve().parent/'static'
MODEL_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$')
MAX_BODY = 64*1024
MAX_EXPLORER = 8*1024*1024
TRIAL_ROUTES = {
    '/model-trial': ('text/html; charset=utf-8', 64*1024),
    '/model-trial/status': ('application/json; charset=utf-8', 32*1024),
    '/model-trial/frame.jpg': ('image/jpeg', 1024*1024),
    '/model-trial/app.js': ('text/javascript; charset=utf-8', 64*1024),
    '/model-trial/style.css': ('text/css; charset=utf-8', 64*1024),
}
HOME_NETWORKS = tuple(ipaddress.ip_network(value) for value in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))


def home_interface(value):
    interface = ipaddress.ip_interface(value)
    if (interface.version != 4 or not any(interface.network.subnet_of(network) for network in HOME_NETWORKS)
            or interface.network.prefixlen == 32 or interface.ip in (interface.network.network_address,interface.network.broadcast_address)):
        raise ValueError('LAN address must identify a host and subnet within a private IPv4 home network.')
    return interface


class ReviewServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(self, address, catalog, *, lan_address=None):
        self.lan_interface = home_interface(lan_address) if lan_address else None
        expected_bind = '0.0.0.0' if self.lan_interface else '127.0.0.1'
        if address[0] != expected_bind:
            raise ValueError('Bind address does not match the explicit desktop/LAN configuration.')
        self.allowed_hosts = {'127.0.0.1','localhost'}
        if self.lan_interface:
            self.allowed_hosts.add(str(self.lan_interface.ip))
        self.catalog = catalog
        self.project_root = catalog.project_root
        self.project_hash = hashlib.sha256(self.project_root.as_posix().casefold().encode('utf-8')).hexdigest()
        self.csrf_token = secrets.token_urlsafe(32)
        super().__init__(address, Handler)
        self.training_queue = TrainingQueue(catalog.data_dir)
        self.spot_checks = SpotChecks(catalog)

    def server_close(self):
        super().server_close()
        if hasattr(self, 'spot_checks'):
            self.spot_checks.close()
        if hasattr(self,'training_queue'):self.training_queue.close()

    def client_allowed(self, address):
        client = ipaddress.ip_address(address)
        return client.is_loopback or (self.lan_interface is not None and client in self.lan_interface.network)

    def access(self):
        return {'access_mode':'lan' if self.lan_interface else 'loopback',
                'lan_url':f'http://{self.lan_interface.ip}:{self.server_port}/' if self.lan_interface else None}

    def summary(self):
        return {**self.catalog.summary(), 'csrf_token': self.csrf_token}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'
    server_version = 'GarageDesktopReview/1.0'
    sys_version = ''

    def setup(self):
        super().setup(); self.connection.settimeout(15)

    def log_message(self, fmt, *args):
        if len(args) > 1 and str(args[1]) in ('200', '304'):
            return
        LOG.info('%s %s', self.client_address[0], fmt % args)

    def _headers(self, code, kind, length, download=None):
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if download:
            self.send_header('Content-Disposition', 'attachment; filename="'+download+'"')
        self.end_headers()

    def _bytes(self, data, kind, code=200, download=None):
        self._headers(code, kind, len(data), download)
        if self.command != 'HEAD':
            self.wfile.write(data)

    def _json(self, data, code=200):
        self._bytes(json.dumps(data, allow_nan=False, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8', code)

    def _error(self, message, code=400, name='invalid_request', **extra):
        self._json({'error': message, 'code': name, **extra}, code)

    def _target(self):
        try:
            if not self.server.client_allowed(self.client_address[0]):
                raise ValueError('This review server accepts only the configured home subnet.')
            host = self.headers.get('Host', '')
            parsed = urlsplit('http://'+host)
            if (len(self.headers.get_all('Host',[])) != 1 or parsed.hostname not in self.server.allowed_hosts or parsed.port != self.server.server_port
                    or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
                raise ValueError('Use this application through its configured desktop or LAN URL.')
            target = urlsplit(self.path)
            if target.scheme or target.netloc:
                raise ValueError('Absolute request targets are not supported.')
            return unquote(target.path), parse_qs(target.query, keep_blank_values=True)
        except ValueError as exc:
            self._error(str(exc), 403, 'invalid_host')
            return None

    @staticmethod
    def _one(query, key, default=None):
        values = query.get(key)
        if values is None:
            return default
        if len(values) != 1:
            raise ValueError('Duplicate '+key+' parameter.')
        return values[0]

    def _image_filters(self, query):
        allowed = {'category','door_state','clearance','review_status','event_id','q','limit','offset'}
        if set(query)-allowed:
            raise ValueError('Unknown image-list parameter.')
        values = {key: self._one(query,key) for key in allowed-{'limit','offset'}}
        for key, default in [('limit',48),('offset',0)]:
            text = self._one(query,key,str(default))
            if not re.fullmatch(r'\d{1,8}', text):
                raise ValueError('Invalid '+key+'.')
            values[key] = int(text)
        return values

    def _models(self):
        from . import reports
        return reports

    def _trial(self, path, query):
        if query:
            sample = self._one(query, 'sample', '')
            if (path != '/model-trial/frame.jpg' or set(query) != {'sample'}
                    or not re.fullmatch(r'[0-9]{1,18}', sample)):
                raise ValueError('Invalid live trial request.')
            path += '?sample=' + sample
        kind, limit = TRIAL_ROUTES[path.partition('?')[0]]
        upstream = HTTPConnection('127.0.0.1', 8782, timeout=2)
        try:
            upstream.request('GET', path)
            with upstream.getresponse() as reply:
                if reply.getheader('X-Garage-Trial') != 'originals-only-v1':
                    raise ValueError('Unrecognized trial worker.')
                if reply.status == 404 and kind == 'image/jpeg':
                    self._error('That sample expired. Wait for the next camera frame.',404,'sample_expired')
                    return
                if reply.status != 200:
                    raise OSError(f'Trial worker returned HTTP {reply.status}.')
                body = reply.read(limit + 1)
            if len(body) > limit:
                raise ValueError('Trial response exceeds its size limit.')
        except (HTTPException, OSError, ValueError):
            self._error('The desktop model trial is unavailable. Try refreshing shortly.',503,'trial_unavailable')
        else:
            self._bytes(body, kind)
        finally:
            upstream.close()

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            target = self._target()
            if target is None:
                return
            path, query = target
            if path == '/api/health':
                self._json({'ok': True, 'app': 'garage-desktop-review', 'pid': os.getpid(),
                            'project_hash': self.server.project_hash, 'project_root': str(self.server.project_root),
                            'port': self.server.server_port, 'time': utc(), **self.server.access()})
            elif path == '/api/summary':
                self._json(self.server.summary())
            elif path in TRIAL_ROUTES:
                self._trial(path, query)
            elif path == '/api/training':
                self._json(self.server.training_queue.status())
            elif path == '/api/spot-checks':
                if query:
                    raise ValueError('Spot checks take no query parameters.')
                self._json(self.server.spot_checks.status())
            elif path == '/api/images':
                self._json(self.server.catalog.list_images(**self._image_filters(query)))
            elif path.startswith('/api/images/'):
                image_id = path[len('/api/images/'):]
                record = self.server.catalog.get_image(image_id)
                if record is None:
                    self._error('Image not found.',404,'not_found')
                else:
                    self._json(record)
            elif path.startswith('/media/') or path.startswith('/thumbs/'):
                thumbnail = path.startswith('/thumbs/')
                image_id = path.split('/',2)[2]
                image = self.server.catalog.media_path(image_id,thumbnail=thumbnail)
                if image is None:
                    self._error('Image not found.',404,'not_found')
                else:
                    self._bytes(image.read_bytes(),'image/jpeg')
            elif path == '/api/export':
                if set(query)-{'format','reviewed_only'}:
                    raise ValueError('Unknown export parameter.')
                kind = self._one(query,'format','jsonl')
                reviewed = self._one(query,'reviewed_only','true')
                if reviewed not in ('true','false'):
                    raise ValueError('reviewed_only must be true or false.')
                data = self.server.catalog.export(format=kind,reviewed_only=reviewed=='true')
                self._bytes(data,'application/x-ndjson; charset=utf-8' if kind=='jsonl' else 'text/csv; charset=utf-8',
                            download='desktop-review-'+('reviewed' if reviewed=='true' else 'all')+'.'+kind)
            elif path == '/api/models':
                self._json(self._models().list_models(self.server.project_root))
            elif path in ('/model-explorer','/model-explorer/download'):
                if query:
                    raise ValueError('The model explorer does not accept parameters.')
                download = path.endswith('/download')
                filename = 'garage-model-explorer.html' if download else 'index.html'
                artifact_root = (self.server.project_root/'review/model-explorer').resolve()
                artifact = (artifact_root/filename).resolve()
                if not artifact.is_relative_to(artifact_root) or not artifact.is_file():
                    self._error('Model explorer snapshot is not built yet.',404,'not_found')
                elif artifact.stat().st_size > MAX_EXPLORER:
                    self._error('Model explorer snapshot exceeds the size limit.',413,'artifact_too_large')
                else:
                    self._bytes(artifact.read_bytes(),'text/html; charset=utf-8',download=filename if download else None)
            elif path.startswith('/api/models/'):
                match = re.fullmatch(r'/api/models/([A-Za-z0-9_-]+)(?:/cases/([A-Za-z0-9_-]+)/(\d{1,6})/image)?', path)
                if not match or not MODEL_ID.fullmatch(match[1]):
                    self._error('Model not found.',404,'not_found'); return
                if match[2] is not None:
                    image = self._models().get_case_image(self.server.project_root,match[1],match[2],int(match[3]))
                    image = Path(image).resolve() if image is not None else None
                    if (image is None or not image.is_file() or image.suffix.lower() not in ('.jpg','.jpeg','.png','.webp')
                            or not any(image.is_relative_to(self.server.project_root/folder) for folder in ('data','review'))):
                        self._error('Evaluation image not found.',404,'not_found')
                    else:
                        self._bytes(Path(image).read_bytes(),'image/jpeg')
                else:
                    record = self._models().get_model(self.server.project_root,match[1])
                    if record is None:
                        self._error('Model not found.',404,'not_found')
                    else:
                        self._json(record)
            else:
                static = {'/': ('index.html','text/html; charset=utf-8'),
                          '/static/app.js': ('app.js','text/javascript; charset=utf-8'),
                          '/static/style.css': ('style.css','text/css; charset=utf-8'),
                          '/static/model-explorer.js': ('model-explorer.js','text/javascript; charset=utf-8'),
                          '/static/model-guide.js': ('model-guide.js','text/javascript; charset=utf-8'),
                          '/static/model-explorer.css': ('model-explorer.css','text/css; charset=utf-8'),
                          '/static/workbench.css': ('workbench.css','text/css; charset=utf-8')}
                if path not in static or not (STATIC/static[path][0]).is_file():
                    self._error('Not found.',404,'not_found')
                else:
                    name, kind = static[path]; self._bytes((STATIC/name).read_bytes(),kind)
        except (ValueError,TypeError) as exc:
            self._error(str(exc))
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError,TimeoutError):
            pass
        except Exception:
            LOG.exception('Desktop review GET failed')
            self._error('Local dataset operation failed; check the desktop server log.',500,'operation_failed')

    def do_POST(self):
        try:
            target = self._target()
            if target is None:
                return
            path, query = target
            host = self.headers.get('Host','')
            origin = self.headers.get('Origin')
            if (not secrets.compare_digest(self.headers.get('X-CSRF-Token',''),self.server.csrf_token)
                    or self.headers.get('Sec-Fetch-Site') == 'cross-site'
                    or (origin is not None and origin != 'http://'+host)):
                self._error('Refresh this review page before changing reviews.',403,'csrf_failed'); return
            if self.headers.get('Transfer-Encoding'):
                raise ValueError('Unsupported request encoding.')
            length = int(self.headers.get('Content-Length','0'))
            if not 0 <= length <= MAX_BODY:
                self._error('Request is too large.',413,'request_too_large'); return
            if length and self.headers.get_content_type() != 'application/json':
                self._error('Controls require JSON.',415,'json_required'); return
            payload = json.loads(self.rfile.read(length)) if length else {}
            if not isinstance(payload,dict):
                raise ValueError('Expected a JSON object.')
            match = re.fullmatch(r'/api/images/([a-f0-9]{64})/review',path)
            if match:
                self._json({'item':self.server.catalog.review(match[1],payload)})
            elif path.startswith('/api/spot-checks'):
                if query:
                    raise ValueError('Spot checks take no query parameters.')
                if path == '/api/spot-checks':
                    if set(payload) != {'image_id'} or not isinstance(payload['image_id'], str) or not re.fullmatch(r'[a-f0-9]{64}', payload['image_id']):
                        raise ValueError('Select one catalog photo to send.')
                    self._json({'check': self.server.spot_checks.request(payload['image_id'])}, 202)
                elif path == '/api/spot-checks/settings':
                    if set(payload) != {'sample_on_import'} or type(payload['sample_on_import']) is not bool:
                        raise ValueError('Choose whether to sample new imports.')
                    settings = self.server.spot_checks.set_sample_on_import(payload['sample_on_import'])
                    self._json({'sample_on_import': settings['sample_on_import']})
                elif re.fullmatch(r'/api/spot-checks/[a-f0-9]{64}/dismiss', path):
                    if payload:
                        raise ValueError('Dismiss takes an empty object.')
                    self._json({'check': self.server.spot_checks.dismiss(path.split('/')[-2])})
                else:
                    self._error('Spot check not found.', 404, 'not_found')
            elif path == '/api/training/requests':
                self._json({'job':self.server.training_queue.enqueue(payload)},202)
            elif re.fullmatch(r'/api/training/requests/[a-f0-9]{32}/cancel',path):
                if payload:raise ValueError('Cancel takes an empty object.')
                self._json({'job':self.server.training_queue.cancel(path.split('/')[-2])})
            elif path == '/api/reindex':
                if payload:
                    raise ValueError('Reindex takes an empty object.')
                indexed = self.server.catalog.reindex()
                try:
                    self.server.spot_checks.after_import()
                except Exception:
                    LOG.exception('Spot-check sampling failed after successful archive import')
                    indexed = {**indexed, 'spot_check_warning': 'Photos were indexed. Spot-check sampling failed.'}
                self._json(indexed)
            elif path == '/api/shutdown':
                if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                    self._error('Stop the review server from the desktop.',403,'local_control_only'); return
                if payload:
                    raise ValueError('Shutdown takes an empty object.')
                self._json({'ok':True,'shutting_down':True})
                threading.Thread(target=self.server.shutdown,name='desktop-review-shutdown',daemon=True).start()
            else:
                self._error('Not found.',404,'not_found')
        except RevisionConflict as exc:
            self._error(str(exc),409,'revision_conflict',current=exc.current)
        except KeyError:
            self._error('Image not found.',404,'not_found')
        except (ValueError,TypeError,json.JSONDecodeError) as exc:
            self._error(str(exc))
        except RuntimeError as exc:
            self._error(str(exc),409,'operation_busy')
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError,TimeoutError):
            pass
        except Exception:
            LOG.exception('Desktop review control failed')
            self._error('Local review operation failed; check the desktop server log.',500,'operation_failed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--data-dir',type=Path)
    parser.add_argument('--port',type=int,default=8766)
    parser.add_argument('--lan-address',type=home_interface,help='Opt in to a private IPv4 address/subnet, e.g. 192.168.1.54/24.')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    catalog = Catalog(args.project_root,args.data_dir)
    LOG.info('Dataset import: %s',catalog.reindex())
    server = ReviewServer(('0.0.0.0' if args.lan_address else '127.0.0.1',args.port),catalog,
                          lan_address=str(args.lan_address) if args.lan_address else None)
    LOG.info('Desktop review listening at http://127.0.0.1:%s',server.server_port)
    if server.lan_interface:
        LOG.info('Home-subnet review available at %s',server.access()['lan_url'])
    try:
        server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close(); catalog.close()


if __name__ == '__main__':
    main()
