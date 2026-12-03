"""Public-set plumbing: registry, load_public, count_public, score_public, CLI and per-set labels.

Stdlib only, temp-dir fixtures, no real data. A fake set is added to PUBLIC_SETS for each test.
"""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opamibench import Unsupported, public, systems
from opamibench import __main__ as cli
from opamibench.public import PUBLIC_SETS, count_public, load_public, score_public
from opamibench.score import EXPECTED_LINE

ROOT = Path(__file__).resolve().parent.parent
FAKE = 'fake-set'
CALLS = []

# text, gold: "Ann Lee" [0,7), "Bob" [12,15), "5 Main St" [19,28)
TEXT = 'Ann Lee met Bob at 5 Main St'
GOLD = [{'start': 0, 'end': 7, 'type': 'person'}, {'start': 12, 'end': 15, 'type': 'person'},
        {'start': 19, 'end': 28, 'type': 'address'}]
DOCS = [
    {'id': 'p1:1', 'part': 'p1', 'lang': 'en', 'text': TEXT, 'gold': GOLD},
    {'id': 'p2:1', 'part': 'p2', 'lang': 'de', 'text': 'Ruf Eva an', 'gold': [{'start': 4, 'end': 7, 'type': 'person'}]},
    {'id': 'p1:2', 'part': 'p1', 'lang': 'en', 'text': 'Call Kim', 'gold': [{'start': 5, 'end': 8, 'type': 'person'}]},
]


def json_loader(folder, set_id):
    yield from json.loads((folder / 'docs.json').read_text(encoding='utf-8'))


def fake_spec(**kw):
    return {'name': 'Fake set', 'maker': 'tests', 'url': 'https://example.invalid/fake', 'revision': 'x',
            'access': 'write docs.json by hand', 'rule': 'redact', 'folder': 'fake', 'files': {},
            'parts': {'p1': 2, 'p2': 1}, 'rows': 3, 'loader': json_loader, **kw}


def fake_predict(text, lang):
    """A module:function system for `run --public`: masks the first word."""
    CALLS.append(text)
    if lang == 'xx':
        raise Unsupported('language xx')
    return [[0, text.index(' ')]]


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / 'downloads'
        (self.data / 'fake').mkdir(parents=True)
        self.docs_file = self.data / 'fake' / 'docs.json'
        self.docs_file.write_text(json.dumps(DOCS), encoding='utf-8')
        self.tmp = Path(tmp.name)
        self.use(fake_spec())
        CALLS.clear()

    def use(self, spec):
        patch = mock.patch.dict(PUBLIC_SETS, {FAKE: spec})
        patch.start()
        self.addCleanup(patch.stop)

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, 'argv', ['opamibench', *argv]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main()
        return out.getvalue(), err.getvalue()


class Registry(unittest.TestCase):
    def test_four_sets(self):
        ids = {k for k in PUBLIC_SETS if k != FAKE}
        self.assertEqual(ids, {'pii-arena-en', 'pii-arena-multi', 'redact', 'tonic-privacybench'})
        folders = {k: PUBLIC_SETS[k]['folder'] for k in ids}
        self.assertEqual(folders, {'pii-arena-en': 'pii-arena', 'pii-arena-multi': 'pii-arena',
                                   'redact': 'redact', 'tonic-privacybench': 'tonic-privacybench'})
        for k in ids:
            spec = PUBLIC_SETS[k]
            for field in ('name', 'maker', 'url', 'revision', 'access', 'rule', 'files', 'parts', 'rows', 'loader'):
                self.assertIn(field, spec, k)
            self.assertIn(spec['rule'], public.PRECISION_KIND, k)
            if spec['parts']:
                self.assertEqual(sum(spec['parts'].values()), spec['rows'], k)

    def test_labels_by_set_keys_are_known(self):
        for name, cfg in systems.SYSTEMS.items():
            for table in ('labels_by_set', 'settings_by_set'):
                for key in cfg.get(table, {}):
                    set_id, _, part = key.partition('/')
                    self.assertIn(set_id, PUBLIC_SETS, f'{name} {table} {key}')
                    if part:
                        self.assertIn(part, PUBLIC_SETS[set_id]['parts'], f'{name} {table} {key}')


