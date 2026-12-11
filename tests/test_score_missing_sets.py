"""A requested set with no prediction rows is a partial row, and the pooled rows are partial.

Stdlib only, synthetic documents, temp files. cmd_score reads the real data through
load_data, so the CLI tests patch it with a small fixture and a three-set SETS.
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opamibench import __main__ as cli
from opamibench.score import score

FAKE_SETS = ('clean16', 'alpha', 'beta')


def doc(set_name, i, lang='en'):
    return {'set': set_name, 'id': i, 'lang': lang, 'text': 'Ann Lee met Bob',
            'gold': [{'start': 0, 'end': 7, 'type': 'person'}],
            'clean_control': False, 'complete_labels': True}


DOCS = {}
for _s, _rows in (('clean16', [('c1', 'en'), ('c2', 'de')]),
                  ('alpha', [('a1', 'en'), ('a2', 'en'), ('a3', 'de')]),
                  ('beta', [('b1', 'de')])):
    for _i, _l in _rows:
        DOCS[(_s, _i)] = doc(_s, _i, _l)

CLEAN16_ROWS = [{'set': 'clean16', 'id': 'c1', 'spans': [[0, 7]]},
                {'set': 'clean16', 'id': 'c2', 'spans': [[0, 7]]}]


def run_cli(rows, *extra):
    """Score a file holding rows with the CLI; returns the rows it wrote with --json."""
    with tempfile.TemporaryDirectory() as tmp:
        pred = Path(tmp) / 'sys.jsonl'
        pred.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        out = Path(tmp) / 'out.json'
        argv = ['opamibench', 'score', str(pred), '--json', str(out), *extra]
        with mock.patch.object(cli, 'load_data', lambda sets=FAKE_SETS: DOCS), \
                mock.patch.object(cli, 'SETS', FAKE_SETS), \
                mock.patch.object(sys, 'argv', argv), \
                contextlib.redirect_stdout(io.StringIO()):
            cli.main()
        return json.loads(out.read_text())['sys']


def find(rows, set_name, group='all'):
    return next((r for r in rows if r['set'] == set_name and r['language_group'] == group), None)


class MissingSets(unittest.TestCase):
    def test_unrequested_sets_are_partial_rows(self):
        rows = run_cli(CLEAN16_ROWS)
        self.assertEqual(find(rows, 'pooled')['status'], 'partial')
        self.assertEqual(find(rows, 'clean16')['status'], 'complete')
        for name, n in (('alpha', 3), ('beta', 1)):
            r = find(rows, name)
            self.assertEqual((r['n_docs'], r['expected_docs'], r['status']), (0, n, 'partial'))

    def test_sets_option_narrows_the_request(self):
        rows = run_cli(CLEAN16_ROWS, '--sets', 'clean16')
        self.assertEqual({r['set'] for r in rows}, {'clean16', 'pooled'})
        self.assertEqual(find(rows, 'pooled')['status'], 'complete')

    def test_lang_drops_sets_without_that_language(self):
        rows = run_cli(CLEAN16_ROWS, '--lang', 'en')
        self.assertIsNone(find(rows, 'beta'))
        self.assertEqual(find(rows, 'alpha')['expected_docs'], 2)
        self.assertEqual(find(rows, 'pooled')['status'], 'partial')

    def test_empty_file_does_not_crash(self):
        rows = run_cli([])
        pooled = find(rows, 'pooled')
        self.assertEqual((pooled['n_docs'], pooled['status']), (0, 'partial'))
        self.assertIsNone(pooled['fully_hidden_share'])

    def test_score_function_scores_every_set_in_docs(self):
        rows = score({}, DOCS)
        self.assertEqual({r['set'] for r in rows}, set(FAKE_SETS) | {'pooled'})
        self.assertTrue(all(r['status'] == 'partial' for r in rows))


if __name__ == '__main__':
    unittest.main()
