import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from opamibench import __main__ as cli
from opamibench.score import check_predictions, load_data, read_predictions

DOCS = {('s', str(i)): {'set': 's', 'id': str(i), 'text': f'text {i}', 'lang': 'en', 'part': None}
        for i in range(1, 4)}
LEN = len('text 2')


class Idx(int):
    """Stand-in for a numpy integer: not a plain int, but has __index__."""
    def __index__(self):
        return int(self)


def bad_returns():
    return [None, 'abc', {'a': 1}, [[1]], [[1, 2, 3]], [[2, 1]], [[0, 0]], [[-1, 2]], [[0, LEN + 1]],
            [[0.0, 1.0]], [[True, 2]], [['0', '1']], [[None, 1]], (x for x in [[0, 1]])]


class RunSpans(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'out.jsonl'

    def run_cmd(self, mode, fn):
        def predict(text, lang):
            return fn(text) if text == 'text 2' else []
        err = io.StringIO()
        args = SimpleNamespace(system='fake', sets=None, limit=None, output=str(self.path),
                               public='pub' if mode == 'public' else None, data='d')
        with mock.patch('opamibench.__main__.load_data', return_value=DOCS), \
                mock.patch('opamibench.public.load_public', return_value=DOCS), \
                mock.patch('opamibench.systems.system_config', return_value={}), \
                mock.patch('opamibench.systems.load_system', return_value=predict), \
                contextlib.redirect_stderr(err):
            cli.cmd_run(args)
        return err.getvalue()

    def ids(self):
        return [json.loads(l)['id'] for l in self.path.read_text().splitlines()]

    def test_bad_returns_stop(self):
        for mode in ('run', 'public'):
            for bad in bad_returns():
                with self.subTest(mode=mode, bad=repr(bad)):
                    self.path.unlink(missing_ok=True)
                    with self.assertRaises(SystemExit) as cm:
                        self.run_cmd(mode, lambda t, bad=bad: bad)
                    msg = str(cm.exception)
                    self.assertEqual(len(msg.splitlines()), 1)
                    self.assertIn("set 's'", msg)
                    self.assertIn("id '2'", msg)
                    self.assertTrue(msg.startswith('fake returned'))
                    if isinstance(bad, list):
                        self.assertIn(repr(bad[0]), msg)
                        self.assertIn(f'<= {LEN}', msg)
                    self.assertEqual(self.ids(), ['1'])
                    self.run_cmd(mode, lambda t: [])
                    self.assertEqual(self.ids(), ['1', '2', '3'])

    def test_accepted(self):
        cases = [[], [(3, 5), (0, 2)], ([4, 6],), [[Idx(1), Idx(3)]], [[0, LEN]]]
        for mode in ('run', 'public'):
            for good in cases:
                with self.subTest(mode=mode, good=repr(good)):
                    self.path.unlink(missing_ok=True)
                    self.run_cmd(mode, lambda t, good=good: good)
                    rows = [json.loads(l) for l in self.path.read_text().splitlines()]
                    want = sorted([int(a), int(b)] for a, b in good)
                    self.assertEqual(rows[1]['spans'], want)
                    for a, b in rows[1]['spans']:
                        self.assertIs(type(a), int)
                        self.assertIs(type(b), int)
                    self.assertEqual(len(read_predictions(self.path)), 3)

    def test_long_string_cut(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_cmd('run', lambda t: 'x' * 500)
        msg = str(cm.exception)
        self.assertEqual(len(msg.splitlines()), 1)
        self.assertIn("'" + 'x' * 10, msg)
        self.assertIn('...', msg)
        self.assertLess(len(msg), 300)
        shown = msg.split('returned ')[1].split(' for set')[0]
        self.assertLessEqual(len(shown), 80)


if __name__ == '__main__':
    unittest.main()
