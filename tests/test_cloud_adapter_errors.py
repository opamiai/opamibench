"""google-dlp and aws-comprehend stop with one line on refused credentials, a rate limit, or a missing region or
credentials. Standard library only; google-auth, requests, boto3 and botocore are replaced by fakes in sys.modules."""
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from opamibench import __main__ as cli
from opamibench import systems
from opamibench.systems import system_config

SECRET = 'SECRETTEXT'


class FakeHTTPError(Exception):
    pass


class FakeResponse:
    def __init__(self, status):
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise FakeHTTPError(self.status_code)

    def json(self):
        return {'result': {'findings': []}}


def dlp_modules(statuses, calls):
    """Fake google modules; each post returns the next status (the last repeats)."""
    queue = list(statuses)

    class AuthorizedSession:
        def __init__(self, creds):
            pass

        def post(self, url, json=None, timeout=None):
            calls.append(json['item']['value'])
            return FakeResponse(queue.pop(0) if len(queue) > 1 else queue[0])

    google, auth = types.ModuleType('google'), types.ModuleType('google.auth')
    transport = types.ModuleType('google.auth.transport')
    treq = types.ModuleType('google.auth.transport.requests')
    auth.default = lambda scopes=None: (object(), None)
    treq.AuthorizedSession = AuthorizedSession
    google.auth, auth.transport, transport.requests = auth, transport, treq
    return {'google': google, 'google.auth': auth, 'google.auth.transport': transport,
            'google.auth.transport.requests': treq}


class ClientError(Exception):
    def __init__(self, response, operation):
        super().__init__('fake client error')
        self.response = response


class NoCredentialsError(Exception):
    pass


class NoRegionError(Exception):
    pass


def aws_modules(effects, region_error=False):
    """Fake boto3 and botocore; each detect_pii_entities call raises or returns the next effect (the last repeats)."""
    queue = list(effects)

    class Client:
        def detect_pii_entities(self, Text, LanguageCode):
            e = queue.pop(0) if len(queue) > 1 else queue[0]
            if e is None:
                return {'Entities': []}
            raise e

    def client(name):
        if region_error:
            raise NoRegionError()
        return Client()

    boto3 = types.ModuleType('boto3')
    boto3.client = client
    botocore, exc = types.ModuleType('botocore'), types.ModuleType('botocore.exceptions')
    exc.ClientError, exc.NoCredentialsError, exc.NoRegionError = ClientError, NoCredentialsError, NoRegionError
    botocore.exceptions = exc
    return {'boto3': boto3, 'botocore': botocore, 'botocore.exceptions': exc}


def client_error(code, message='secret-message-XYZ'):
    return ClientError({'Error': {'Code': code, 'Message': message}, 'ResponseMetadata': {'RequestId': 'req-ID-777'}},
                       'DetectPiiEntities')


def stop_message(case, func, *args):
    """Run func; return the SystemExit text, failing if nothing stops the run."""
    with case.assertRaises(SystemExit) as cm:
        func(*args)
    return str(cm.exception)


class DlpTests(unittest.TestCase):
    def predict(self, status):
        calls = []
        env = {'GOOGLE_CLOUD_PROJECT': 'proj-1'}
        with mock.patch.dict(sys.modules, dlp_modules([status], calls)), mock.patch.dict(os.environ, env, clear=True):
            predict = systems.load_system('google-dlp')
            return stop_message(self, predict, f'some text {SECRET}', 'en')

    def test_refused_and_rate_limit(self):
        for code in (401, 403):
            msg = self.predict(code)
            self.assertEqual(msg, f'Google Cloud DLP refused the credentials (HTTP {code}). Check application-default '
                                  'credentials, GOOGLE_CLOUD_PROJECT and that the DLP API is enabled, then run the same '
                                  'command again.')
            self.assertNotIn('\n', msg)
            self.assertNotIn(SECRET, msg)
        msg = self.predict(429)
        self.assertEqual(msg, 'Google Cloud DLP rate limit hit (HTTP 429). Lines already written are kept; '
                              'run the same command again to resume.')
        self.assertNotIn(SECRET, msg)

    def test_other_codes_unchanged(self):
        for code in (400, 500):
            calls = []
            with mock.patch.dict(sys.modules, dlp_modules([code], calls)), \
                    mock.patch.dict(os.environ, {'GOOGLE_CLOUD_PROJECT': 'p'}, clear=True):
                predict = systems.load_system('google-dlp')
                with self.assertRaises(FakeHTTPError):
                    predict('text', 'en')

    def test_ok(self):
        with mock.patch.dict(sys.modules, dlp_modules([200], [])), \
                mock.patch.dict(os.environ, {'GOOGLE_CLOUD_PROJECT': 'p'}, clear=True):
            self.assertEqual(systems.load_system('google-dlp')('text', 'en'), [])


