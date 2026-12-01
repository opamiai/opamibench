"""Tests for opamibench/hudoc.py, the court-text loader and run without text. Standard library only, no network.

The DOCX files here are tiny made-up ones; no judgment text is used.
"""
import contextlib
import email.message
import hashlib
import io
import json
import shutil
import ssl
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from opamibench import __main__ as cli
from opamibench import hudoc, score

ROOT = Path(__file__).resolve().parent.parent
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
LABEL_KEYS = ['id', 'set', 'lang', 'gold', 'complete_labels', 'clean_control', 'text_length', 'text_sha256', 'hudoc']


def document(body):
    return f'<?xml version="1.0" encoding="UTF-8"?><w:document {NS}><w:body>{body}</w:body></w:document>'.encode()


def docx(body):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types/>')
        z.writestr('word/document.xml', document(body))
    return buf.getvalue()


def para(*runs):
    return '<w:p>' + ''.join(f'<w:r>{r}</w:r>' for r in runs) + '</w:p>'


def t(text):
    return f'<w:t xml:space="preserve">{text}</w:t>'


def label(doc_id, text, first, last, edits=None, name='legal128'):
    loc = {'url': hudoc.PAGE_URL.format(id=doc_id), 'paragraphs': [first, last]}
    if edits:
        loc['edits'] = edits
    return {'id': doc_id, 'set': name, 'lang': 'en', 'gold': [{'start': 0, 'end': 1, 'type': 'X'}],
            'complete_labels': True, 'clean_control': False, 'text_length': len(text),
            'text_sha256': hudoc.sha256_text(text), 'hudoc': loc}


class Extraction(unittest.TestCase):
    def paras(self, body, runs):
        return hudoc.paragraph_texts(hudoc.document_xml(docx(body)), runs)

    def test_tab_stop_counts_in_legacy_rule_only(self):
        body = ('<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
                f'<w:r>{t("A")}<w:tab/>{t("B")}</w:r></w:p>')
        self.assertEqual(self.paras(body, False), ['\tA\tB'])
        self.assertEqual(self.paras(body, True), ['A\tB'])

    def test_no_break_hyphen(self):
        body = para(t('X') + '<w:noBreakHyphen/>' + t('Y') + '<w:softHyphen/>' + t('Z'))
        self.assertEqual(self.paras(body, False), ['XYZ'])
        self.assertEqual(self.paras(body, True), ['X‑Y­Z'])

    def test_empty_paragraphs_skipped_others_untrimmed(self):
        body = ('<w:p/>' + para(t('   ')) + para(t('  one ')) + para(t('a') + '<w:br/>' + t('b') + '<w:cr/>')
                + para(t(' two ')))
        for runs in (False, True):
            self.assertEqual(self.paras(body, runs), ['  one ', 'a\nb\n', ' two '])

    def test_not_a_docx(self):
        for content in (b'<html>', b'PK\x03\x04broken', self.zip_without_document()):
            with self.assertRaises(ValueError):
                hudoc.document_xml(content)

    def test_document_xml_size_cap(self):
        with mock.patch.object(hudoc, 'MAX_DOCUMENT_XML', 10):
            with self.assertRaisesRegex(ValueError, '50 MB'):
                hudoc.document_xml(docx(para(t('more than ten bytes'))))

    @staticmethod
    def zip_without_document():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('word/other.xml', '<x/>')
        return buf.getvalue()