class Load(Fixture):
    def test_docs(self):
        docs = load_public(FAKE, self.data)
        self.assertEqual(list(docs), [(FAKE, 'p1:1'), (FAKE, 'p2:1'), (FAKE, 'p1:2')])
        d = docs[(FAKE, 'p1:1')]
        self.assertEqual((d['set'], d['part'], d['lang'], d['complete_labels'], d['clean_control']),
                         (FAKE, 'p1', 'en', True, False))
        self.assertTrue(docs.data_matches_published)

    def test_hash_match(self):
        digest = hashlib.sha256(self.docs_file.read_bytes()).hexdigest()
        self.use(fake_spec(files={'docs.json': digest}))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            docs = load_public(FAKE, self.data)
        self.assertTrue(docs.data_matches_published)
        self.assertEqual(err.getvalue(), '')

    def test_hash_mismatch_warns_and_continues(self):
        self.use(fake_spec(files={'docs.json': '0' * 64}))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            docs = load_public(FAKE, self.data)
        self.assertEqual(len(docs), 3)
        self.assertFalse(docs.data_matches_published)
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn(str(self.docs_file), lines[0])
        self.assertIn('differs', lines[0])

    def test_hash_mismatch_in_score_json(self):
        self.use(fake_spec(files={'docs.json': '0' * 64}))
        preds = self.tmp / 'sys.jsonl'
        preds.write_text(''.join(json.dumps({'set': FAKE, 'id': d['id'], 'spans': []}) + '\n' for d in DOCS))
        out_json = self.tmp / 'out.json'
        out, err = self.main('score', '--public', FAKE, '--data', str(self.data), str(preds), '--json', str(out_json))
        self.assertIn('differs', err)
        rows = json.loads(out_json.read_text())['sys']
        self.assertTrue(rows)
        self.assertTrue(all(r['data_matches_published'] is False for r in rows))
        self.assertIn('sys', out)

    def test_missing_file_stops_with_path(self):
        self.use(fake_spec(files={'missing.json': None}))
        with self.assertRaises(SystemExit) as cm:
            load_public(FAKE, self.data)
        self.assertIn(str(self.data / 'fake' / 'missing.json'), str(cm.exception))
        self.assertIn('README', str(cm.exception))

    def test_missing_folder_stops_with_path(self):
        with self.assertRaises(SystemExit) as cm:
            load_public(FAKE, self.tmp / 'nowhere')
        self.assertIn(str(self.tmp / 'nowhere' / 'fake'), str(cm.exception))

    def test_stub_loader(self):
        self.use(fake_spec(loader=public._not_built))
        with self.assertRaises(NotImplementedError):
            load_public(FAKE, self.data)
        with self.assertRaises(SystemExit) as cm:
            self.main('run', 'x:y', '--public', FAKE, '--data', str(self.data), '-o', str(self.tmp / 'o.jsonl'))
        self.assertIn('not built yet', str(cm.exception))


class Count(unittest.TestCase):
    def test_takes_text(self):
        # "A-1": the hyphen is a hole in the mask. alnum reads the text and ignores it; redact does not.
        gold, spans = [(0, 3)], [(0, 1), (2, 3)]
        self.assertEqual(count_public('alnum', 'A-1', gold, spans)['fully_hidden'], 1)
        self.assertEqual(count_public('redact', 'A-1', gold, spans)['fully_hidden'], 0)
        self.assertEqual(count_public('alnum', 'AB1', gold, spans)['fully_hidden'], 0)  # a letter hole

    def test_span_past_end_raises(self):
        with self.assertRaises(ValueError):
            count_public('redact', 'Ann', [(0, 3)], [(0, 4)])
        with self.assertRaises(ValueError):
            count_public('redact', 'Ann', [(0, 4)], [])
        with self.assertRaises(ValueError):
            count_public('alnum', 'Ann', [], [(2, 9)])

    def test_alnum_has_no_precision(self):
        c = count_public('alnum', 'Ann x', [(0, 3)], [(0, 3), (4, 5)])
        self.assertEqual((c['prec_hit'], c['prec_total']), (0, 0))

    def test_redact_rule(self):
        spans = [(0, 3), (3, 7), (8, 11), (12, 14), (19, 21), (22, 28)]
        c = count_public('redact', TEXT, GOLD, spans)
        # merged: [0,7) [8,11) [12,14) [19,21) [22,28); only [0,7) holds a whole gold span
        self.assertEqual((c['n_docs'], c['gold_spans'], c['fully_hidden'], c['any_overlap']), (1, 3, 1, 3))
        # [8,11) "met" touches no gold; the other four do
        self.assertEqual((c['prec_hit'], c['prec_total']), (4, 5))


