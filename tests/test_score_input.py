"""Run: python -m unittest discover tests  (stdlib only)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from opamibench.score import SETS, check_predictions, load_data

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


if __name__ == '__main__':
    unittest.main()
