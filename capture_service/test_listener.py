"""Listener-family regression checks; synthetic images and local loopback only."""
import errno
import http.client
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch, sentinel

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collector import CaptureManager
import server
from test_service import FakeCamera


class ListenerTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='garage-listener-test-')
        self.camera = FakeCamera()
        self.manager = CaptureManager(self.camera, self.folder.name)
        self.listener = self.thread = None

    def tearDown(self):
        if self.listener:
            if self.thread:
                self.listener.shutdown()
                self.thread.join(timeout=3)
            self.listener.server_close()
        self.manager.close()
        self.folder.cleanup()

    def start(self, host):
        self.listener = server.create_server(host, 0, self.camera, self.manager)
        self.thread = threading.Thread(target=self.listener.serve_forever,
                                       kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()

    def request(self, host, path='/api/status', body=None, headers=None):
        connection = http.client.HTTPConnection(host, self.listener.server_port, timeout=3)
        try:
            connection.request('GET' if body is None else 'POST', path,
                               body=None if body is None else json.dumps(body),
                               headers=headers or {})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_auto_listener_serves_ipv4_and_ipv6_and_preserves_csrf_checks(self):
        self.start('auto')
        if self.listener.address_family != socket.AF_INET6:
            self.skipTest('This system has no usable dual-stack IPv6 listener')
        self.assertEqual(self.listener.socket.getsockopt(socket.IPPROTO_IPV6,
                                                        socket.IPV6_V6ONLY), 0)
        ipv4_code, ipv4 = self.request('127.0.0.1')
        ipv6_code, ipv6 = self.request('::1')
        self.assertEqual((ipv4_code, ipv6_code), (200, 200))
        mapped_host = {'Host': '[::ffff:127.0.0.1]:'+str(self.listener.server_port)}
        self.assertEqual(self.request('127.0.0.1', headers=mapped_host)[0], 200)
        self.assertEqual(ipv4['csrf_token'], ipv6['csrf_token'])
        headers = {'Content-Type': 'application/json', 'X-CSRF-Token': ipv6['csrf_token'],
                   'Origin': 'http://[::1]:'+str(self.listener.server_port)}
        self.assertEqual(self.request('::1', '/api/stop', {}, headers)[0], 200)
        headers['Origin'] = 'http://unrelated.invalid'
        self.assertEqual(self.request('::1', '/api/stop', {}, headers)[0], 403)

    def test_explicit_ipv4_binding_remains_ipv4(self):
        self.start('127.0.0.1')
        self.assertEqual(self.listener.address_family, socket.AF_INET)
        self.assertEqual(self.request('127.0.0.1')[0], 200)

    def test_auto_falls_back_when_ipv6_is_not_compiled_in(self):
        with patch.object(server.socket, 'has_ipv6', False), \
             patch.object(server, 'CaptureServer', return_value=sentinel.ipv4) as ipv4:
            self.assertIs(server.create_server('auto', 8080, self.camera, self.manager), sentinel.ipv4)
        ipv4.assert_called_once_with(('0.0.0.0', 8080), self.camera, self.manager, None, None)

    def test_auto_falls_back_only_for_unavailable_ipv6(self):
        for error in (errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT, errno.ENOPROTOOPT,
                      errno.EOPNOTSUPP, errno.EADDRNOTAVAIL, errno.ENOSYS):
            with self.subTest(errno=error), patch.object(server.socket, 'has_ipv6', True), \
                 patch.object(server, 'DualStackCaptureServer', side_effect=OSError(error, 'IPv6 unavailable')), \
                 patch.object(server, 'CaptureServer', return_value=sentinel.ipv4) as ipv4, \
                 self.assertLogs('server', level='WARNING'):
                self.assertIs(server.create_server('auto', 8080, self.camera, self.manager), sentinel.ipv4)
                ipv4.assert_called_once()

    def test_auto_does_not_mask_busy_port_or_permission_errors(self):
        for error in (errno.EADDRINUSE, errno.EACCES):
            with self.subTest(errno=error), patch.object(server.socket, 'has_ipv6', True), \
                 patch.object(server, 'DualStackCaptureServer', side_effect=OSError(error, 'Bind failed')), \
                 patch.object(server, 'CaptureServer') as ipv4:
                with self.assertRaises(OSError) as caught:
                    server.create_server('auto', 8080, self.camera, self.manager)
                self.assertEqual(caught.exception.errno, error)
                ipv4.assert_not_called()

    def test_explicit_ipv6_is_not_silently_replaced_by_ipv4(self):
        with patch.object(server, 'DualStackCaptureServer', side_effect=OSError(errno.EAFNOSUPPORT, 'Unavailable')), \
             patch.object(server, 'CaptureServer') as ipv4:
            with self.assertRaises(OSError):
                server.create_server('::1', 8080, self.camera, self.manager)
            ipv4.assert_not_called()

    def test_explicit_hostname_is_preserved(self):
        with patch.object(server, 'CaptureServer', return_value=sentinel.listener) as listener:
            self.assertIs(server.create_server('pi3-robot.local', 8080, self.camera, self.manager),
                          sentinel.listener)
        listener.assert_called_once_with(('pi3-robot.local', 8080), self.camera, self.manager, None, None)


if __name__ == '__main__':
    unittest.main()