class Rebuild(unittest.TestCase):
    PARAS = ['aa', 'bb', 'cc', 'dd']

    def test_join_and_edits_from_highest_offset(self):
        # On "bb\ncc": insert x at 3 first, then replace "bb" at 0; ascending order would give "Z\ncxc".
        lab = label('001-000001', 'Z\nxcc', 1, 2, edits=[[0, 'bb', 'Z'], [3, '', 'x']])
        self.assertEqual(hudoc.rebuild_text(lab, self.PARAS, '\n'), 'Z\nxcc')
        lab = label('001-000001', 'bb\n\ncc\n\ndd', 1, 3)
        self.assertEqual(hudoc.rebuild_text(lab, self.PARAS, '\n\n'), 'bb\n\ncc\n\ndd')

    def assert_refused(self, lab, message="HUDOC's text differs from the one we labelled; not written."):
        with self.assertRaises(hudoc.RowError) as cm:
            hudoc.rebuild_text(lab, self.PARAS, '\n')
        self.assertIn('001-000001', str(cm.exception))
        self.assertIn(message, str(cm.exception))

    def test_wrong_sha256(self):
        lab = label('001-000001', 'bb\ncc', 1, 2)
        lab['text_sha256'] = hudoc.sha256_text('bb\ncC')
        self.assert_refused(lab)

    def test_wrong_length(self):
        lab = label('001-000001', 'bb\ncc', 1, 2)
        lab['text_length'] += 1
        self.assert_refused(lab)

    def test_edit_old_missing(self):
        self.assert_refused(label('001-000001', 'bb\ncX', 1, 2, edits=[[4, 'q', 'X']]))
        self.assert_refused(label('001-000001', 'bb\nccX', 1, 2, edits=[[99, '', 'X']]))

    def test_paragraph_range_out_of_bounds(self):
        for first, last in ((1, 4), (-1, 1), (2, 1), (4, 4)):
            self.assert_refused(label('001-000001', 'bb', first, last))

    def test_edit_guard(self):
        new = 'y' * 21
        self.assert_refused(label('001-000001', 'aa' + new, 0, 0, edits=[[2, '', new]]), 'more than 20 characters')
        ok = 'y' * 20
        lab = label('001-000001', 'aa' + ok, 0, 0, edits=[[2, '', ok]])
        self.assertEqual(hudoc.rebuild_text(lab, self.PARAS, '\n'), 'aa' + ok)


class FakeFetcher:
    def __init__(self, files):
        self.files = files
        self.asked = []
        self.requests = self.busy = 0

    def get(self, doc_id):
        self.asked.append(doc_id)
        if doc_id not in self.files:
            raise hudoc.RowError(f'HUDOC no longer has {doc_id}.')
        return self.files[doc_id]


