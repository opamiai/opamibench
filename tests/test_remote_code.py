"""Remote model code is only run for the pinned revision. Standard library only."""
import ast
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opamibench import systems

ROOT = Path(__file__).resolve().parent.parent
SYSTEMS = systems.SYSTEMS
REPO, SHA = systems.REMOTE_CODE['pplx']
OTHER_SHA = 'a' * 40


def fail(*args, **kwargs):
    raise AssertionError('must not be called')


def keyword_functions():
    """Names of functions in systems.py that pass trust_remote_code as a call keyword."""
    tree = ast.parse((ROOT / 'opamibench' / 'systems.py').read_text(encoding='utf-8'))
    found = set()
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and any(k.arg == 'trust_remote_code' for k in node.keywords):
                    found.add(fn.name)
    return found


class CheckRemoteCode(unittest.TestCase):
    def test_1_shipped_entry_passes(self):
        self.assertIsNone(systems.check_remote_code('pplx', SYSTEMS['pplx']))

    def test_2_changed_entry_stops(self):
        for change in ({'revision': OTHER_SHA}, {'repo': 'someone/else'}):
            with self.assertRaises(SystemExit) as cm:
                systems.check_remote_code('pplx', {**SYSTEMS['pplx'], **change})
            self.assertIn(SHA, str(cm.exception))
            self.assertIn(REPO, str(cm.exception))
            self.assertIn('python -m opamibench run mymodule:predict', str(cm.exception))
            self.assertNotIn('—', str(cm.exception))
        cfg = {k: v for k, v in SYSTEMS['pplx'].items() if k != 'trust_remote_code'}
        with self.assertRaises(SystemExit):
            systems.check_remote_code('pplx', cfg)

    def test_3_unpinned_marker_stops(self):
        with self.assertRaises(SystemExit) as cm:
            systems.check_remote_code('madeup', {'family': 'hf', 'repo': 'a/b', 'revision': OTHER_SHA,
                                                 'trust_remote_code': True})
        self.assertIn('asks for trust_remote_code', str(cm.exception))

    def test_4_systems_json_matches_code(self):
        marked = {n for n, c in SYSTEMS.items() if c.get('trust_remote_code')}
        self.assertEqual(marked, set(systems.REMOTE_CODE))
        for name, (repo, rev) in systems.REMOTE_CODE.items():
            self.assertEqual((SYSTEMS[name]['repo'], SYSTEMS[name]['revision']), (repo, rev))

    def test_5_load_system_stops_before_adapter(self):
        patched = {**SYSTEMS, 'pplx': {**SYSTEMS['pplx'], 'revision': OTHER_SHA}}
        with mock.patch.object(systems, 'SYSTEMS', patched), mock.patch.object(systems, 'pplx', fail), \
                mock.patch.object(systems, 'snapshot', fail):
            with self.assertRaises(SystemExit):
                systems.load_system('pplx')

    def test_9_family_without_pin_stops(self):
        entries = {
            'other': {'family': 'pplx', 'repo': 'someone/else', 'revision': '0123456789abcdef' * 2 + '01234567'},
            'superclinical': {**SYSTEMS['superclinical'], 'family': 'pplx'},
        }
        for name, entry in entries.items():
            with self.subTest(name=name):
                patched = {**SYSTEMS, name: entry}
                with mock.patch.object(systems, 'SYSTEMS', patched), mock.patch.object(systems, 'pplx', fail), \
                        mock.patch.object(systems, 'snapshot', fail):
                    with self.assertRaises(SystemExit) as cm:
                        systems.load_system(name)
                self.assertIn('trust_remote_code=True', str(cm.exception))
                self.assertIn(SHA, str(cm.exception))
                self.assertNotIn('asks for trust_remote_code in systems.json', str(cm.exception))

    def test_10_direct_call_stops_before_snapshot(self):
        with mock.patch.object(systems, 'snapshot', fail):
            with self.assertRaises(SystemExit):
                systems.pplx({**SYSTEMS['pplx'], 'revision': OTHER_SHA})

    def test_11_families_match(self):
        families = {c['family'] for c in SYSTEMS.values() if c['family'] in systems.REMOTE_CODE_FAMILIES}
        for name, cfg in SYSTEMS.items():
            if cfg['family'] in systems.REMOTE_CODE_FAMILIES:
                self.assertIn(name, systems.REMOTE_CODE)
        self.assertEqual(keyword_functions(), set(systems.REMOTE_CODE_FAMILIES))
        self.assertTrue(families <= systems.REMOTE_CODE_FAMILIES)


class CheckRemoteSnapshot(unittest.TestCase):
    def folder(self, root, name=SHA, config=None, tokenizer=None):
        d = Path(root) / name
        d.mkdir()
        auto = {'AutoConfig': 'modeling_pii_masking.PiiMaskingConfig',
                'AutoModel': 'modeling_pii_masking.PiiMaskingModel'}
        (d / 'config.json').write_text(json.dumps(config if config is not None else {'auto_map': auto}))
        if tokenizer is not None:
            (d / 'tokenizer_config.json').write_text(json.dumps(tokenizer))
        return d

    def test_6_snapshot_checks(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertIsNone(systems.check_remote_snapshot(self.folder(t), SHA))
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(SystemExit):
                systems.check_remote_snapshot(self.folder(t, name='main'), SHA)
        with tempfile.TemporaryDirectory() as t:
            d = self.folder(t, config={'auto_map': {'AutoModel': 'other/repo--mod.Cls'}})
            with self.assertRaises(SystemExit):
                systems.check_remote_snapshot(d, SHA)
        with tempfile.TemporaryDirectory() as t:
            d = self.folder(t, tokenizer={'auto_map': {'AutoTokenizer': ['mod.Tok', 'other/repo--mod.Tok']}})
            with self.assertRaises(SystemExit):
                systems.check_remote_snapshot(d, SHA)
        with tempfile.TemporaryDirectory() as t:
            d = self.folder(t, tokenizer={'auto_map': {'AutoTokenizer': [None, 'mod.Tok']}})
            self.assertIsNone(systems.check_remote_snapshot(d, SHA))


class Source(unittest.TestCase):
    def test_7_keyword_only_in_pplx(self):
        self.assertEqual(keyword_functions(), {'pplx'})


class Readme(unittest.TestCase):
    def test_8_readme_names_remote_code_systems(self):
        text = (ROOT / 'README.md').read_text(encoding='utf-8')
        start = text.index('## Run a tool again')
        section = text[start:text.index('### Your own tool', start)]
        self.assertIn('trust_remote_code', section)
        for name in systems.REMOTE_CODE:
            self.assertIn(f'`{name}`', section)


if __name__ == '__main__':
    unittest.main()
