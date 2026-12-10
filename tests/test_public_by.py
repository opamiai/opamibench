"""score --public --by lang,type: a hand-counted fixture, the skipped-document rule and the argument errors.

Stdlib only. Fabricated texts, no real set.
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
from opamibench import public
from opamibench.public import PUBLIC_SETS, gold_flags, count_public, score_by

SET = 'fx'
T = 'x' * 20
# Redact rule. Documents (hand counted):
#  d1 en: name [0,5) hidden; id [10,15) missed.                      mask [0,5)
#  d2 pt: name [0,4) half masked (overlap only); name [6,10) hidden. mask [0,2) [6,10)
#  d3 en: id [2,6), skipped by the system.
DOCS = {
    (SET, 'd1'): {'set': SET, 'id': 'd1', 'lang': 'en', 'text': T,
                  'gold': [{'start': 0, 'end': 5, 'type': 'name'}, {'start': 10, 'end': 15, 'type': 'id'}]},
    (SET, 'd2'): {'set': SET, 'id': 'd2', 'lang': 'pt', 'text': T,
                  'gold': [{'start': 0, 'end': 4, 'type': 'name'}, {'start': 6, 'end': 10, 'type': 'name'}]},
    (SET, 'd3'): {'set': SET, 'id': 'd3', 'lang': 'en', 'text': T, 'gold': [{'start': 2, 'end': 6, 'type': 'id'}]},
}
PREDS = {(SET, 'd1'): {'spans': [[0, 5]]}, (SET, 'd2'): {'spans': [[0, 2], [6, 10]]},
         (SET, 'd3'): {'skipped': 'unsupported'}}
SPEC = {'name': 'Fixture', 'rule': 'redact', 'folder': 'fx', 'files': {}, 'labels': ['name', 'id']}


def load_fx(folder, set_id):
    return iter(())


class By(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(PUBLIC_SETS, {SET: SPEC})
        p.start()
        self.addCleanup(p.stop)

    def rows(self, docs=DOCS, preds=PREDS, by=('lang', 'type')):
        rows, notes = score_by(preds, docs, list(by))
        return {(r['group'], r['key'], r.get('lang')): r for r in rows}, notes

    def test_language_rows(self):
        rows, _ = self.rows()
        en, pt = rows[('lang', 'en', None)], rows[('lang', 'pt', None)]
        self.assertEqual((en['gold_spans'], en['fully_hidden'], en['missed'], en['any_overlap']), (2, 1, 1, 1))
        self.assertEqual((pt['gold_spans'], pt['fully_hidden'], pt['missed'], pt['any_overlap']), (2, 1, 1, 2))
        self.assertEqual((en['status'], pt['status']), ('partial', 'complete'))
        self.assertEqual((en['precision'], en['precision_kind']), (1.0, 'mask spans'))
        self.assertEqual(pt['precision'], 1.0)
        self.assertEqual(en['fully_hidden_share'], 0.5)
        self.assertEqual((en['n_docs'], en['expected_docs']), (1, 2))

    def test_type_rows(self):
        rows, _ = self.rows()
        got = {k: (r['gold_spans'], r['fully_hidden'], r['missed'], r['any_overlap'], r['status'], r['precision'])
               for k, r in rows.items() if k[0] == 'type'}
        self.assertEqual(got, {
            ('type', 'name', 'en'): (1, 1, 0, 1, 'complete', None),
            ('type', 'name', 'pt'): (2, 1, 1, 2, 'complete', None),
            ('type', 'id', 'en'): (1, 0, 1, 0, 'partial', None),  # d3 has an id span and was skipped
        })

    def test_missed_adds_up_to_set_total(self):
        rows, _ = self.rows()
        for group in ('lang', 'type'):
            r = [v for k, v in rows.items() if k[0] == group]
            self.assertEqual(sum(x['gold_spans'] for x in r), 4)
            self.assertEqual(sum(x['fully_hidden'] for x in r), 2)
            self.assertEqual(sum(x['missed'] for x in r), 2)
            self.assertEqual(sum(x['any_overlap'] for x in r), 3)
        main = public.score_public(PREDS, DOCS)[0]['counts']
        self.assertEqual((main['gold_spans'], main['fully_hidden'], main['any_overlap']), (4, 2, 3))

    def test_one_language_set_has_no_lang_on_type_rows(self):
        docs = {k: {**d, 'lang': 'en'} for k, d in DOCS.items()}
        rows, _ = self.rows(docs)
        self.assertEqual(sorted(k for k in rows if k[0] == 'type'), [('type', 'id', None), ('type', 'name', None)])

    def test_no_type_in_gold(self):
        docs = {k: {**d, 'gold': [[g['start'], g['end']] for g in d['gold']]} for k, d in DOCS.items()}
        rows, notes = self.rows(docs)
        self.assertEqual([k for k in rows if k[0] == 'type'], [])
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(notes), 1)
        self.assertIn('no type', notes[0])

    def test_flags_match_count_public(self):
        texts = ['ab cd, ef 12-34 gh', 'x' * 20]
        for rule in ('redact', 'alnum', 'arena'):
            for text in texts:
                gold = [{'start': 0, 'end': 5, 'type': 'a'}, {'start': 6, 'end': 12, 'type': 'b'}]
                for spans in ([], [(0, 5)], [(0, 3), (6, 9)], [(0, 20)]):
                    spans = [s for s in spans if s[1] <= len(text)]
                    c = count_public(rule, text, gold, spans)
                    f = gold_flags(rule, text, gold, spans)
                    self.assertEqual((len(f), sum(x[1] for x in f), sum(x[2] for x in f)),
                                     (c['gold_spans'], c['fully_hidden'], c['any_overlap']), (rule, spans))


class Cli(unittest.TestCase):
    def run_cli(self, *argv):
        err, out = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, 'argv', ['opamibench', *argv]), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(out):
            try:
                cli.main()
            except SystemExit as e:
                return e.code, out.getvalue(), err.getvalue()
        return 0, out.getvalue(), err.getvalue()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        (self.data / 'fx').mkdir()
        self.preds = self.data / 'sys.jsonl'
        self.preds.write_text(''.join(json.dumps({'set': s, 'id': i, **p}) + '\n'
                                      for (s, i), p in PREDS.items()))
        spec = {**SPEC, 'loader': lambda folder, set_id: iter(
            {k: v for k, v in d.items() if k != 'set'} for d in DOCS.values())}
        p = mock.patch.dict(PUBLIC_SETS, {SET: spec})
        p.start()
        self.addCleanup(p.stop)

    def args(self, *extra):
        return ['score', '--public', SET, '--data', str(self.data), *extra, str(self.preds)]

    def test_bad_values(self):
        for bad in ('foo', 'lang,foo', '', 'lang,lang', 'lang,'):
            code, _, err = self.run_cli(*self.args('--by', bad))
            self.assertEqual(code, 2, bad)
            self.assertIn('--by', err)

    def test_by_needs_public(self):
        code, _, err = self.run_cli('score', '--by', 'lang', str(self.preds))
        self.assertEqual(code, 2)
        self.assertIn('--by', err)

    def test_by_needs_a_value(self):
        self.assertEqual(self.run_cli(*self.args('--by'))[0], 2)

    def test_json_adds_rows_and_default_is_unchanged(self):
        base, with_by = self.data / 'a.json', self.data / 'b.json'
        c1, out1, _ = self.run_cli(*self.args('--json', str(base)))
        c2, out2, _ = self.run_cli(*self.args('--by', 'lang,type', '--json', str(with_by)))
        self.assertEqual((c1, c2), (0, 0))
        plain, extra = json.loads(base.read_text())['sys'], json.loads(with_by.read_text())['sys']
        self.assertEqual(extra[:len(plain)], plain)
        self.assertEqual([r['group'] for r in extra[len(plain):]], ['lang', 'lang', 'type', 'type', 'type'])
        self.assertTrue(out2.startswith(out1))
        self.assertTrue(all('group' not in r for r in plain))


if __name__ == '__main__':
    unittest.main()