class ScorePublic(Fixture):
    def preds(self, rows):
        return {(FAKE, r['id']): {'set': FAKE, **r} for r in rows}

    def test_redact_rule_rows(self):
        docs = load_public(FAKE, self.data)
        preds = self.preds([{'id': 'p1:1', 'spans': [[0, 3], [3, 7], [8, 11], [12, 14], [19, 21], [22, 28]]},
                            {'id': 'p2:1', 'spans': [[4, 7]]}, {'id': 'p1:2', 'spans': []}])
        rows = score_public(preds, docs)
        keys = [(r['language_group'], r['part']) for r in rows]
        self.assertEqual(keys, [('all', None), ('en', None), ('other', None), ('all', 'p1'), ('all', 'p2')])
        top = rows[0]
        self.assertEqual(top['counts'], {'n_docs': 3, 'gold_spans': 5, 'fully_hidden': 2, 'any_overlap': 4,
                                         'prec_hit': 5, 'prec_total': 6})
        self.assertAlmostEqual(top['fully_hidden_share'], 2 / 5)
        self.assertAlmostEqual(top['any_overlap_found_share'], 4 / 5)
        self.assertAlmostEqual(top['precision'], 5 / 6)
        self.assertEqual((top['precision_kind'], top['status'], top['n_docs'], top['expected_docs']),
                         ('mask spans', 'complete', 3, 3))
        p2 = rows[-1]
        self.assertEqual((p2['fully_hidden_share'], p2['precision'], p2['n_docs']), (1.0, 1.0, 1))
        self.assertEqual(rows[1]['counts']['fully_hidden'], 1)  # en: docs p1:1 and p1:2

    def test_partial_when_skipped_or_missing(self):
        docs = load_public(FAKE, self.data)
        preds = self.preds([{'id': 'p1:1', 'spans': [[0, 7]]}, {'id': 'p2:1', 'skipped': 'language de'}])
        rows = {(r['language_group'], r['part']): r for r in score_public(preds, docs)}
        top = rows[('all', None)]
        self.assertEqual((top['status'], top['n_docs'], top['expected_docs']), ('partial', 1, 3))
        self.assertEqual(rows[('other', None)]['status'], 'partial')
        self.assertEqual(rows[('all', 'p1')]['status'], 'partial')  # p1:2 has no line

    def test_alnum_precision_is_none(self):
        self.use(fake_spec(rule='alnum'))
        docs = load_public(FAKE, self.data)
        rows = score_public(self.preds([{'id': d['id'], 'spans': [[0, 3]]} for d in DOCS]), docs)
        self.assertTrue(all(r['precision'] is None and r['precision_kind'] is None for r in rows))

    def test_unknown_id(self):
        docs = load_public(FAKE, self.data)
        with self.assertRaisesRegex(ValueError, 'match no document'):
            score_public(self.preds([{'id': 'p9:1', 'spans': []}]), docs)


class RunPublic(Fixture):
    def out_lines(self, path):
        return [json.loads(l) for l in path.read_text(encoding='utf-8').splitlines()]

    def test_run_writes_and_resumes(self):
        out = self.tmp / 'out.jsonl'
        out.write_text(json.dumps({'set': FAKE, 'id': 'p1:1', 'spans': [[0, 3]]}) + '\n')
        system = f'{__name__}:fake_predict'
        _, err = self.main('run', system, '--public', FAKE, '--data', str(self.data), '-o', str(out))
        self.assertEqual(CALLS, ['Ruf Eva an', 'Call Kim'])
        lines = self.out_lines(out)
        self.assertEqual([l['id'] for l in lines], ['p1:1', 'p2:1', 'p1:2'])
        for l in lines:
            self.assertEqual(set(l), {'set', 'id', 'spans'})
            self.assertEqual(l['set'], FAKE)
        self.assertEqual(lines[2]['spans'], [[0, 4]])
        self.assertIn('wrote', err)
        CALLS.clear()
        self.main('run', system, '--public', FAKE, '--data', str(self.data), '-o', str(out))
        self.assertEqual(CALLS, [])
        self.assertEqual(len(self.out_lines(out)), 3)

    def test_run_then_score(self):
        out = self.tmp / 'mine.jsonl'
        self.main('run', f'{__name__}:fake_predict', '--public', FAKE, '--data', str(self.data), '-o', str(out))
        text, _ = self.main('score', '--public', FAKE, '--data', str(self.data), str(out))
        self.assertIn('mine', text)
        self.assertIn('mask spans', text)

    def test_one_predictor_per_label_list(self):
        built = []

        def family(cfg):
            built.append(cfg['labels'])
            return lambda text, lang: [[0, 1]] if cfg['labels'] == ['a'] else [[0, 2]]
        cfg = {'family': 'fakefamily', 'labels': ['base'], 'labels_by_set': {f'{FAKE}/p1': ['a']}}
        out = self.tmp / 'named.jsonl'
        with mock.patch.dict(systems.SYSTEMS, {'fakesys': cfg}), \
                mock.patch.object(systems, 'fakefamily', family, create=True):
            self.main('run', 'fakesys', '--public', FAKE, '--data', str(self.data), '-o', str(out))
        self.assertEqual(built, [['a'], ['base']])
        lines = self.out_lines(out)
        self.assertEqual([l['id'] for l in lines], ['p1:1', 'p2:1', 'p1:2'])
        self.assertEqual([l['spans'] for l in lines], [[[0, 1]], [[0, 2]], [[0, 1]]])


