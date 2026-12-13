"""prepare_sets pin checks: fake files only, no real set text, no checkout code run. Stdlib only."""
import contextlib
import hashlib
import io
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from opamibench import prepare_sets, public

NAMES = list(public.SPY_SHA256)
POINTER = b'version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 5\n'


def h(b):
    return hashlib.sha256(b).hexdigest()


class Sentinel(Exception):
    pass


class SpyChecks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / 'co'
        self.out = Path(self._tmp.name) / 'out'
        self.contents = {n: f'fake {i}'.encode() for i, n in enumerate(NAMES)}
        for n, b in self.contents.items():
            self.write(n, b)
        pins = {n: h(b) for n, b in self.contents.items()}
        p = mock.patch.dict(prepare_sets.SPY_SHA256, pins)
        p.start()
        self.addCleanup(p.stop)
        self.loader = mock.Mock(side_effect=Sentinel)
        p2 = mock.patch.object(prepare_sets.importlib.util, 'spec_from_file_location', self.loader)
        p2.start()
        self.addCleanup(p2.stop)

    def write(self, name, b):
        f = self.root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b)

    def run_spy(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                prepare_sets.spy(self.root, 42, self.out)
            except (SystemExit, Sentinel) as e:
                return e, err.getvalue()
        self.fail('no exit')

    def test_match(self):
        e, err = self.run_spy()
        self.assertIsInstance(e, Sentinel)
        self.loader.assert_called_once()
        self.assertIn(str(self.root), err)
        self.assertIn(public.SPY_REVISION, err)

    def test_mismatch_each(self):
        for n in NAMES:
            with self.subTest(n):
                self.loader.reset_mock()
                self.write(n, b'changed')
                e, _ = self.run_spy()
                self.assertIsInstance(e, SystemExit)
                self.assertIn(n, str(e))
                self.assertIn(public.SPY_REVISION, str(e))
                self.assertNotIn('\n', str(e))
                self.loader.assert_not_called()
                self.write(n, self.contents[n])

    def test_missing_each(self):
        for n in NAMES:
            with self.subTest(n):
                self.loader.reset_mock()
                (self.root / n).unlink()
                e, _ = self.run_spy()
                self.assertIsInstance(e, SystemExit)
                self.assertIn(n, str(e))
                self.assertIn('not found', str(e))
                self.assertIn(public.SPY_REVISION, str(e))
                self.loader.assert_not_called()
                self.write(n, self.contents[n])

    def test_lfs_pointer_hint(self):
        self.write(NAMES[1], POINTER)
        e, _ = self.run_spy()
        self.assertIsInstance(e, SystemExit)
        self.assertIn('git lfs pull', str(e))
        self.loader.assert_not_called()

    def test_real_pins(self):
        self.assertEqual(set(NAMES), {'SPY.py', 'data/legal_questions_placeholders.jsonl',
                                      'data/medical_consultations_placeholders.jsonl'})
        for v in public.SPY_SHA256.values():
            self.assertRegex(v, r'^[0-9a-f]{64}$')
        self.assertEqual(public.PYARROW_MIN, (14, 0, 1))


class TraceChecks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.parquet = Path(self._tmp.name) / 'train.parquet'
        self.parquet.write_bytes(b'fake parquet')
        self.out = Path(self._tmp.name) / 'out'
        p = mock.patch.object(prepare_sets, 'PII_TRACE_PARQUET_SHA256', h(b'fake parquet'))
        p.start()
        self.addCleanup(p.stop)

    def fake(self, version):
        pa = types.ModuleType('pyarrow')
        pa.__version__ = version
        pq = types.ModuleType('pyarrow.parquet')
        table = mock.Mock()
        table.to_pylist.return_value = [{'id': 'a', 'turns': [], 'spans': []}]
        pq.read_table = mock.Mock(return_value=table)
        pa.parquet = pq
        return {'pyarrow': pa, 'pyarrow.parquet': pq}

    def test_match(self):
        with mock.patch.dict(sys.modules, self.fake('14.0.1')):
            paths = prepare_sets.pii_trace(self.parquet, self.out)
        self.assertEqual(paths[0].read_text(encoding='utf-8'), '{"id": "a", "turns": [], "spans": []}\n')

    def test_suffix_version(self):
        with mock.patch.dict(sys.modules, self.fake('15.0.0.dev1')):
            prepare_sets.pii_trace(self.parquet, self.out)

    def test_mismatch_does_not_import_pyarrow(self):
        self.parquet.write_bytes(b'other')
        with mock.patch.dict(sys.modules, {'pyarrow': None, 'pyarrow.parquet': None}):
            with self.assertRaises(SystemExit) as c:
                prepare_sets.pii_trace(self.parquet, self.out)
        self.assertIn('differs', str(c.exception))
        self.assertIn('1c3eb67bbd43e8571b4433a9d3d76271f9970eb9', str(c.exception))

    def test_missing_does_not_import_pyarrow(self):
        self.parquet.unlink()
        with mock.patch.dict(sys.modules, {'pyarrow': None, 'pyarrow.parquet': None}):
            with self.assertRaises(SystemExit) as c:
                prepare_sets.pii_trace(self.parquet, self.out)
        self.assertIn('not found', str(c.exception))

    def test_old_pyarrow(self):
        with mock.patch.dict(sys.modules, self.fake('14.0.0')):
            with self.assertRaises(SystemExit) as c:
                prepare_sets.pii_trace(self.parquet, self.out)
        self.assertIn('CVE-2023-47248', str(c.exception))
        self.assertFalse((self.out / 'data' / 'train.jsonl').exists())


if __name__ == '__main__':
    unittest.main()