class Sets(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / 'data'
        self.out = self.data / 'hudoc'
        self.data.mkdir()
        body = para(t('Head')) + para(t('Café « one »')) + para(t('two') + '<w:noBreakHyphen/>' + t('x'))
        self.files = {'001-000001': docx(body), '001-000002': docx(para(t('only')))}
        self.labels = [label('001-000001', 'Café « one »\ntwox', 1, 2),
                       label('001-000002', 'only', 0, 0)]
        self.expected = ('{"id": "001-000001", "set": "legal128", "lang": "en", "text": "Café « one »\\ntwox", '
                         '"gold": [{"start": 0, "end": 1, "type": "X"}], "complete_labels": true, "clean_control": false}\n'
                         '{"id": "001-000002", "set": "legal128", "lang": "en", "text": "only", '
                         '"gold": [{"start": 0, "end": 1, "type": "X"}], "complete_labels": true, "clean_control": false}\n'
                         ).encode('utf-8')

    def write_labels(self, labels):
        (self.data / 'legal128.jsonl').write_text(''.join(hudoc.serialise(l) for l in labels), encoding='utf-8')

    def fetch(self, files=None, expected=None):
        self.write_labels(self.labels)
        return hudoc.fetch_set('legal128', FakeFetcher(files or self.files), self.data, self.out,
                               expected or hashlib.sha256(self.expected).hexdigest(), log=io.StringIO())

    def test_written_bytes_match_serialisation_and_key_order(self):
        self.assertEqual(self.fetch(), ('written', []))
        self.assertEqual((self.out / 'legal128.jsonl').read_bytes(), self.expected)
        self.assertFalse((self.out / 'legal128.jsonl.partial').exists())
        self.assertEqual(list(json.loads(self.expected.splitlines()[0])), list(hudoc.FULL_KEYS))

    def test_already_there_is_skipped(self):
        self.fetch()
        fetcher = FakeFetcher(self.files)
        status = hudoc.fetch_set('legal128', fetcher, self.data, self.out,
                                 hashlib.sha256(self.expected).hexdigest(), log=io.StringIO())
        self.assertEqual(status, ('there', []))
        self.assertEqual(fetcher.asked, [])

    def test_one_failed_row_writes_nothing(self):
        self.labels[1]['text_sha256'] = hudoc.sha256_text('other')
        status, failures = self.fetch()
        self.assertEqual(status, 'failed')
        self.assertEqual(failures, ["001-000002: HUDOC's text differs from the one we labelled; not written. "
                                    'Please open an issue.'])
        self.assertFalse(self.out.exists() and any(self.out.iterdir()))

    def test_missing_document_reported_and_others_tried(self):
        fetcher_files = {'001-000002': self.files['001-000002']}
        status, failures = self.fetch(files=fetcher_files)
        self.assertEqual((status, failures), ('failed', ['HUDOC no longer has 001-000001.']))

    def test_whole_file_mismatch_writes_nothing(self):
        status, failures = self.fetch(expected='0' * 64)
        self.assertEqual(status, 'failed')
        self.assertIn('differs from the one we scored', failures[0])
        self.assertFalse((self.out / 'legal128.jsonl').exists())
        self.assertFalse((self.out / 'legal128.jsonl.partial').exists())

    def test_fetch_court_output_and_exit_codes(self):
        self.write_labels(self.labels)
        out, log = io.StringIO(), io.StringIO()
        with mock.patch.dict(hudoc.FILE_SHA256, legal128=hashlib.sha256(self.expected).hexdigest()), \
                mock.patch.object(hudoc, 'Fetcher', lambda cache: FakeFetcher(self.files)):
            code = hudoc.fetch_court(['legal128'], 'unused', self.data, self.out, out=out, log=log)
            self.assertEqual(code, 0)
            lines = out.getvalue().splitlines()
            self.assertEqual(lines[0], 'wrote data/hudoc/legal128.jsonl, 2 documents, checksums ok')
            self.assertEqual(lines[-1], hudoc.CREDIT)
            self.assertIn('(c) ECHR-CEDH, from HUDOC', lines[-1])
            out = io.StringIO()
            self.assertEqual(hudoc.fetch_court(['legal128'], 'unused', self.data, self.out, out=out, log=log), 0)
            self.assertIn('already there', out.getvalue())
        self.labels[0]['text_length'] = 3
        self.write_labels(self.labels)
        (self.out / 'legal128.jsonl').unlink()
        out, log = io.StringIO(), io.StringIO()
        with mock.patch.object(hudoc, 'Fetcher', lambda cache: FakeFetcher(self.files)):
            self.assertEqual(hudoc.fetch_court(['legal128'], 'unused', self.data, self.out, out=out, log=log), 1)
        self.assertIn('001-000001: HUDOC', log.getvalue())
        self.assertEqual(out.getvalue().splitlines()[-1], hudoc.CREDIT)

    def test_bad_arguments_exit_2(self):
        r = subprocess.run([sys.executable, '-m', 'opamibench', 'fetch-court', '--sets', 'gen_multi_a'],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class Response:
    def __init__(self, body):
        self.body = body

    def read(self, n=-1):
        return self.body if n < 0 else self.body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code, retry_after=None):
    headers = email.message.Message()
    if retry_after is not None:
        headers['Retry-After'] = retry_after
    return urllib.error.HTTPError('https://hudoc.example', code, 'error', headers, None)


class Fetch(unittest.TestCase):
    DOCX = docx(para(t('x')))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / 'cache'
        self.requests = []
        self.sleeps = []
        sleep = mock.patch('time.sleep', side_effect=self.sleeps.append)
        sleep.start()
        self.addCleanup(sleep.stop)

    def run_get(self, answers, doc_id='001-000001'):
        answers = list(answers)

        def urlopen(req, timeout=None):
            self.requests.append((req, timeout))
            a = answers.pop(0)
            if isinstance(a, BaseException):
                raise a
            return Response(a)
        fetcher = hudoc.Fetcher(self.cache)
        with mock.patch('urllib.request.urlopen', side_effect=urlopen):
            return fetcher, fetcher.get(doc_id)

    def assert_row_error(self, answers, message, doc_id='001-000001'):
        with self.assertRaises(hudoc.RowError) as cm:
            self.run_get(answers, doc_id)
        self.assertIn(message, str(cm.exception))
        self.assertFalse((self.cache / f'{doc_id}.docx').exists())

    def test_user_agent_timeout_url_and_cache(self):
        fetcher, content = self.run_get([self.DOCX])
        self.assertEqual(content, self.DOCX)
        req, timeout = self.requests[0]
        self.assertEqual(req.get_header('User-agent'), 'opamibench (+https://github.com/opamiai/opamibench)')
        self.assertEqual(timeout, 60)
        self.assertEqual(req.full_url, 'https://hudoc.echr.coe.int/app/conversion/docx/'
                                       '?library=ECHR&id=001-000001&filename=001-000001.docx')
        self.assertEqual((self.cache / '001-000001.docx').read_bytes(), self.DOCX)
        self.assertEqual(self.sleeps, [])
        with mock.patch('urllib.request.urlopen') as urlopen:  # a cached file needs no request
            self.assertEqual(fetcher.get('001-000001'), self.DOCX)
            urlopen.assert_not_called()

    def test_pause_between_network_requests_only(self):
        fetcher = hudoc.Fetcher(self.cache)
        with mock.patch('urllib.request.urlopen', side_effect=lambda req, timeout: Response(self.DOCX)):
            fetcher.get('001-000001')
            fetcher.get('001-000001')  # cache hit: no pause
            fetcher.get('001-000002')
        self.assertEqual(self.sleeps, [1.0])
        self.assertEqual(fetcher.requests, 2)

    def test_429_retry_after(self):
        fetcher, content = self.run_get([http_error(429, '3'), self.DOCX])
        self.assertEqual(content, self.DOCX)
        self.assertEqual(self.sleeps, [3.0])
        self.assertEqual((fetcher.requests, fetcher.busy), (2, 1))

    def test_503_without_retry_after_and_cap(self):
        self.run_get([http_error(503), http_error(503, '999'), self.DOCX])
        self.assertEqual(self.sleeps, [10, 120])

    def test_gives_up_after_five_attempts(self):
        self.assert_row_error([http_error(429, '1')] * 5, 'after 5 attempts')
        self.assertEqual(len(self.requests), 5)

    def test_403(self):
        self.assert_row_error([http_error(403)], 'HUDOC refused the request (403); it may block automated '
                                                 'downloads from your network. Try again later or from another network.')

    def test_404(self):
        self.assert_row_error([http_error(404)], 'HUDOC no longer has 001-000001.')

    def test_non_docx_body_not_cached(self):
        self.assert_row_error([b'<html>blocked</html>'], 'not cached')
        self.assert_row_error([b'PK not a zip'], 'not cached')

    def test_download_size_cap(self):
        with mock.patch.object(hudoc, 'MAX_DOWNLOAD', 10):
            self.assert_row_error([self.DOCX], 'more than 10 MB')

    def test_bad_id_makes_no_request(self):
        for bad in ('001-12345', '002-123456', '001-1234567', '001-123456\n', '../001-123456'):
            self.assert_row_error([], 'not a HUDOC id', bad)
        self.assertEqual(self.requests, [])

    def test_other_network_error_names_row(self):
        self.assert_row_error([urllib.error.URLError('connection reset')], '001-000001: network error')
        self.assert_row_error([TimeoutError('timed out')], '001-000001: network error')

    def test_ssl_verification_error(self):
        for e in (urllib.error.URLError(ssl.SSLCertVerificationError(1, 'certificate verify failed')),
                  ssl.SSLCertVerificationError(1, 'certificate verify failed')):
            with self.assertRaises(hudoc.StopFetch) as cm:
                self.run_get([e])
            self.assertEqual(str(cm.exception), hudoc.CERT_MESSAGE)

    def test_ssl_error_stops_fetch_court(self):
        tmp = Path(self.cache).parent
        (tmp / 'legal128.jsonl').write_text(hudoc.serialise(label('001-000001', 'x', 0, 0)), encoding='utf-8')
        out, log = io.StringIO(), io.StringIO()
        err = urllib.error.URLError(ssl.SSLCertVerificationError(1, 'certificate verify failed'))
        with mock.patch('urllib.request.urlopen', side_effect=err):
            code = hudoc.fetch_court(['legal128'], self.cache, tmp, tmp / 'hudoc', out=out, log=log)
        self.assertEqual(code, 1)
        self.assertIn('Install Certificates.command', log.getvalue())
        self.assertFalse((tmp / 'hudoc').exists())

    def test_broken_cached_file_fetched_again(self):
        self.cache.mkdir()
        (self.cache / '001-000001.docx').write_bytes(b'PK broken')
        _, content = self.run_get([self.DOCX])
        self.assertEqual(content, self.DOCX)
        self.assertEqual((self.cache / '001-000001.docx').read_bytes(), self.DOCX)

    def test_retry_after_date(self):
        self.assertEqual(hudoc.retry_after({'Retry-After': 'Wed, 21 Oct 2015 07:28:00 GMT'}, 3), 30)
        self.assertEqual(hudoc.retry_after({'Retry-After': 'soon'}, 2), 20)


class ShippedFiles(unittest.TestCase):
    SIZES = {'legal128': 128, 'echr_judgments_120': 120}

    def rows(self, name):
        return hudoc.read_jsonl(ROOT / 'data' / f'{name}.jsonl')

    def test_label_rows(self):
        for name, n in self.SIZES.items():
            raw = (ROOT / 'data' / f'{name}.jsonl').read_text(encoding='utf-8').splitlines(keepends=True)
            rows = self.rows(name)
            self.assertEqual(len(rows), n, name)
            for line, r in zip(raw, rows):
                self.assertNotIn('text', r, r['id'])
                self.assertEqual(list(r), LABEL_KEYS, r['id'])
                self.assertEqual(hudoc.serialise(r), line, r['id'])
                self.assertEqual(r['set'], name)
                self.assertRegex(r['id'], r'^001-\d{6}\Z')
                self.assertIs(type(r['text_length']), int)
                self.assertGreater(r['text_length'], 0)
                self.assertRegex(r['text_sha256'], r'^[0-9a-f]{64}\Z')
                loc = r['hudoc']
                self.assertEqual(loc['url'], f"https://hudoc.echr.coe.int/eng?i={r['id']}")
                first, last = loc['paragraphs']
                self.assertTrue(type(first) is int and type(last) is int and 0 <= first <= last, r['id'])
                self.assertLessEqual(set(loc), {'url', 'paragraphs', 'edits'})
                self.assertLessEqual(hudoc.edit_size(loc.get('edits', [])), hudoc.EDIT_GUARD, r['id'])

    def test_no_id_in_both_sets(self):
        a, b = ({r['id'] for r in self.rows(n)} for n in self.SIZES)
        self.assertEqual(a & b, set())

    def test_ids_match_predictions(self):
        ids = {name: [r['id'] for r in self.rows(name)] for name in self.SIZES}
        for path in sorted((ROOT / 'predictions').glob('*.jsonl')):
            seen = {name: [] for name in self.SIZES}
            for r in hudoc.read_jsonl(path):
                if r['set'] in seen:
                    seen[r['set']].append(r['id'])
            for name in self.SIZES:
                if seen[name]:
                    self.assertEqual(sorted(seen[name]), sorted(ids[name]), f'{path.name} {name}')

    def test_constants(self):
        self.assertEqual(set(hudoc.FILE_SHA256), set(hudoc.COURT_SETS))
        for v in hudoc.FILE_SHA256.values():
            self.assertRegex(v, r'^[0-9a-f]{64}\Z')


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True)


