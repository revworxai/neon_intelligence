"""F1 (security review M-1): HTTP transports must never follow redirects.

A followed redirect would carry the Authorization header to whatever host the
Location names. Uses a loopback server only; no external network.
"""
import importlib.util
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(rel, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(PLUGIN, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Recorder(BaseHTTPRequestHandler):
    hits = []

    def _handle(self):
        type(self).hits.append((self.command, self.path, self.headers.get('Authorization')))
        if self.path == '/start':
            self.send_response(302)
            self.send_header('Location', '/landed')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = _handle
    do_POST = _handle

    def log_message(self, *args):
        pass


class RedirectRefusalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), _Recorder)
        cls.base = 'http://127.0.0.1:%d' % cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.transports = {
            'buyer_client': _load('helpers/buyer_client.py', 'neon_t_buyer_client')._urllib_transport,
            'models_client': _load('helpers/models_client.py', 'neon_t_models_client')._urllib_transport,
        }

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _Recorder.hits.clear()

    def test_redirect_is_not_followed_and_key_not_resent(self):
        for name, transport in self.transports.items():
            with self.subTest(client=name):
                _Recorder.hits.clear()
                status, body = transport(self.base + '/start', {'Authorization': 'Bearer test-key'}, 5)
                self.assertEqual(int(status), 302)
                self.assertEqual(body, '')
                paths = [h[1] for h in _Recorder.hits]
                self.assertEqual(paths, ['/start'], 'redirect target must never be requested')

    def test_transport_uses_get_only(self):
        for name, transport in self.transports.items():
            with self.subTest(client=name):
                _Recorder.hits.clear()
                status, body = transport(self.base + '/plain', {'Authorization': 'Bearer test-key'}, 5)
                self.assertEqual(int(status), 200)
                self.assertEqual(body, '{"ok": true}')
                self.assertEqual([h[0] for h in _Recorder.hits], ['GET'])


if __name__ == '__main__':
    unittest.main()
