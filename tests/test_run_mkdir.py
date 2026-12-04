import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from opamibench import __main__ as cli

DOCS = {('s', '1'): {'set': 's', 'id': '1', 'text': 'text 1', 'lang': 'en', 'part': None}}


class RunMkdir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_cmd(self, out, mode='bench', docs=DOCS):
        args = SimpleNamespace(system='fake', sets=None, limit=None, output=str(out),
                               public='pub' if mode == 'public' else None, data='d')
        err = io.StringIO()
        load = mock.Mock(return_value=lambda text, lang: [])
        with mock.patch('opamibench.__main__.load_data', return_value=docs), \
                mock.patch('opamibench.public.load_public', return_value=docs), \
                mock.patch('opamibench.systems.system_config', return_value={}), \
                mock.patch('opamibench.systems.load_system', load), \
                contextlib.redirect_stderr(err):
            try:
                cli.cmd_run(args)
                code = None
            except SystemExit as e:
                code = e.code
        return code, err.getvalue(), load

    def test_nested_missing_folder(self):
        for mode in ('bench', 'public'):
            out = self.tmp / mode / 'a' / 'b' / 'x.jsonl'
            code, err, load = self.run_cmd(out, mode)
            self.assertIsNone(code)
            self.assertTrue(out.is_file())
            self.assertTrue(load.called)

    def test_parent_is_a_file(self):
        for mode in ('bench', 'public'):
            blocker = self.tmp / f'blocker-{mode}'
            blocker.write_text('x')
            code, err, load = self.run_cmd(blocker / 'x.jsonl', mode)
            self.assertEqual(code, 2)
            self.assertEqual(len(err.strip().splitlines()), 1)
            self.assertIn(str(blocker), err)
            self.assertNotIn('Traceback', err)
            load.assert_not_called()
            self.assertEqual(blocker.read_text(), 'x')

    def test_missing_court_text_leaves_no_folder(self):
        docs = {('s', '1'): {'set': 's', 'id': '1', 'lang': 'en', 'part': None}}
        out = self.tmp / 'runs' / 'x.jsonl'
        code, err, load = self.run_cmd(out, 'bench', docs)
        self.assertEqual(code, 2)
        self.assertIn(cli.FETCH_MESSAGE, err)
        self.assertFalse(out.parent.exists())
        load.assert_not_called()


if __name__ == '__main__':
    unittest.main()
