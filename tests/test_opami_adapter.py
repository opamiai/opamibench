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


def serve(test, handle, header='Authorization'):
    """Start a server on 127.0.0.1 (free port) that records requests; handle(handler) answers them."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length', 0)))
            seen.append((self.path, self.headers.get(header)))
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

    def test_named_user_agent(self):
        agents = []

        def handle(h):
            agents.append(h.headers.get('User-Agent'))
            reply(h, 200, b'{"detections": []}', [('Content-Type', 'application/json')])
        source, _seen = serve(self, handle)
        with mock.patch.dict(os.environ, {'OPAMI_API_URL': source, 'OPAMI_API_KEY': KEY}, clear=True):
            self.assertEqual(systems.opami({})('abc', 'en'), [])
        self.assertEqual(agents, [systems.USER_AGENT])
        self.assertTrue(systems.USER_AGENT.startswith('opamibench/'))
        self.assertNotIn('Python-urllib', systems.USER_AGENT)


AZ_CFG = {'api_version': 'v1', 'max_chars': 100, 'language_map': {}, 'languages': ['en'], 'model_version': 'm'}
AZ_RESULT = {'results': {'documents': [{'id': '1', 'entities': [{'offset': 0, 'length': 3}]}]}}
AZ_ALLOWED = ['https://host', 'HTTPS://host/', 'http://localhost', 'http://LOCALHOST:8080', 'http://127.0.0.1:8000/']


class AzureEndpoint(unittest.TestCase):
    def test_refused_before_key_is_read(self):
        for u in BAD:
            with self.subTest(url=u):
                with mock.patch.dict(os.environ, {'AZURE_LANGUAGE_ENDPOINT': u}, clear=True):
                    with self.assertRaises(SystemExit):
                        systems.azure(AZ_CFG)

    def test_refused_message(self):
        for u in BAD:
            if not u:  # an empty endpoint counts as not set (R-41); see tests/test_adapter_errors.py
                continue
            with self.subTest(url=u):
                env = {'AZURE_LANGUAGE_ENDPOINT': u, 'AZURE_LANGUAGE_KEY': KEY}
                with mock.patch.object(systems, '_post') as post, mock.patch('urllib.request.urlopen') as uo, \
                        mock.patch.dict(os.environ, env, clear=True):
                    with self.assertRaises(SystemExit) as cm:
                        systems.azure(AZ_CFG)
                    post.assert_not_called()
                    uo.assert_not_called()
                msg = str(cm.exception)
                self.assertIn('AZURE_LANGUAGE_ENDPOINT', msg)
                self.assertIn('https://', msg)
                self.assertIn(repr(u), msg)
                self.assertNotIn(KEY, msg)

    def test_allowed(self):
        for u in AZ_ALLOWED:
            with self.subTest(url=u):
                env = {'AZURE_LANGUAGE_ENDPOINT': u, 'AZURE_LANGUAGE_KEY': KEY}
                with mock.patch.dict(os.environ, env, clear=True), \
                        mock.patch.object(systems, '_post', return_value=AZ_RESULT) as post:
                    self.assertEqual(systems.azure(AZ_CFG)('abcdef', 'en'), [[0, 3]])
                post.assert_called_once()
                url, _body, headers = post.call_args.args
                self.assertEqual(url, u.rstrip('/') + '/language/:analyze-text?api-version=v1')
                self.assertEqual(headers, {'Ocp-Apim-Subscription-Key': KEY})

    def test_opener_refuses_redirects(self):
        env = {'AZURE_LANGUAGE_ENDPOINT': 'https://host', 'AZURE_LANGUAGE_KEY': KEY}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(systems, '_post', return_value=AZ_RESULT) as post:
            systems.azure(AZ_CFG)('abcdef', 'en')
        opener = post.call_args.kwargs['opener']
        self.assertTrue(any(isinstance(h, systems._RefuseRedirect) and h.name == 'AZURE_LANGUAGE_ENDPOINT'
                            for h in opener.handlers))


class AzureRedirect(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(urllib.request, 'getproxies', return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_redirect_refused(self):
        hdr = 'Ocp-Apim-Subscription-Key'
        for code in (301, 302, 303, 307, 308):
            with self.subTest(code=code):
                target, target_seen = serve(self, lambda h: reply(h, 200, b'{}'), header=hdr)
                source, source_seen = serve(
                    self, lambda h, code=code: reply(h, code, headers=[('Location', target + '/x')]), header=hdr)
                env = {'AZURE_LANGUAGE_ENDPOINT': source, 'AZURE_LANGUAGE_KEY': KEY}
                with mock.patch.dict(os.environ, env, clear=True):
                    predict = systems.azure(AZ_CFG)
                    with self.assertRaises(SystemExit) as cm:
                        predict('abcdef', 'en')
                msg = str(cm.exception)
                self.assertIn('redirect', msg)
                self.assertIn(str(code), msg)
                self.assertIn('AZURE_LANGUAGE_ENDPOINT', msg)
                self.assertNotIn(KEY, msg)
                self.assertEqual(len(source_seen), 1)
                self.assertEqual(source_seen[0][1], KEY)
                self.assertEqual(target_seen, [])

    def test_no_redirect(self):
        body = json.dumps(AZ_RESULT).encode()
        source, seen = serve(self, lambda h: reply(h, 200, body, [('Content-Type', 'application/json')]),
                             header='Ocp-Apim-Subscription-Key')
        env = {'AZURE_LANGUAGE_ENDPOINT': source, 'AZURE_LANGUAGE_KEY': KEY}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(systems.azure(AZ_CFG)('abcdef', 'en'), [[0, 3]])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], KEY)


class OpamiMessagesUnchanged(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(urllib.request, 'getproxies', return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_url_message(self):
        with self.assertRaises(SystemExit) as cm:
            systems._check_opami_url('http://example.com')
        self.assertEqual(str(cm.exception), "OPAMI_API_URL must start with https:// "
                         "(http only for localhost or 127.0.0.1), got 'http://example.com'")

    def test_redirect_message(self):
        target, _ = serve(self, lambda h: reply(h, 200, b'{}'))
        source, _ = serve(self, lambda h: reply(h, 302, headers=[('Location', target + '/v1/detect')]))
        with mock.patch.dict(os.environ, {'OPAMI_API_URL': source, 'OPAMI_API_KEY': KEY}, clear=True):
            predict = systems.opami({})
            with self.assertRaises(SystemExit) as cm:
                predict('x', 'en')
        self.assertEqual(str(cm.exception), f"OPAMI_API_URL answered with a redirect (302) to '{target}/v1/detect'. "
                         "Redirects are not followed, so the API key is not sent again. "
                         "Set OPAMI_API_URL to the final https URL.")


if __name__ == '__main__':
    unittest.main()
