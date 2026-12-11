"""PIIBench loader: tiny fabricated fixture in the set's real format (one JSON record per line:
tokens, labels, source, text). Includes a fabricated ai4privacy part that must never appear.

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

from opamibench.public import PUBLIC_SETS, load_public

SET = 'piibench'


def rec(source, text, tokens, labels):
    return {'tokens': tokens, 'labels': labels, 'source': source, 'text': text}


ROWS = [
    rec('ai4privacy_400k', 'Zed Qux lives here', ['Zed', 'Qux', 'lives', 'here'], ['B-PERSON', 'I-PERSON', 'O', 'O']),
    rec('few_nerd', 'Visit Quxville today', ['Visit', 'Quxville', 'today'], ['O', 'B-LOC', 'O']),
    rec('ai4privacy_300k', 'Mail zq@example.com', ['Mail', 'zq@example.com'], ['O', 'B-EMAIL']),
    # word pieces, lower-cased and accent-stripped, as in the isotonic part; a span over three pieces
    rec('isotonic_pii_200k', 'Ciao Émile Zorbé!', ['ciao', 'emile', 'zor', '##be', '!'],
        ['O', 'B-PERSON', 'I-PERSON', 'I-PERSON', 'O']),
    # whitespace tokens, one span of two tokens, a code point outside the BMP before it
    rec('nvidia_nemotron', '\U0001f600 Zed Qux, call 555-0100', ['\U0001f600', 'Zed', 'Qux,', 'call', '555-0100'],
        ['O', 'B-FIRST_NAME', 'I-FIRST_NAME', 'O', 'B-PHONE_NUMBER']),
    rec('gretel_finance', 'Nothing private here', ['Nothing', 'private', 'here'], ['O', 'O', 'O']),
    # an orphan I- label opens a span; a [UNK] token on an O label is fine
    rec('finer_139', 'Total [x] 5 units', ['Total', '[UNK]', '5', 'units'], ['O', 'O', 'I-FINANCIAL_ENTITY', 'O']),
    # a labelled [UNK] token has no place in the text: the document is left out
    rec('gretel_finance', 'Hello ???', ['Hello', '[UNK]'], ['O', 'B-NAME']),
]
KEPT = ['nvidia_nemotron:5', 'gretel_finance:6']
LEFT_OUT = ['ai4privacy_400k:1', 'few_nerd:2', 'ai4privacy_300k:3', 'isotonic_pii_200k:4', 'finer_139:7']


class PiiBench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.folder = self.data / PUBLIC_SETS[SET]['folder']
        self.write(ROWS)

    def write(self, rows):
        (self.folder / 'data').mkdir(parents=True, exist_ok=True)
        self.path = self.folder / 'data' / 'test.jsonl'
        self.path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
        self.digest = hashlib.sha256(self.path.read_bytes()).hexdigest()

    def load(self, digest=None):
        spec = {**PUBLIC_SETS[SET], 'files': {'data/test.jsonl': digest or self.digest}}
        err = io.StringIO()
        with mock.patch.dict(PUBLIC_SETS, {SET: spec}), contextlib.redirect_stderr(err):
            docs = load_public(SET, self.data)
        return docs, err.getvalue()

    def doc(self, doc_id):
        return self.load()[0][(SET, doc_id)]

    def test_ids_parts_languages(self):
        docs, err = self.load()
        self.assertTrue(docs.data_matches_published)
        self.assertEqual([k for _, k in docs], KEPT)
        for _, doc_id in docs:
            self.assertRegex(doc_id, r'^[a-z0-9_]+:\d+$')
        self.assertEqual({d['part']: d['lang'] for d in docs.values()},
                         {'nvidia_nemotron': 'en', 'gretel_finance': 'und'})

    def test_no_ai4privacy_document(self):
        docs, _ = self.load()
        self.assertEqual({d['part'] for d in docs.values()} & {'ai4privacy_300k', 'ai4privacy_400k'}, set())
        self.assertFalse(any(k.startswith('ai4privacy') for _, k in docs))
        self.assertEqual(PUBLIC_SETS[SET]['trained_on'], ['ai4privacy_300k', 'ai4privacy_400k'])
        self.assertFalse(set(PUBLIC_SETS[SET]['trained_on']) & set(PUBLIC_SETS[SET]['parts']))

    def test_no_trained_on_or_excluded_document(self):
        docs, err = self.load()
        spec = PUBLIC_SETS[SET]
        self.assertEqual({d['part'] for d in docs.values()}, {'nvidia_nemotron', 'gretel_finance'})
        for _, doc_id in docs:
            self.assertNotIn(doc_id, LEFT_OUT)
        self.assertEqual(spec['parts'], {'nvidia_nemotron': 10000, 'gretel_finance': 3874})
        self.assertEqual(set(spec['excluded']), {'isotonic_pii_200k', 'conll2003', 'few_nerd', 'multinerd',
                                                 'wikiann', 'finer_139'})
        self.assertTrue(all(spec['excluded'].values()))
        self.assertFalse(set(spec['excluded']) & set(spec['parts']))
        self.assertEqual(spec['english'], ['nvidia_nemotron'])
        self.assertNotIn('unknown part', err)

    def test_offsets_and_labels(self):
        d = self.doc('nvidia_nemotron:5')
        self.assertEqual([(d['text'][g['start']:g['end']], g['type']) for g in d['gold']],
                         [('Zed Qux,', 'first_name'), ('555-0100', 'phone_number')])
        self.assertEqual(d['gold'][0]['start'], 2)  # code points, not UTF-16 units
        self.assertEqual(self.doc('gretel_finance:6')['gold'], [])

    def test_unalignable_document_left_out_with_one_warning(self):
        docs, err = self.load()
        self.assertNotIn((SET, 'gretel_finance:8'), docs)
        lines = err.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn('1 documents left out', lines[0])

    def test_hash_mismatch_warns_once_and_continues(self):
        docs, err = self.load('0' * 64)
        self.assertEqual(len(docs), len(KEPT))
        self.assertFalse(docs.data_matches_published)
        hash_lines = [ln for ln in err.splitlines() if 'differs' in ln]
        self.assertEqual(len(hash_lines), 1)
        self.assertIn(str(self.path), hash_lines[0])

    def test_span_outside_text_stops_with_document_id(self):
        # the tokens fit the text, but a wrong text makes no sense here; build a span past the end instead
        with mock.patch('opamibench.public.piibench_gold', return_value=[{'start': 0, 'end': 99, 'type': 'x'}]):
            with self.assertRaises(ValueError) as cm:
                self.load()
        self.assertIn('nvidia_nemotron:5', str(cm.exception))

    def test_registry(self):
        spec = PUBLIC_SETS[SET]
        self.assertEqual(spec['rule'], 'redact')
        self.assertEqual(spec['revision'], '713f76a486e83c498ab173076abc9cca63918ae3')
        self.assertEqual(sum(spec['parts'].values()), spec['rows'])
        self.assertEqual(len(spec['files']['data/test.jsonl']), 64)


if __name__ == '__main__':
    unittest.main()