class Arguments(Fixture):
    def assert_usage_error(self, argv, text):
        err = io.StringIO()
        with mock.patch.object(sys, 'argv', ['opamibench', *argv]), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                cli.main()
        self.assertEqual(cm.exception.code, 2)
        self.assertIn(text, err.getvalue())

    def test_public_with_sets(self):
        data = str(self.data)
        self.assert_usage_error(['score', 'x.jsonl', '--public', FAKE, '--data', data, '--sets', 'clean16'],
                                'argument --public: not allowed with argument --sets')
        self.assert_usage_error(['run', 'x:y', '--public', FAKE, '--data', data, '--sets', '-o', 'o.jsonl'],
                                'argument --public: not allowed with argument --sets')

    def test_public_with_lang(self):
        self.assert_usage_error(['score', '--public', FAKE, '--data', str(self.data), '--lang', 'en', 'x.jsonl'],
                                'argument --public: not allowed with argument --lang')

    def test_public_and_data_together(self):
        self.assert_usage_error(['score', '--public', FAKE, 'x.jsonl'], '--public and --data go together')
        self.assert_usage_error(['run', 'x:y', '--data', str(self.data), '-o', 'o.jsonl'], '--public and --data go together')

    def test_unknown_set(self):
        self.assert_usage_error(['score', '--public', 'nope', '--data', str(self.data), 'x.jsonl'], 'invalid choice')

    def test_file_for_another_set(self):
        preds = self.tmp / 'other.jsonl'
        preds.write_text(json.dumps({'set': 'redact', 'id': 'sample1000:0000', 'spans': []}) + '\n')
        with self.assertRaises(SystemExit) as cm:
            self.main('score', '--public', FAKE, '--data', str(self.data), str(preds))
        self.assertIn('match no document', str(cm.exception))