@unittest.skipUnless(shutil.which('git') and git('rev-parse', '--is-inside-work-tree').stdout.strip() == 'true',
                     'not a git checkout')
class Tracked(unittest.TestCase):
    def test_no_fetched_file_tracked(self):
        self.assertEqual(git('ls-files', 'data/hudoc', '.hudoc-cache').stdout, '')

    def test_fetched_paths_ignored(self):
        for path in ('data/hudoc/legal128.jsonl', 'data/hudoc/echr_judgments_120.jsonl.partial',
                     '.hudoc-cache/001-000001.docx'):
            self.assertEqual(git('check-ignore', '-q', '--no-index', path).returncode, 0, path)

    def test_no_tracked_court_row_has_text(self):
        files = git('ls-files', '-z', '--', '*.jsonl').stdout.split('\0')
        for name in filter(None, files):
            with open(ROOT / name, encoding='utf-8') as f:
                for n, line in enumerate(f, 1):
                    if '"001-' not in line or '"text"' not in line:
                        continue
                    r = json.loads(line)
                    if isinstance(r, dict) and str(r.get('id', '')).startswith('001-'):
                        self.assertNotIn('text', r, f'{name}:{n}')


class RunWithoutText(unittest.TestCase):
    def test_run_stops_with_fetch_message(self):
        docs = {('legal128', '001-000001'): {'set': 'legal128', 'id': '001-000001', 'lang': 'en', 'text_length': 5},
                ('gen', '1'): {'set': 'gen', 'id': '1', 'lang': 'en', 'text': 'hello'}}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'out.jsonl'
            out.write_bytes(b'{"set": "gen", "id": "1", "spans": []}\n{"set": "gen", "id": "2", "sp')
            before = out.read_bytes()
            err = io.StringIO()
            with mock.patch('opamibench.__main__.load_data', return_value=docs), \
                    mock.patch('opamibench.systems.load_system') as load_system, \
                    contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                cli.cmd_run(SimpleNamespace(system='fake', sets=None, limit=None, output=str(out), public=None))
            self.assertEqual(cm.exception.code, 2)
            load_system.assert_not_called()
            self.assertEqual(out.read_bytes(), before)
        self.assertIn('legal128 and echr_judgments_120 ship without their texts (see README). '
                      'Fetch them first: python -m opamibench fetch-court, or leave them out with --sets',
                      err.getvalue())


