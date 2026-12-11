"""SPY loader: tiny fabricated fixture in the real format of the generated files, plus the token to offset rules.

Stdlib only. No real set text.
"""
import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opamibench import public
from opamibench.public import PUBLIC_SETS, check_gold, load_public, spy_gold, spy_text

SET = 'spy'


def row(tokens, tags, flags):
    return {'tokens': tokens, 'trailing_whitespaces': flags, 'ent_tags': tags, 'labels': [0] * len(tokens)}


# "I am Zed Qux, mail zq@example.com now.\n\n" : name of two tokens (B then I), email, own trailing spaces
LEGAL = [
    row(['I ', 'am ', 'Zed', 'Qux', ', ', 'mail ', 'zq@example.com', 'now', '.', '\n\n'],
        ['O', 'O', 'B-NAME', 'I-NAME', 'O', 'O', 'B-EMAIL', 'O', 'O', 'O'],
        [True, True, True, False, False, True, True, False, False, False]),
    row(['Nothing ', 'here'], ['O', 'O'], [True, False]),
]
MEDICAL = [
    row(['Call ', '555 0100', ' now'], ['O', 'B-PHONE_NUM', 'O'], [True, False, False]),
]


class Spy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.folder = self.data / PUBLIC_SETS[SET]['folder']
        self.folder.mkdir()
        self.write(LEGAL, MEDICAL)

    def write(self, legal, medical):
        self.paths = {'legal_questions.jsonl': legal, 'medical_consultations.jsonl': medical}
        self.digests = {}
        for name, rows in self.paths.items():
            p = self.folder / name
            p.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
            self.digests[name] = hashlib.sha256(p.read_bytes()).hexdigest()

    def load(self, digests=None):
        spec = {**PUBLIC_SETS[SET], 'files': digests or self.digests}
        err = io.StringIO()
        with mock.patch.dict(PUBLIC_SETS, {SET: spec}), contextlib.redirect_stderr(err):
            docs = load_public(SET, self.data)
        return docs, err.getvalue()

    def test_ids_text_offsets_labels(self):
        docs, err = self.load()
        self.assertEqual(err, '')
        self.assertTrue(docs.data_matches_published)
        self.assertEqual(sorted(i for _, i in docs), ['legal_questions:1', 'legal_questions:2', 'medical_consultations:1'])
        d = docs[(SET, 'legal_questions:1')]
        self.assertEqual((d['part'], d['lang']), ('legal_questions', 'en'))
        self.assertEqual(d['text'], 'I am Zed Qux, mail zq@example.com now.\n\n')
        self.assertEqual([(g['type'], d['text'][g['start']:g['end']]) for g in d['gold']],
                         [('name', 'Zed Qux'), ('email', 'zq@example.com')])
        m = docs[(SET, 'medical_consultations:1')]
        self.assertEqual(m['text'], 'Call 555 0100 now')
        self.assertEqual([(g['type'], m['text'][g['start']:g['end']]) for g in m['gold']], [('phone_num', '555 0100')])
        self.assertEqual(docs[(SET, 'legal_questions:2')]['gold'], [])

    def test_text_rule_never_doubles_or_drops_a_space(self):
        text, ranges = spy_text(['a ', 'b', 'c', 'd ', 'e'], [True, True, False, False, False])
        self.assertEqual(text, 'a b cd e')
        self.assertEqual(ranges, [(0, 1), (2, 3), (4, 5), (5, 6), (7, 8)])

    def test_code_point_offsets(self):
        text, ranges = spy_text(['é\U0001f600', 'x'], [True, False])
        self.assertEqual(spy_gold(['B-NAME', 'O'], ranges), [{'start': 0, 'end': 2, 'type': 'name'}])
        self.assertEqual(text, 'é\U0001f600 x')

    def test_i_tag_of_another_type_does_not_extend(self):
        _, ranges = spy_text(['a', 'b'], [True, False])
        self.assertEqual(spy_gold(['B-NAME', 'I-EMAIL'], ranges), [{'start': 0, 'end': 1, 'type': 'name'}])

    def test_hash_mismatch_warns_once_with_generation_settings(self):
        bad = {**self.digests, 'legal_questions.jsonl': '0' * 64}
        docs, err = self.load(bad)
        self.assertEqual(len(docs), 3)
        self.assertFalse(docs.data_matches_published)
        lines = err.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn('differs', lines[0])
        self.assertIn(public.SPY_REVISION, lines[0])
        self.assertIn(f'seed {public.SPY_SEED}', lines[0])
        self.assertIn(f'Faker {public.SPY_FAKER}', lines[0])

    def test_gold_outside_text_stops_with_document_id(self):
        with self.assertRaises(ValueError) as cm:
            check_gold(SET, 'legal_questions:7', 'abc', [{'start': 1, 'end': 9, 'type': 'name'}])
        self.assertIn('legal_questions:7', str(cm.exception))

    def test_mismatched_row_stops_with_document_id(self):
        bad = json.loads(json.dumps(LEGAL))
        bad[1]['ent_tags'] = ['O']
        self.write(bad, MEDICAL)
        with self.assertRaises(ValueError) as cm:
            self.load()
        self.assertIn('legal_questions:2', str(cm.exception))

    def test_registry(self):
        spec = PUBLIC_SETS[SET]
        self.assertEqual(spec['rule'], 'redact')
        self.assertEqual(spec['revision'], public.SPY_REVISION)
        self.assertEqual(sum(spec['parts'].values()), spec['rows'])
        for needle in (public.SPY_REVISION, str(public.SPY_SEED), public.SPY_FAKER):
            self.assertIn(needle, spec['access'])
        self.assertEqual(spec.get('trained_on', []), [])


if __name__ == '__main__':
    unittest.main()