class ComprehendTests(unittest.TestCase):
    def load(self, effects, **kw):
        with mock.patch.dict(sys.modules, aws_modules(effects, **kw)):
            return systems.load_system('aws-comprehend')

    def test_client_error_codes(self):
        rate = ('Amazon Comprehend rate limit hit ({}). Lines already written are kept; '
                'run the same command again to resume.')
        expected = {
            'ThrottlingException': rate.format('ThrottlingException'),
            'TooManyRequestsException': rate.format('TooManyRequestsException'),
            'AccessDeniedException': 'Amazon Comprehend refused the credentials (AccessDeniedException). Check that the '
                                     'AWS identity in use is allowed comprehend:DetectPiiEntities, then run the same '
                                     'command again.',
            'UnrecognizedClientException': 'Amazon Comprehend refused the credentials (UnrecognizedClientException). '
                                           'Check AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and AWS_SESSION_TOKEN, or '
                                           'AWS_PROFILE, then run the same command again.',
        }
        for code, line in expected.items():
            predict = self.load([client_error(code)])
            msg = stop_message(self, predict, f'hello {SECRET}', 'en')
            self.assertEqual(msg, line)
            self.assertNotIn('\n', msg)
            for bad in ('secret-message-XYZ', 'req-ID-777', SECRET):
                self.assertNotIn(bad, msg)

    def test_other_codes_reraise(self):
        predict = self.load([client_error('ValidationException')])
        with self.assertRaises(ClientError):
            predict('text', 'en')
        predict = self.load([ClientError({}, 'DetectPiiEntities')])
        with self.assertRaises(ClientError):
            predict('text', 'en')

    def test_no_region_at_client(self):
        with mock.patch.dict(sys.modules, aws_modules([None], region_error=True)):
            msg = stop_message(self, systems.load_system, 'aws-comprehend')
        self.assertEqual(msg, systems._AWS_NO_REGION)
        self.assertTrue(msg.startswith('aws-comprehend needs an AWS region.'))

    def test_no_region_and_credentials_in_predict(self):
        msg = stop_message(self, self.load([NoRegionError()]), 'text', 'en')
        self.assertEqual(msg, systems._AWS_NO_REGION)
        msg = stop_message(self, self.load([NoCredentialsError()]), 'text', 'en')
        self.assertEqual(msg, systems._AWS_NO_CREDENTIALS)
        self.assertTrue(msg.startswith('aws-comprehend found no AWS credentials.'))


DOCS = {('s', str(i)): {'set': 's', 'id': str(i), 'text': f'text {i}', 'lang': 'en'} for i in (1, 2, 3)}


class RunEndToEnd(unittest.TestCase):
    def run_cmd(self, system, path, modules, env):
        args = SimpleNamespace(system=system, sets=None, limit=None, output=str(path))
        with mock.patch('opamibench.__main__.load_data', return_value=DOCS), \
                mock.patch.dict(sys.modules, modules), mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                cli.cmd_run(args)
            except SystemExit as e:
                return str(e)
        return None

    def test_dlp_resume(self):
        cfg = system_config('google-dlp')
        per_doc = -(-len(cfg['info_types']) // cfg['info_types_per_request'])
        env = {'GOOGLE_CLOUD_PROJECT': 'proj-1'}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'out.jsonl'
            calls = []
            msg = self.run_cmd('google-dlp', path, dlp_modules([200] * (per_doc * 1 + per_doc - 1) + [429], calls), env)
            self.assertIn('HTTP 429', msg)
            self.assertEqual(len(path.read_text().splitlines()), 1)
            calls2 = []
            self.assertIsNone(self.run_cmd('google-dlp', path, dlp_modules([200], calls2), env))
            ids = [json.loads(x)['id'] for x in path.read_text().splitlines()]
            self.assertEqual(sorted(ids), ['1', '2', '3'])
            self.assertEqual(len(calls2), per_doc * 2)
            self.assertNotIn('text 1', calls2)

    def test_comprehend_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'out.jsonl'
            msg = self.run_cmd('aws-comprehend', path, aws_modules([None, client_error('ThrottlingException')]), {})
            self.assertIn('ThrottlingException', msg)
            self.assertEqual(len(path.read_text().splitlines()), 1)
            self.assertIsNone(self.run_cmd('aws-comprehend', path, aws_modules([None]), {}))
            self.assertEqual(len(path.read_text().splitlines()), 3)


if __name__ == '__main__':
    unittest.main()
