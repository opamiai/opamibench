"""Adapters stop with one line on a missing variable, an HTTP 401, 403, 429 or 5xx, or a network error.
HTTP 413 becomes a skipped row. Standard library only; 127.0.0.1 only."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from opamibench import __main__ as cli
from opamibench import Unsupported, systems

KEY = 'sekret-key-123'
AZURE_OK = {'results': {'documents': [{'id': '1', 'entities': []}]}}
OPAMI_OK = {'detections': []}


class Server:
    """Answers each request with the next status in `statuses` (the last one repeats)."""
    def __init__(self, statuses, ok_body):
        self.statuses, self.bodies = list(statuses), []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get('Content-Length', 0))
                outer.bodies.append(json.loads(self.rfile.read(n)))
                status = outer.statuses.pop(0) if len(outer.statuses) > 1 else outer.statuses[0]
                data = json.dumps(ok_body if status == 200 else {'error': 'no'}).encode()
                self.send_response(status)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.httpd.server_port}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def stop(system, env):
    with mock.patch.dict(os.environ, env, clear=True):
        with mock.patch('sys.stdout', io.StringIO()), self_assert.assertRaises(SystemExit) as cm:
            systems.load_system(system)
    return str(cm.exception)


class _A(unittest.TestCase):
    def runTest(self):
        pass


self_assert = _A()


class MissingVariable(unittest.TestCase):
    def one_line(self, msg, name):
        self.assertNotIn('\n', msg)
        self.assertIn(name, msg)

    def test_opami(self):
        for env in ({}, {'OPAMI_API_KEY': ''}, {'OPAMI_API_KEY': '  '}):
            with self.subTest(env=env):
                msg = stop('opami-protect', env)
                self.one_line(msg, 'OPAMI_API_KEY')
                self.assertIn('https://console.opami.ai', msg)

    def test_azure_endpoint(self):
        for env in ({}, {'AZURE_LANGUAGE_ENDPOINT': ''}, {'AZURE_LANGUAGE_KEY': KEY}):
            with self.subTest(env=env):
                msg = stop('azure-ai-language', env)
                self.one_line(msg, 'AZURE_LANGUAGE_ENDPOINT')
                self.assertTrue(msg.startswith('azure-ai-language needs'))

    def test_azure_key(self):
        for env in ({'AZURE_LANGUAGE_ENDPOINT': 'https://x.example'},
                    {'AZURE_LANGUAGE_ENDPOINT': 'https://x.example', 'AZURE_LANGUAGE_KEY': ' '}):
            with self.subTest(env=env):
                self.one_line(stop('azure-ai-language', env), 'AZURE_LANGUAGE_KEY')

    def test_google_dlp_before_import(self):
        blocked = {'google': None, 'google.auth': None, 'google.auth.transport': None,
                   'google.auth.transport.requests': None}  # None makes the import raise ImportError
        for env in ({}, {'GOOGLE_CLOUD_PROJECT': ''}):
            with self.subTest(env=env), mock.patch.dict(sys.modules, blocked):
                self.one_line(stop('google-dlp', env), 'GOOGLE_CLOUD_PROJECT')

    def test_https_check_comes_first(self):
        msg = stop('opami-protect', {'OPAMI_API_URL': 'http://example.com'})
        self.assertIn('OPAMI_API_URL must start with https://', msg)
        self.assertNotIn('needs the environment variable', msg)
        msg = stop('azure-ai-language', {'AZURE_LANGUAGE_ENDPOINT': 'http://example.com'})
        self.assertIn('AZURE_LANGUAGE_ENDPOINT must start with https://', msg)
        self.assertNotIn('needs the environment variable', msg)


def build(kind, url):
    if kind == 'opami':
        env = {'OPAMI_API_URL': url, 'OPAMI_API_KEY': KEY}
        name, var = 'opami-protect', 'OPAMI_API_KEY'
    else:
        env = {'AZURE_LANGUAGE_ENDPOINT': url, 'AZURE_LANGUAGE_KEY': KEY}
        name, var = 'azure-ai-language', 'AZURE_LANGUAGE_KEY'
    return env, name, var


class HttpErrors(unittest.TestCase):
    def call(self, kind, status):
        srv = Server([status], OPAMI_OK if kind == 'opami' else AZURE_OK)
        self.addCleanup(srv.close)
        env, name, var = build(kind, srv.url)
        with mock.patch.dict(os.environ, env, clear=True):
            predict = systems.load_system(name)
        lang = 'en'
        return var, lambda: predict('hello', lang)

    def test_refused_and_limited(self):
        for kind in ('opami', 'azure'):
            for status in (401, 403, 429):
                with self.subTest(kind=kind, status=status):
                    var, go = self.call(kind, status)
                    with self.assertRaises(SystemExit) as cm:
                        go()
                    msg = str(cm.exception)
                    self.assertNotIn('\n', msg)
                    self.assertNotIn(KEY, msg)
                    self.assertNotIn('hello', msg)
                    if status == 429:
                        self.assertIn('HTTP 429', msg)
                        self.assertIn('run the same command again to resume', msg)
                    else:
                        self.assertIn(f'HTTP {status}', msg)
                        self.assertIn(var, msg)
                        self.assertEqual('console.opami.ai' in msg, kind == 'opami')

    def test_other_codes_pass_through(self):
        for kind in ('opami', 'azure'):
            with self.subTest(kind=kind):
                for status in (400, 404):
                    _var, go = self.call(kind, status)
                    with self.assertRaises(urllib.error.HTTPError) as cm:
                        go()
                    self.assertEqual(cm.exception.code, status)

    def test_413_is_unsupported(self):
        for kind in ('opami', 'azure'):
            with self.subTest(kind=kind):
                _var, go = self.call(kind, 413)
                with self.assertRaises(Unsupported) as cm:
                    go()
                self.assertEqual(str(cm.exception), 'too long for the API')

    def test_server_errors_stop(self):
        for kind in ('opami', 'azure'):
            for status in (500, 503):
                with self.subTest(kind=kind, status=status):
                    _var, go = self.call(kind, status)
                    with self.assertRaises(SystemExit) as cm:
                        go()
                    msg = str(cm.exception)
                    self.assertNotIn('\n', msg)
                    self.assertIn(f'HTTP {status}', msg)
                    self.assertIn('Opami Protect API' if kind == 'opami' else 'Azure AI Language', msg)
                    self.assertIn('kept', msg)
                    self.assertIn('run the same command again', msg)
                    self.assertNotIn(KEY, msg)
                    self.assertNotIn('hello', msg)


class NetworkErrors(unittest.TestCase):
    def post(self, exc, service):
        opener = mock.Mock()
        opener.open.side_effect = exc
        with self.assertRaises(SystemExit) as cm:
            systems._post('https://x.example', {'text': 'hello'}, {'K': KEY}, opener=opener, service=service)
        return str(cm.exception)

    def test_could_not_be_reached(self):
        for exc in (TimeoutError(), urllib.error.URLError(ConnectionRefusedError(61, 'refused')),
                    ConnectionResetError(54, 'reset\nby peer')):
            with self.subTest(exc=exc):
                msg = self.post(exc, 'Azure AI Language')
                self.assertNotIn('\n', msg)
                self.assertIn('Azure AI Language could not be reached', msg)
                self.assertIn('kept', msg)
                self.assertIn('run the same command again', msg)
                self.assertNotIn(KEY, msg)
                self.assertNotIn('hello', msg)

    def test_default_service_name(self):
        self.assertTrue(self.post(TimeoutError(), None).startswith('the API could not be reached'))


DOCS = {('s', str(i)): {'set': 's', 'id': str(i), 'text': f'text {i}', 'lang': 'en'} for i in (1, 2, 3)}


class RunEndToEnd(unittest.TestCase):
    system = 'opami-protect'

    def run_cmd(self, path, url):
        args = SimpleNamespace(system=self.system, sets=None, limit=None, output=str(path))
        env = ({'OPAMI_API_URL': url, 'OPAMI_API_KEY': KEY} if self.system == 'opami-protect'
               else {'AZURE_LANGUAGE_ENDPOINT': url, 'AZURE_LANGUAGE_KEY': KEY})
        err = io.StringIO()
        self.err = err
        with mock.patch('opamibench.__main__.load_data', return_value=DOCS), \
                mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(err):
            try:
                cli.cmd_run(args)
            except SystemExit as e:
                return str(e)
        return None

    def test_resume_after_rate_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'out.jsonl'
            srv = Server([200, 429], OPAMI_OK)
            self.addCleanup(srv.close)
            msg = self.run_cmd(path, srv.url)
            self.assertIn('HTTP 429', msg)
            self.assertEqual(len(path.read_text().splitlines()), 1)
            srv2 = Server([200], OPAMI_OK)
            self.addCleanup(srv2.close)
            self.assertIsNone(self.run_cmd(path, srv2.url))
            lines = [json.loads(x) for x in path.read_text().splitlines()]
            self.assertEqual([r['id'] for r in lines], ['1', '2', '3'])
            self.assertEqual([b['text'] for b in srv2.bodies], ['text 2', 'text 3'])

    def test_413_skipped_and_done(self):
        for system, ok in (('opami-protect', OPAMI_OK), ('azure-ai-language', AZURE_OK)):
            with self.subTest(system=system), tempfile.TemporaryDirectory() as tmp:
                self.system = system
                path = Path(tmp) / 'out.jsonl'
                srv = Server([200, 413, 200], ok)
                self.addCleanup(srv.close)
                self.assertIsNone(self.run_cmd(path, srv.url))
                lines = [json.loads(x) for x in path.read_text().splitlines()]
                self.assertEqual(len(lines), 3)
                self.assertEqual(lines[1]['skipped'], 'too long for the API')
                self.assertTrue(self.err.getvalue().rstrip().endswith('(1 skipped)'))
                n = len(srv.bodies)
                self.assertIsNone(self.run_cmd(path, srv.url))
                self.assertEqual(len(srv.bodies), n)
                self.assertTrue(self.err.getvalue().strip().endswith(str(path)))

    def test_resume_after_server_error_and_network_error(self):
        cases = [('503', None), ('timeout', TimeoutError()),
                 ('conn', ConnectionResetError(54, 'reset'))]
        for name, exc in cases:
            for system, ok in (('opami-protect', OPAMI_OK), ('azure-ai-language', AZURE_OK)):
                with self.subTest(case=name, system=system), tempfile.TemporaryDirectory() as tmp:
                    self.system = system
                    path = Path(tmp) / 'out.jsonl'
                    srv = Server([200, 503] if exc is None else [200], ok)
                    self.addCleanup(srv.close)
                    if exc is None:
                        msg = self.run_cmd(path, srv.url)
                    else:
                        real = systems._post
                        calls = []

                        def flaky(*a, **k):
                            calls.append(1)
                            if len(calls) == 2:
                                raise_exc = exc
                                return systems_stop(raise_exc, a, k)
                            return real(*a, **k)
                        with mock.patch('opamibench.systems._post', flaky):
                            msg = self.run_cmd(path, srv.url)
                    self.assertNotIn('\n', msg)
                    self.assertEqual(len(path.read_text().splitlines()), 1)
                    srv2 = Server([200], ok)
                    self.addCleanup(srv2.close)
                    self.assertIsNone(self.run_cmd(path, srv2.url))
                    self.assertEqual([json.loads(x)['id'] for x in path.read_text().splitlines()], ['1', '2', '3'])
                    self.assertEqual(len(srv2.bodies), 2)


def systems_stop(exc, a, k):
    opener = mock.Mock()
    opener.open.side_effect = exc
    k = {**k, 'opener': opener}
    return systems_real_post(*a, **k)


systems_real_post = systems._post


if __name__ == '__main__':
    unittest.main()