class ScoreInput(Fixture):
    """score --public stops with one message on a bad row, before anything is scored."""

    def write(self, rows, name='a.jsonl'):
        path = self.tmp / name
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        return path

    def stop(self, *paths, extra=()):
        argv = ['opamibench', 'score', '--public', FAKE, '--data', str(self.data), *map(str, paths), *extra]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            cli.main()
        self.stdout = out.getvalue()
        return cm.exception.code

    def good(self):
        return [{'set': FAKE, 'id': d['id'], 'spans': []} for d in DOCS]

    def bad_span_message(self, path, span, doc_id='p1:1', n=28):
        return (f"{path}: bad span {span!r} in set {FAKE!r}, id {doc_id!r}: a span is [start, end], "
                f"two ints with 0 <= start < end <= {n}")

    def test_unknown_ids_of_mixed_type(self):
        path = self.write([{'set': FAKE, 'id': 7, 'spans': []}, {'set': FAKE, 'id': 'zz', 'spans': []}])
        self.assertEqual(self.stop(path), f"{path}: 2 predictions match no document of {FAKE}, "
                                          f"e.g. set {FAKE!r}, id 'zz'")

    def test_row_of_another_set(self):
        path = self.write([{'set': 'redact', 'id': 'sample1000:0000', 'spans': []}])
        self.assertEqual(self.stop(path), f"{path}: 1 predictions match no document of {FAKE}, "
                                          "e.g. set 'redact', id 'sample1000:0000'")

    def test_unknown_row_comes_before_bad_span(self):
        path = self.write([{'set': FAKE, 'id': 'p1:1', 'spans': [[3, 3]]}, {'set': FAKE, 'id': 'zz', 'spans': []}])
        self.assertEqual(self.stop(path), f"{path}: 1 predictions match no document of {FAKE}, "
                                          f"e.g. set {FAKE!r}, id 'zz'")

    def test_bad_spans(self):
        for bad in ([0, 29], [3, 3], [-1, 2], [0.0, 5.0], [True, 5], [0, 1, 2], [0, 1, 'person']):
            with self.subTest(bad=bad):
                path = self.write([{'set': FAKE, 'id': 'p1:1', 'spans': [[0, 1], bad]}])
                self.assertEqual(self.stop(path), self.bad_span_message(path, bad))

    def test_spans_not_a_list(self):
        path = self.write([{'set': FAKE, 'id': 'p1:1', 'spans': 'abc'}])
        self.assertEqual(self.stop(path), self.bad_span_message(path, 'abc'))

    def test_first_bad_row_in_file_order_is_named(self):
        path = self.write([{'set': FAKE, 'id': 'p2:1', 'spans': [[5, 5]]}, {'set': FAKE, 'id': 'p1:1', 'spans': [[9, 2]]}])
        self.assertEqual(self.stop(path), self.bad_span_message(path, [5, 5], 'p2:1', 10))

    def test_second_file_bad_stops_before_any_output(self):
        good = self.write(self.good(), 'good.jsonl')
        bad = self.write([{'set': FAKE, 'id': 'p1:1', 'spans': [[0, 99]]}], 'bad.jsonl')
        target = self.tmp / 'out.json'
        code = self.stop(good, bad, extra=('--json', str(target)))
        self.assertEqual(code, self.bad_span_message(bad, [0, 99]))
        self.assertEqual(self.stdout, '')
        self.assertFalse(target.exists())

    def test_bad_span_in_row_left_out_by_same_docs_as_still_stops(self):
        ref = self.write([{'set': FAKE, 'id': 'p1:1', 'spans': []}], 'ref.jsonl')
        path = self.write([{'set': FAKE, 'id': 'p1:1', 'spans': []}, {'set': FAKE, 'id': 'p2:1', 'spans': [[0, 0]]}])
        self.assertEqual(self.stop(path, extra=('--same-docs-as', str(ref))), self.bad_span_message(path, [0, 0], 'p2:1', 10))

    def test_bad_line_names_its_file(self):
        path = self.tmp / 'b.jsonl'
        path.write_text('not json\n')
        code = self.stop(path)
        self.assertTrue(code.startswith(f'{path}:1: this line cannot be read as JSON ('))
        self.assertTrue(code.endswith('); ' + EXPECTED_LINE))

    def test_unreadable_line_in_same_docs_as_file(self):
        path = self.write(self.good())
        ref = self.tmp / 'ref.jsonl'
        ref.write_text('{"set": "fake-set", "id": "p1:1", "spans": []}\n{"id": "p2:1", "spans": []}\n')
        target = self.tmp / 'out.json'
        code = self.stop(path, extra=('--same-docs-as', str(ref), '--json', str(target)))
        self.assertEqual(code, f'{ref}:2: this line is not an object with "set" and "id"; ' + EXPECTED_LINE)
        self.assertEqual(self.stdout, '')
        self.assertFalse(target.exists())

    def test_same_docs_as_file_is_only_a_filter(self):
        path = self.write(self.good())
        ref = self.write([{'set': FAKE, 'id': 'nope', 'spans': [[0, 999]]},
                          {'set': FAKE, 'id': 'p1:1', 'spans': [[5, 5]]}], 'ref.jsonl')
        target = self.tmp / 'out.json'
        self.main('score', '--public', FAKE, '--data', str(self.data), str(path),
                  '--same-docs-as', str(ref), '--json', str(target))
        rows = json.loads(target.read_text())['a']
        top = next(r for r in rows if r['language_group'] == 'all' and r['part'] is None)
        self.assertEqual((top['n_docs'], top['expected_docs'], top['status']), (1, 1, 'complete'))

    def test_good_input_with_same_docs_as_and_skipped_row(self):
        ref = self.write([{'set': FAKE, 'id': 'p1:1', 'spans': []}, {'set': FAKE, 'id': 'p1:2', 'spans': []}], 'ref.jsonl')
        path = self.write([{'set': FAKE, 'id': 'p1:1', 'spans': [[0, 7]]}, {'set': FAKE, 'id': 'p2:1', 'skipped': 'de'},
                           {'set': FAKE, 'id': 'p1:2', 'skipped': 'x'}])
        target = self.tmp / 'out.json'
        stdout, _ = self.main('score', '--public', FAKE, '--data', str(self.data), str(path),
                              '--same-docs-as', str(ref), '--json', str(target))
        rows = json.loads(target.read_text())['a']
        top = next(r for r in rows if r['language_group'] == 'all' and r['part'] is None)
        self.assertEqual(top['n_docs'], 1)
        self.assertEqual(top['status'], 'partial')
        self.assertIn('partial', stdout)


