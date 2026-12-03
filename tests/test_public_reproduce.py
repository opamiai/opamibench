"""Download-gated check: the shipped outputs on the public sets give the published figures.

Set OPAMIBENCH_PUBLIC_DATA to the folder that holds your downloads, one subfolder
per maker (pii-arena, redact, tonic-privacybench), then run:

    OPAMIBENCH_PUBLIC_DATA=~/downloads python -m unittest tests.test_public_reproduce

For each entry results.<set>.<system> in results/public-sets.json with a
raw_outputs file, the file is rescored on your download. The all-language fully
hidden share x 100 must be within 0.1 points of `fully_hidden`, and precision
x 100 within 0.1 points of `precision` where that is not null. An entry with
`known_gap` {points, cause} is held to its stated points instead: both values
must be within `points` of the figure. Without the variable, a set's folder, or any
file of the set (`files` in opamibench/public.py), that entry is skipped; a clone with no downloads stays green.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opamibench.public import PUBLIC_SETS, load_public, score_public
from opamibench.score import check_predictions, read_predictions

ROOT = Path(__file__).resolve().parent.parent
ENV = 'OPAMIBENCH_PUBLIC_DATA'
TOLERANCE = 0.1


def gaps(entry, row):
    """Problems with one rescored row against its published entry; empty when it matches."""
    gap = entry.get('known_gap')
    allowed = gap['points'] if gap else TOLERANCE
    problems = []
    pairs = [('fully_hidden', row['fully_hidden_share'])]
    if entry.get('precision') is not None:
        pairs.append(('precision', row['precision']))
    for field, share in pairs:
        if share is None:
            problems.append(f'{field}: no value from rescoring, published {entry[field]}')
            continue
        got = 100 * share
        if abs(got - entry[field]) > allowed + 1e-9:
            problems.append(f'{field}: rescored {got:.2f}, published {entry[field]}, allowed {allowed} points')
    return problems


class PublicFigures(unittest.TestCase):
    repo_root = ROOT

    def test_shipped_outputs_give_published_figures(self):
        path = self.repo_root / 'results' / 'public-sets.json'
        if not path.exists():
            return  # no public-set figures yet: nothing to check
        results = json.loads(path.read_text(encoding='utf-8'))['results']
        data = os.environ.get(ENV, '').strip()
        loaded = {}
        for set_id, entries in results.items():
            for system, entry in entries.items():
                if not entry.get('raw_outputs'):
                    continue
                with self.subTest(set=set_id, system=system):
                    folder = PUBLIC_SETS[set_id]['folder']
                    if not data:
                        self.skipTest(f'{ENV} is not set; point it at the folder holding {folder}/ to check {set_id}')
                    if not (Path(data).expanduser() / folder).is_dir():
                        self.skipTest(f'{ENV} has no {folder}/ folder; download {set_id} there to check it')
                    absent = [rel for rel in PUBLIC_SETS[set_id]['files']
                              if not (Path(data).expanduser() / folder / rel).is_file()]
                    if absent:
                        self.skipTest(f'{set_id}: missing {", ".join(absent)} in your download; build every part to check it')
                    if set_id not in loaded:
                        try:
                            loaded[set_id] = load_public(set_id, Path(data).expanduser())
                        except NotImplementedError:
                            loaded[set_id] = None
                    if loaded[set_id] is None:
                        self.skipTest(f'the loader for {set_id} is not built yet')
                    preds = read_predictions(self.repo_root / entry['raw_outputs'])
                    try:
                        check_predictions(entry['raw_outputs'], preds, loaded[set_id], f'document of {set_id}')
                    except ValueError as e:
                        self.fail(str(e))
                    rows = score_public(preds, loaded[set_id])
                    row = next(r for r in rows
                               if r['set'] == set_id and r['language_group'] == 'all' and r['part'] is None)
                    problems = gaps(entry, row)
                    self.assertFalse(problems, f'{set_id} {system}: ' + '; '.join(problems))


# --- checks of the check itself, on a temp fixture set -------------------------

FAKE = 'fake-set'


def fixture_loader(folder, set_id):
    yield from json.loads((folder / 'docs.json').read_text(encoding='utf-8'))


class CheckTheCheck(unittest.TestCase):
    """The gated check passes within 0.1 points, fails outside, and skips without the variable."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.data, self.repo = base / 'downloads', base / 'repo'
        (self.data / 'fake').mkdir(parents=True)
        # two documents, one gold span each; the shipped file hides the first only: 50.00 fully hidden,
        # and one of its two merged mask spans touches gold: 50.00 precision
        docs = [{'id': 'p:1', 'part': 'p', 'lang': 'en', 'text': 'Ann is here', 'gold': [{'start': 0, 'end': 3}]},
                {'id': 'p:2', 'part': 'p', 'lang': 'en', 'text': 'Bob is here', 'gold': [{'start': 0, 'end': 3}]}]
        (self.data / 'fake' / 'docs.json').write_text(json.dumps(docs), encoding='utf-8')
        shipped = self.repo / 'predictions' / 'public' / FAKE / 'sys.jsonl'
        shipped.parent.mkdir(parents=True)
        shipped.write_text(json.dumps({'set': FAKE, 'id': 'p:1', 'spans': [[0, 3]]}) + '\n'
                           + json.dumps({'set': FAKE, 'id': 'p:2', 'spans': [[7, 11]]}) + '\n')
        (self.repo / 'results').mkdir()
        spec = {'name': 'Fake set', 'maker': 'tests', 'url': 'https://example.invalid/fake', 'revision': 'x',
                'access': 'write docs.json by hand', 'rule': 'redact', 'folder': 'fake', 'files': {},
                'parts': {'p': 2}, 'rows': 2, 'loader': fixture_loader}
        patch = mock.patch.dict(PUBLIC_SETS, {FAKE: spec})
        patch.start()
        self.addCleanup(patch.stop)

    def run_check(self, entry, env):
        figures = {'results': {FAKE: {'sys': {'raw_outputs': f'predictions/public/{FAKE}/sys.jsonl', **entry}}}}
        (self.repo / 'results' / 'public-sets.json').write_text(json.dumps(figures), encoding='utf-8')
        case = type('Case', (PublicFigures,), {'repo_root': self.repo})('test_shipped_outputs_give_published_figures')
        result = unittest.TestResult()
        with mock.patch.dict(os.environ):
            os.environ.pop(ENV, None)
            if env is not None:
                os.environ[ENV] = env
            case.run(result)
        self.assertEqual(result.errors, [])
        return result

    def test_passes_within_tolerance(self):
        result = self.run_check({'fully_hidden': 50.05, 'precision': 49.95}, str(self.data))
        self.assertEqual((result.failures, result.skipped), ([], []))

    def test_fails_outside_tolerance(self):
        result = self.run_check({'fully_hidden': 50.2, 'precision': 50.0}, str(self.data))
        self.assertEqual(len(result.failures), 1)
        self.assertIn('fully_hidden: rescored 50.00, published 50.2', result.failures[0][1])
        result = self.run_check({'fully_hidden': 50.0, 'precision': 49.8}, str(self.data))
        self.assertEqual(len(result.failures), 1)
        self.assertIn('precision', result.failures[0][1])

    def test_null_precision_not_checked(self):
        result = self.run_check({'fully_hidden': 50.0, 'precision': None}, str(self.data))
        self.assertEqual((result.failures, result.skipped), ([], []))

    def test_known_gap(self):
        gap = {'points': 1.5, 'cause': 'the published figure came from an earlier run'}
        result = self.run_check({'fully_hidden': 51.4, 'precision': 50.0, 'known_gap': gap}, str(self.data))
        self.assertEqual((result.failures, result.skipped), ([], []))
        result = self.run_check({'fully_hidden': 52.0, 'precision': 50.0, 'known_gap': gap}, str(self.data))
        self.assertEqual(len(result.failures), 1)

    def test_skips_without_variable(self):
        result = self.run_check({'fully_hidden': 99.0, 'precision': None}, None)
        self.assertEqual(result.failures, [])
        self.assertEqual(len(result.skipped), 1)
        self.assertIn(ENV, result.skipped[0][1])
        self.assertIn('fake/', result.skipped[0][1])

    def test_skips_with_missing_file(self):
        spec = dict(PUBLIC_SETS[FAKE], files={'docs.json': None, 'second.json': None})
        with mock.patch.dict(PUBLIC_SETS, {FAKE: spec}):
            result = self.run_check({'fully_hidden': 99.0, 'precision': None}, str(self.data))
        self.assertEqual(result.failures, [])
        self.assertEqual(len(result.skipped), 1)
        self.assertIn('second.json', result.skipped[0][1])

    def test_skips_without_folder(self):
        result = self.run_check({'fully_hidden': 99.0, 'precision': None}, str(self.repo))
        self.assertEqual(result.failures, [])
        self.assertEqual(len(result.skipped), 1)
        self.assertIn('fake/', result.skipped[0][1])

    def test_no_entry_with_raw_outputs(self):
        result = self.run_check({'fully_hidden': 99.0, 'precision': None, 'raw_outputs': None}, str(self.data))
        self.assertEqual((result.failures, result.skipped), ([], []))
        self.assertEqual(result.testsRun, 1)

    def test_no_results_file(self):
        case = type('Case', (PublicFigures,), {'repo_root': self.repo})('test_shipped_outputs_give_published_figures')
        result = unittest.TestResult()
        case.run(result)
        self.assertTrue(result.wasSuccessful())
        self.assertEqual(result.skipped, [])


if __name__ == '__main__':
    unittest.main()
