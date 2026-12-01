"""Opami adapter URL check and redirect refusal. Standard library only; local servers on 127.0.0.1 only."""
import json
import os
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from opamibench import systems

OK = ['https://host', 'HTTPS://host', 'https://host:8443/path', 'http://localhost',
      'http://localhost:8080', 'http://LOCALHOST:8080', 'http://127.0.0.1:8000/']
BAD = ['http://api-protect.opami.ai', 'http://localhost.attacker.example',
       'http://127.0.0.1@attacker.example', 'http://127.0.0.2', 'http://[::1]',
       'ftp://host', 'api-protect.opami.ai', 'https://', '',
       'http://[::1', 'https://[bad', 'https://[bad]']
KEY = 'sekret-key-123'


def run(url, key=KEY):
    env = {}
    if url is not None:
        env['OPAMI_API_URL'] = url
    if key is not None:
        env['OPAMI_API_KEY'] = key
    with mock.patch.dict(os.environ, env, clear=True), \
            mock.patch.object(systems, '_post', return_value={'detections': [{'start': 1, 'end': 2}]}) as post:
        predict = systems.opami({})
        out = predict('x', 'en')
    return out, post


class OpamiUrl(unittest.TestCase):
    def test_default(self):
        out, post = run(None)
        self.assertEqual(out, [[1, 2]])
        url, _body, headers = post.call_args[0]
        self.assertEqual(url, 'https://api-protect.opami.ai/v1/detect')
        self.assertEqual(headers, {'Authorization': f'Bearer {KEY}'})

    def test_allowed(self):
        for u in OK:
            with self.subTest(url=u):
                out, post = run(u)
                self.assertEqual(out, [[1, 2]])
                post.assert_called_once()
                url, _body, headers = post.call_args[0]
                self.assertEqual(url, u.rstrip('/') + '/v1/detect')
                self.assertEqual(headers, {'Authorization': f'Bearer {KEY}'})

    def test_refused(self):
        for u in BAD:
            with self.subTest(url=u):
                with mock.patch.object(systems, '_post') as post, \
                        mock.patch('urllib.request.urlopen') as uo:
                    with mock.patch.dict(os.environ, {'OPAMI_API_URL': u, 'OPAMI_API_KEY': KEY}, clear=True):
                        with self.assertRaises(SystemExit) as cm:
                            systems.opami({})
                    post.assert_not_called()
                    uo.assert_not_called()
                msg = str(cm.exception)
                self.assertIn('OPAMI_API_URL', msg)
                self.assertIn('https://', msg)
                self.assertIn(repr(u), msg)
                self.assertNotIn(KEY, msg)

    def test_checked_before_key(self):
        with mock.patch.dict(os.environ, {'OPAMI_API_URL': 'http://example.com'}, clear=True):
            with self.assertRaises(SystemExit):
                systems.opami({})

    def test_opener_refuses_redirects(self):
        _out, post = run(None)
        opener = post.call_args.kwargs['opener']
        self.assertTrue(any(isinstance(h, systems._RefuseRedirect) for h in opener.handlers))


def serve(test, handle):
    """Start a server on 127.0.0.1 (free port) that records requests; handle(handler) answers them."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length', 0)))
            seen.append((self.path, self.headers.get('Authorization')))
            handle(self)

        do_GET = do_POST

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()
        thread.join()
    test.addCleanup(stop)
    return f'http://127.0.0.1:{server.server_address[1]}', seen


def reply(handler, code, body=b'', headers=()):
    handler.send_response(code)
    for k, v in headers:
        handler.send_header(k, v)
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class OpamiRedirect(unittest.TestCase):
    def setUp(self):
        # Talk to the local servers directly, even if the machine has a system proxy set.
        patcher = mock.patch.object(urllib.request, 'getproxies', return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_redirect_refused(self):
        for code in (301, 302, 303, 307, 308):
            with self.subTest(code=code):
                target, target_seen = serve(self, lambda h: reply(h, 200, b'{"detections": []}'))
                source, source_seen = serve(
                    self, lambda h, code=code: reply(h, code, headers=[('Location', target + '/v1/detect')]))
                with mock.patch.dict(os.environ, {'OPAMI_API_URL': source, 'OPAMI_API_KEY': KEY}, clear=True):
                    predict = systems.opami({})
                    with self.assertRaises(SystemExit) as cm:
                        predict('x', 'en')
                msg = str(cm.exception)
                self.assertIn('redirect', msg)
                self.assertIn(str(code), msg)
                self.assertNotIn(KEY, msg)
                self.assertEqual(source_seen, [('/v1/detect', f'Bearer {KEY}')])
                self.assertEqual(target_seen, [])

    def test_no_redirect(self):
        body = json.dumps({'detections': [{'start': 0, 'end': 3}]}).encode()
        source, seen = serve(self, lambda h: reply(h, 200, body, [('Content-Type', 'application/json')]))
        with mock.patch.dict(os.environ, {'OPAMI_API_URL': source, 'OPAMI_API_KEY': KEY}, clear=True):
            self.assertEqual(systems.opami({})('abcdef', 'en'), [[0, 3]])
        self.assertEqual(seen, [('/v1/detect', f'Bearer {KEY}')])


class AzureUnchanged(unittest.TestCase):
    def test_post_without_opener_uses_urlopen(self):
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b'{"ok": 1}'
        with mock.patch.object(systems.urllib.request, 'urlopen', return_value=resp) as uo:
            self.assertEqual(systems._post('https://example.invalid/x', {}, {'A': 'b'}), {'ok': 1})
        uo.assert_called_once()

    def test_azure_calls_post_without_opener(self):
        cfg = {'api_version': 'v', 'max_chars': 100, 'language_map': {}, 'languages': ['en'], 'model_version': 'm'}
        env = {'AZURE_LANGUAGE_ENDPOINT': 'https://example.invalid', 'AZURE_LANGUAGE_KEY': 'k'}
        result = {'results': {'documents': [{'entities': [{'offset': 0, 'length': 2}]}]}}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(systems, '_post', return_value=result) as post:
            self.assertEqual(systems.azure(cfg)('ab', 'en'), [[0, 2]])
        post.assert_called_once()
        self.assertNotIn('opener', post.call_args.kwargs)
        self.assertEqual(len(post.call_args.args), 3)


if __name__ == '__main__':
    unittest.main()