class LoadSystem(unittest.TestCase):
    def test_labels_by_part_then_set_then_labels(self):
        seen = []
        cfg = {'family': 'fakefamily', 'labels': ['base'], 'threshold': 0.5,
               'labels_by_set': {'s/p1': ['part'], 's': ['set']},
               'settings_by_set': {'s/p1': {'threshold': 0.9}}}
        with mock.patch.dict(systems.SYSTEMS, {'fakesys': cfg}), \
                mock.patch.object(systems, 'fakefamily', lambda c: seen.append(c) or 'predictor', create=True):
            for part in ('s/p1', 's/p2', 's', 'other/p1', None):
                self.assertEqual(systems.load_system('fakesys', part), 'predictor')
        self.assertEqual([c['labels'] for c in seen], [['part'], ['set'], ['set'], ['base'], ['base']])
        self.assertEqual([c['threshold'] for c in seen], [0.9, 0.5, 0.5, 0.5, 0.5])
        self.assertEqual(cfg['labels'], ['base'])  # the systems.json entry itself is not changed


class ArenaRule(unittest.TestCase):
    """Arena's norm and character counting, on tiny made-up texts."""

    def count(self, text, gold, spans):
        return count_public('arena', text, [{'start': a, 'end': b, 'type': t} for a, b, t in gold], spans)

    def test_whitespace_trim(self):
        # gold " Ann " trims to "Ann" (1,4); masking exactly "Ann" hides it
        c = self.count('x Ann y', [(1, 6, 'person')], [(2, 5)])
        self.assertEqual((c['gold_spans'], c['fully_hidden']), (1, 1))
        # whitespace-only gold is dropped
        self.assertEqual(self.count('a   b', [(1, 4, 'person')], [])['gold_spans'], 0)

    def test_word_widening(self):
        # a mask on "ab" widens to the whole word "abcd", which hides gold "cd" too
        c = self.count('abcd ef', [(2, 4, 'x')], [(0, 2)])
        self.assertEqual(c['fully_hidden'], 1)
        # gold "bc" widens to "abcd": the mask on "abcd" is needed in full
        self.assertEqual(self.count('abcd ef', [(1, 3, 'x')], [(0, 4)])['fully_hidden'], 1)
        # widening stops at the word: the neighbour "ef" stays visible
        c = self.count('abcd ef', [(5, 7, 'x')], [(0, 4)])
        self.assertEqual((c['fully_hidden'], c['any_overlap']), (0, 0))

    def test_gap_one_merge_of_same_label_gold(self):
        text = 'aa bb cc'
        # "aa" and "bb" are 1 apart and share a label: one gold span; a mask over both hides it
        c = self.count(text, [(0, 2, 'p'), (3, 5, 'p')], [(0, 5)])
        self.assertEqual((c['gold_spans'], c['fully_hidden']), (1, 1))
        # different labels stay two spans
        self.assertEqual(self.count(text, [(0, 2, 'p'), (3, 5, 'q')], [(0, 5)])['gold_spans'], 2)
        # a gap of 2 stays two spans
        self.assertEqual(self.count('aa  bb', [(0, 2, 'p'), (4, 6, 'p')], [(0, 6)])['gold_spans'], 2)
        # merged gold needs the gap character masked too
        self.assertEqual(self.count(text, [(0, 2, 'p'), (3, 5, 'p')], [(0, 2), (3, 5)])['fully_hidden'], 1)

    def test_prediction_gap_one_merge_is_untyped(self):
        # "aa" and "bb" masks 1 apart merge into one mask, so the space between is masked
        c = self.count('aa bb', [(0, 5, 'p')], [(0, 2), (3, 5)])
        self.assertEqual((c['fully_hidden'], c['prec_hit'], c['prec_total']), (1, 5, 5))

    def test_character_precision(self):
        # masks on "Hello" and on "Ann" merge across the space (gap 1): 9 masked characters, 3 of them gold
        c = self.count('Hello Ann', [(6, 9, 'p')], [(0, 5), (6, 9)])
        self.assertEqual((c['prec_hit'], c['prec_total']), (3, 9))
        # with a gap of 2 they stay apart: 8 masked characters
        c = self.count('Hello  Ann', [(7, 10, 'p')], [(0, 5), (7, 10)])
        self.assertEqual((c['prec_hit'], c['prec_total']), (3, 8))
        # no prediction: no characters, so no precision denominator
        c = self.count('Hello Ann', [(6, 9, 'p')], [])
        self.assertEqual((c['prec_hit'], c['prec_total'], c['fully_hidden']), (0, 0, 0))

    def test_span_past_end_raises(self):
        with self.assertRaises(ValueError):
            self.count('Ann', [(0, 3, 'p')], [(0, 4)])


