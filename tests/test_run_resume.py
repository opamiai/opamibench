import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from opamibench import __main__ as cli
from opamibench.score import read_predictions

DOCS = {('s', str(i)): {'set': 's', 'id': str(i), 'text': f'text {i}', 'lang': 'en'} for i in range(1, 5)}


def row(i, text='x'):
    return json.dumps({'set': 's', 'id': str(i), 'spans': []}) + '\n'


class RunResume(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'out.jsonl'
        self.calls = []

    def run_cmd(self, content):
        self.path.write_bytes(content)
        err = io.StringIO()

        def predict(text, lang):
            self.calls.append(text)
            return []
        with mock.patch('opamibench.__main__.load_data', return_value=DOCS), \
                mock.patch('opamibench.systems.load_system', return_value=predict), \
                contextlib.redirect_stderr(err):
            cli.cmd_run(SimpleNamespace(system='fake', sets=None, limit=None, output=str(self.path)))
        return err.getvalue()

    def check_ok(self, predicted, err=''):
        self.assertEqual(sorted(self.calls), sorted(f'text {i}' for i in predicted))
        data = self.path.read_bytes()
        self.assertTrue(data.endswith(b'\n'))
        lines = data.decode('utf-8').split('\n')[:-1]
        ids = [json.loads(l)['id'] for l in lines if l.strip()]
        self.assertEqual(sorted(ids), ['1', '2', '3', '4'])
        self.assertEqual(len(read_predictions(self.path)), 4)

    def test_cut_mid_json(self):
        err = self.run_cmd((row(1) + '{"set": "s", "id": "2", "sp').encode())
        self.assertIn('dropped a cut-short last line', err)
        self.check_ok([2, 3, 4])

    def test_cut_inside_multibyte(self):
        partial = '{"set": "s", "id": "2", "note": "é'.encode()[:-1]
        err = self.run_cmd(row(1).encode() + partial)
        self.assertIn('dropped', err)
        self.check_ok([2, 3, 4])

    def test_complete_json_no_newline(self):
        err = self.run_cmd((row(1) + row(2).rstrip('\n')).encode())
        self.assertIn('dropped', err)
        self.check_ok([2, 3, 4])

    def test_last_line_newline_but_unparsable(self):
        err = self.run_cmd((row(1) + '{"set": "s", "id\n').encode())
        self.assertIn('dropped', err)
        self.check_ok([2, 3, 4])

    def test_blank_lines(self):
        err = self.run_cmd((row(1) + '\n' + row(2) + '\n\n').encode())
        self.assertEqual(err.count('dropped'), 0)
        self.check_ok([3, 4])

    def test_one_partial_line(self):
        err = self.run_cmd(b'{"set": "s"')
        self.assertIn('dropped', err)
        self.check_ok([1, 2, 3, 4])

    def test_clean_file_is_prefix(self):
        before = (row(1) + row(2)).encode()
        err = self.run_cmd(before)
        self.assertEqual(err, 'wrote %s\n' % self.path)
        self.assertTrue(self.path.read_bytes().startswith(before))
        self.check_ok([3, 4])

    def assert_exit(self, content, n):
        self.path.write_bytes(content)
        with mock.patch('opamibench.systems.load_system') as ls, mock.patch('opamibench.__main__.load_data') as ld:
            with self.assertRaises(SystemExit) as cm:
                cli.cmd_run(SimpleNamespace(system='fake', sets=None, limit=None, output=str(self.path)))
            ls.assert_not_called()
        self.assertIn(f'{self.path}:{n}:', str(cm.exception))
        self.assertEqual(self.path.read_bytes(), content)
        self.assertEqual(self.calls, [])

    def test_unreadable_middle(self):
        self.assert_exit((row(1) + 'garbage\n' + row(2)).encode(), 2)

    def test_two_bad_at_end_after_blank(self):
        self.assert_exit((row(1) + '\nbad\nbad\n').encode(), 3)

    def test_two_garbage_lines(self):
        self.assert_exit(b'bad\nworse\n', 1)


if __name__ == '__main__':
    unittest.main()