class Loader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.texts = {'001-000001': 'first text', '001-000002': 'second text'}
        self.labels = [label(i, x, 0, 0) for i, x in self.texts.items()]
        (self.data / 'legal128.jsonl').write_text(''.join(hudoc.serialise(l) for l in self.labels), encoding='utf-8')
        patch = mock.patch.object(score, 'DATA', self.data)
        patch.start()
        self.addCleanup(patch.stop)

    def write_fetched(self, items):
        (self.data / 'hudoc').mkdir(exist_ok=True)
        rows = [hudoc.full_row(l, text) for l, text in items]
        (self.data / 'hudoc' / 'legal128.jsonl').write_text(''.join(map(hudoc.serialise, rows)), encoding='utf-8')

    def test_without_fetched_file_no_text(self):
        docs = score.load_data(['legal128'])
        self.assertEqual(len(docs), 2)
        self.assertTrue(all('text' not in d for d in docs.values()))

    def test_merges_fetched_text(self):
        self.write_fetched([(l, self.texts[l['id']]) for l in self.labels])
        docs = score.load_data(['legal128'])
        self.assertEqual({k[1]: d['text'] for k, d in docs.items()}, self.texts)

    def assert_mismatch(self):
        with self.assertRaises(ValueError) as cm:
            score.load_data(['legal128'])
        self.assertEqual(str(cm.exception), 'data/hudoc/legal128.jsonl does not match data/legal128.jsonl; '
                                             'run python -m opamibench fetch-court again')

    def test_changed_text(self):
        self.write_fetched([(self.labels[0], 'first texT'), (self.labels[1], self.texts['001-000002'])])
        self.assert_mismatch()

    def test_changed_length(self):
        self.write_fetched([(self.labels[0], 'first text!'), (self.labels[1], self.texts['001-000002'])])
        self.assert_mismatch()

    def test_missing_id(self):
        self.write_fetched([(self.labels[0], self.texts['001-000001'])])
        self.assert_mismatch()

    def test_extra_id(self):
        extra = label('001-000003', 'third', 0, 0)
        self.write_fetched([(l, self.texts[l['id']]) for l in self.labels] + [(extra, 'third')])
        self.assert_mismatch()

    def test_other_order(self):
        self.write_fetched([(l, self.texts[l['id']]) for l in reversed(self.labels)])
        self.assert_mismatch()


class ScoreWithoutText(unittest.TestCase):
    def test_text_length_used_when_text_absent(self):
        doc = {'set': 's', 'id': '1', 'lang': 'en', 'gold': [{'start': 0, 'end': 4, 'type': 'X'}],
               'complete_labels': True, 'clean_control': False}
        preds = {('s', '1'): {'set': 's', 'id': '1', 'spans': [[0, 4]]}}
        with_text = score.score(preds, {('s', '1'): {**doc, 'text': 'x' * 20}})
        with_length = score.score(preds, {('s', '1'): {**doc, 'text_length': 20}})
        self.assertEqual(with_text, with_length)
        self.assertEqual(with_length[0]['counts']['n_chars'], 20)


if __name__ == '__main__':
    unittest.main()