class ArenaLoader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.csv = self.data / 'pii-arena' / 'BENCH' / 'kiji-en' / 'bench.csv'
        self.csv.parent.mkdir(parents=True)
        import csv
        with open(self.csv, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(['id', 'domain', 'text', 'entities'])
            w.writerow(['row-7', 'Medical', 'Call Ann today', json.dumps([{'start': 5, 'end': 8, 'type': 'person'}])])
        spec = {**PUBLIC_SETS['pii-arena-en'], 'parts': {'kiji-en': 1}, 'rows': 1,
                'files': {'BENCH/kiji-en/bench.csv': hashlib.sha256(self.csv.read_bytes()).hexdigest()}}
        patch = mock.patch.dict(PUBLIC_SETS, {'pii-arena-en': spec})
        patch.start()
        self.addCleanup(patch.stop)

    def test_id_lang_and_gold_of_a_row(self):
        docs = load_public('pii-arena-en', self.data)
        self.assertEqual(list(docs), [('pii-arena-en', 'kiji-en:row-7')])
        d = docs[('pii-arena-en', 'kiji-en:row-7')]
        self.assertEqual((d['part'], d['lang'], d['text']), ('kiji-en', 'en', 'Call Ann today'))
        self.assertEqual(d['gold'], [{'start': 5, 'end': 8, 'type': 'person'}])
        self.assertTrue(docs.data_matches_published)

    def test_hash_mismatch_warns(self):
        self.csv.write_text(self.csv.read_text(encoding='utf-8').replace('Ann', 'Bob'), encoding='utf-8')
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            docs = load_public('pii-arena-en', self.data)
        self.assertFalse(docs.data_matches_published)
        self.assertIn('differs', err.getvalue())
        self.assertIn(str(self.csv), err.getvalue())

    def test_languages(self):
        row = lambda domain, id_='x-1': {'domain': domain, 'id': id_}
        self.assertEqual(public.arena_lang('kiji-multi', row('Spanish')), 'es')
        self.assertEqual(public.arena_lang('nym-multi', row('PT')), 'pt')
        self.assertEqual(public.arena_lang('nym-multi', row('?')), '?')
        self.assertEqual(public.arena_lang('dialogpii-multi', row('', 'd-SP-3')), 'es')
        self.assertEqual(public.arena_lang('dialogpii-multi', row('', 'd-DE-3')), 'de')
        self.assertEqual(public.arena_lang('redact-multi', row('PT_BR')), 'pt')
        self.assertEqual(public.arena_lang('privy', row('x')), 'en')

    def test_registry_pins(self):
        for set_id in ('pii-arena-en', 'pii-arena-multi'):
            spec = PUBLIC_SETS[set_id]
            self.assertEqual(set(spec['files']), {f'BENCH/{p}/bench.csv' for p in spec['parts']})
            self.assertEqual(spec['rule'], 'arena')

    def test_zero_shot_labels_per_part(self):
        for name in ('urchade', 'nuner', 'knowledgator', 'fastino'):
            table = systems.SYSTEMS[name]['labels_by_set']
            for set_id in ('pii-arena-en', 'pii-arena-multi'):
                for part in PUBLIC_SETS[set_id]['parts']:
                    self.assertTrue(table[f'{set_id}/{part}'], f'{name} {set_id}/{part}')


if __name__ == '__main__':
    unittest.main()
