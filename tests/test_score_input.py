"""Run: python -m unittest discover tests  (stdlib only)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from opamibench.score import EXPECTED_LINE, SETS, check_predictions, load_data, read_predictions

ROOT = Path(__file__).resolve().parent.parent
DOCS = load_data(SETS)


def doc_of(name, lang=None):
    return next(k for k, d in DOCS.items() if k[0] == name and (lang is None or d['lang'] == lang))


def length(key):
    d = DOCS[key]
    return len(d['text']) if 'text' in d else d['text_length']


def run_score(rows, *extra):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'sys.jsonl'
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        out = Path(tmp) / 'out.json'
        p = subprocess.run([sys.executable, '-m', 'opamibench', 'score', str(path), '--json', str(out), *extra],
                           cwd=ROOT, capture_output=True, text=True)
        return p, path, (json.loads(out.read_text()) if out.exists() else None)


def row(key, spans):
    return {'set': key[0], 'id': key[1], 'spans': spans}


class CheckPredictions(unittest.TestCase):
    def check(self, rows):
        preds = {(r['set'], r['id']): r for r in rows}
        return check_predictions('f.jsonl', preds, DOCS)

    def test_good_file_returns_none(self):
        k = doc_of('clean16')
        self.assertIsNone(self.check([row(k, [[0, 1]])]))

    def test_unknown_set(self):
        with self.assertRaises(ValueError) as cm:
            self.check([{'set': 'nope', 'id': 1, 'spans': []}])
        self.assertEqual(str(cm.exception),
                         "f.jsonl: 1 predictions match no OpamiBench document, e.g. set 'nope', id 1")

    def test_unknown_id_mixed_types(self):
        k = doc_of('clean16')
        rows = [row(k, []), {'set': k[0], 'id': 7, 'spans': []}, {'set': k[0], 'id': 'zz', 'spans': []}]
        with self.assertRaises(ValueError) as cm:
            self.check(rows)
        self.assertEqual(str(cm.exception), "f.jsonl: 2 predictions match no OpamiBench document, "
                         f"e.g. set {k[0]!r}, id 'zz'")

    def test_unknown_comes_before_bad_span(self):
        k = doc_of('clean16')
        with self.assertRaises(ValueError) as cm:
            self.check([row(k, [[5, 5]]), {'set': 'nope', 'id': 1}])
        self.assertIn('match no OpamiBench document', str(cm.exception))

    def test_bad_spans(self):
        k = doc_of('clean16')
        n = length(k)
        for bad in ([0, n + 1], [3, 3], [0.0, 5.0], [True, 5], [0, 1, 2]):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as cm:
                self.check([row(k, [[0, 1], bad])])
            self.assertEqual(str(cm.exception),
                             f"f.jsonl: bad span {bad!r} in set {k[0]!r}, id {k[1]!r}: a span is "
                             f"[start, end], two ints with 0 <= start < end <= {n}")

    def test_spans_not_a_list(self):
        k = doc_of('clean16')
        with self.assertRaises(ValueError) as cm:
            self.check([row(k, 'abc')])
        self.assertIn("bad span 'abc'", str(cm.exception))

    def test_rows_without_spans_are_not_checked(self):
        k = doc_of('clean16')
        self.assertIsNone(self.check([{'set': k[0], 'id': k[1], 'skipped': 'too long'}]))

    def test_court_set_uses_text_length(self):
        # A court row without a text, whether or not data/hudoc/ exists.
        with open(ROOT / 'data' / 'legal128.jsonl') as f:
            raw = json.loads(f.readline())
        n = raw['text_length']
        k = (raw['set'], raw['id'])
        docs = {k: {'lang': raw['lang'], 'text_length': n}}
        preds = lambda spans: {k: row(k, spans)}
        self.assertIsNone(check_predictions('f.jsonl', preds([[0, n]]), docs))
        with self.assertRaises(ValueError) as cm:
            check_predictions('f.jsonl', preds([[0, n + 1]]), docs)
        self.assertIn(f'<= {n}', str(cm.exception))


class Command(unittest.TestCase):
    def test_bad_span_outside_sets_still_stops(self):
        a, b = doc_of('clean16'), doc_of('ai4p128')
        p, path, out = run_score([row(a, [[0, 1]]), row(b, [[0, 0]])], '--sets', 'clean16')
        self.assertEqual(p.returncode, 1)
        self.assertIsNone(out)
        self.assertIn(f'{path}: bad span [0, 0] in set {b[0]!r}', p.stderr)
        self.assertNotIn('Traceback', p.stderr)

    def test_unknown_id_stops_with_one_line(self):
        p, path, _ = run_score([{'set': 'clean16', 'id': 'nope', 'spans': []}])
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stderr.strip(),
                         f"{path}: 1 predictions match no OpamiBench document, e.g. set 'clean16', id 'nope'")

    def test_one_row_per_set_with_narrowing(self):
        rows = [row(doc_of(s, 'en' if s == 'clean16' else None), []) for s in SETS]
        p, _, out = run_score(rows, '--sets', 'clean16', '--lang', 'en')
        self.assertEqual(p.returncode, 0, p.stderr)
        (name, result), = out.items()
        self.assertEqual({r['set'] for r in result}, {'clean16', 'pooled'})

    def run_raw(self, main_bytes, same_bytes=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sys.jsonl'
            path.write_bytes(main_bytes)
            out = Path(tmp) / 'out.json'
            argv = [sys.executable, '-m', 'opamibench', 'score', str(path), '--json', str(out)]
            same = Path(tmp) / 'same.jsonl'
            if same_bytes is not None:
                same.write_bytes(same_bytes)
                argv += ['--same-docs-as', str(same)]
            p = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
            return p, path, same, out.exists()

    def assert_one_line(self, p, prefix, wrote):
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout, '')
        self.assertFalse(wrote)
        self.assertNotIn('Traceback', p.stderr)
        lines = p.stderr.splitlines()
        self.assertEqual(len(lines), 1, p.stderr)
        self.assertTrue(lines[0].startswith(prefix), lines[0])

    def test_not_json_stops_with_one_line(self):
        good = json.dumps({'set': 'clean16', 'id': 'x', 'spans': []}) + '\n'
        p, path, _, wrote = self.run_raw((good + 'plain text\n').encode())
        self.assert_one_line(p, f'{path}:2: this line cannot be read as JSON (', wrote)

    def test_row_without_id_stops_with_one_line(self):
        p, path, _, wrote = self.run_raw(b'{"set": "clean16", "spans": []}\n')
        self.assert_one_line(p, f'{path}:1: this line is not an object with "set" and "id"; ', wrote)

    def test_duplicate_stops_with_one_line(self):
        line = json.dumps({'set': 'clean16', 'id': 'x', 'spans': []}) + '\n'
        p, path, _, wrote = self.run_raw((line + '\n' + line).encode())
        self.assert_one_line(p, f'{path}:3: duplicate prediction for ', wrote)

    def test_bad_same_docs_file_names_that_file(self):
        k = doc_of('clean16')
        good = (json.dumps(row(k, [])) + '\n').encode()
        p, _, same, wrote = self.run_raw(good, b'{"id": 1}\n')
        self.assert_one_line(p, f'{same}:1: this line is not an object', wrote)

    def test_readable_same_docs_file_is_only_a_filter(self):
        k = doc_of('clean16')
        good = (json.dumps(row(k, [])) + '\n').encode()
        ref = (json.dumps({'set': 'nope', 'id': 1, 'spans': []}) + '\n'
               + json.dumps(row(k, [[0, 0]])) + '\n').encode()
        p, _, _, wrote = self.run_raw(good, ref)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(wrote)


class ReadPredictions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / 'p.jsonl')

    def read(self, data):
        Path(self.path).write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))
        return read_predictions(self.path)

    def fails(self, data):
        with self.assertRaises(ValueError) as cm:
            self.read(data)
        return str(cm.exception)

    def test_good_file_with_blank_line_and_crlf(self):
        a = {'set': 's', 'id': 1, 'spans': [[0, 1]]}
        b = {'set': 's', 'id': 'two', 'skipped': 'x'}
        preds = self.read(json.dumps(a) + '\r\n\r\n' + json.dumps(b) + '\r\n')
        self.assertEqual(list(preds.items()), [(('s', 1), a), (('s', 'two'), b)])

    def test_no_final_newline(self):
        a = {'set': 's', 'id': 1, 'spans': []}
        self.assertEqual(self.read(json.dumps(a)), {('s', 1): a})

    def test_not_utf8(self):
        self.assertEqual(self.fails(b'{"set": "s", "id": 1}\n\xff\xfe\n'),
                         f'{self.path}:2: this line is not UTF-8 text')

    def check_json_message(self, data, n=1):
        msg = self.fails(data)
        self.assertTrue(msg.startswith(f'{self.path}:{n}: this line cannot be read as JSON ('), msg)
        self.assertTrue(msg.endswith('); ' + EXPECTED_LINE), msg)

    def test_plain_text(self):
        self.check_json_message('hello\n')

    def test_cut_short_line(self):
        self.check_json_message('{"set": "s", "id": 1, "spa')

    def test_two_objects_on_one_line(self):
        self.check_json_message('{"set": "s", "id": 1} {"set": "s", "id": 2}\n')

    def test_json_decode_error_reason_has_column(self):
        self.assertIn(', column 1); ', self.fails('hello\n'))

    def test_deep_brackets(self):
        self.check_json_message('[' * 100000 + '\n')

    def test_not_an_object_with_set_and_id(self):
        for line in ('[1, 2]', '"text"', '5', 'null', '{"id": 1}', '{"set": "s"}'):
            with self.subTest(line=line):
                self.assertEqual(self.fails(line + '\n'),
                                 f'{self.path}:1: this line is not an object with "set" and "id"; {EXPECTED_LINE}')

    def test_list_or_object_as_set_or_id(self):
        for line in ('{"set": "s", "id": [1]}', '{"set": "s", "id": {"a": 1}}', '{"set": ["s"], "id": 1}'):
            with self.subTest(line=line):
                self.assertEqual(self.fails(line + '\n'),
                                 f'{self.path}:1: "set" and "id" must not be a list or an object')

    def test_duplicate_names_second_line_counting_blanks(self):
        line = '{"set": "s", "id": "a"}\n'
        self.assertEqual(self.fails(line + '\n' + line), f"{self.path}:3: duplicate prediction for ('s', 'a')")

    def test_first_bad_line_is_named(self):
        self.assertEqual(self.fails('{"set": "s", "id": 1}\nnot json\n[1]\n').split(' (')[0],
                         f'{self.path}:2: this line cannot be read as JSON')


class ShippedFiles(unittest.TestCase):
    def files(self):
        return (sorted((ROOT / 'predictions').glob('*.jsonl'))
                + sorted((ROOT / 'predictions' / 'public').glob('*/*.jsonl')))

    def test_every_file_reads_and_spans_are_good(self):
        files = self.files()
        self.assertTrue(files)
        for path in files:
            with self.subTest(path=str(path.relative_to(ROOT))):
                preds = read_predictions(path)
                public = path.parent.parent.name == 'public'
                for (s, _), r in preds.items():
                    if public:
                        self.assertEqual(s, path.parent.name)
                    for span in r.get('spans', []):
                        self.assertTrue(isinstance(span, list) and len(span) == 2
                                        and all(type(x) is int for x in span) and 0 <= span[0] < span[1], span)


if __name__ == '__main__':
    unittest.main()
