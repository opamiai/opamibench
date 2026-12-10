"""PII-TRACE loader: tiny fabricated fixture in the set's real format (one JSON conversation per line).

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
from opamibench.public import PUBLIC_SETS, load_public

SET = 'pii-trace'
CONVS = [
    {'id': 'trace-aaa',
     'turns': [{'turn': 0, 'user': 'Hi, I am Zed Qux.', 'assistant': 'Hello.'},
               {'turn': 1, 'user': 'No details here.', 'assistant': 'Ok.'},
               {'turn': 2, 'user': 'Mail zq@example.com or é\U0001f600 12', 'assistant': 'Sent.'}],
     'spans': [{'label': 'private_person', 'turn': 0, 'source': 'user', 'start': 9, 'end': 16, 'text': 'Zed Qux'},
               {'label': 'private_email', 'turn': 2, 'source': 'user', 'start': 5, 'end': 19, 'text': 'zq@example.com'},
               {'label': 'account_number', 'turn': 2, 'source': 'user', 'start': 23, 'end': 25, 'text': '12'}]},
    {'id': 'trace-bbb',
     'turns': [{'turn': 0, 'user': 'Nothing private.', 'assistant': 'Fine.'}],
     'spans': []},
]


class Trace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.folder = self.data / PUBLIC_SETS[SET]['folder']
        self.write(CONVS)

    def write(self, convs):
        (self.folder / 'data').mkdir(parents=True, exist_ok=True)
        self.path = self.folder / 'data' / 'train.jsonl'
        self.path.write_text(''.join(json.dumps(c, ensure_ascii=False) + '\n' for c in convs), encoding='utf-8')
        self.digest = hashlib.sha256(self.path.read_bytes()).hexdigest()

    def load(self, digest=None):
        spec = {**PUBLIC_SETS[SET], 'files': {'data/train.jsonl': digest or self.digest}}
        err = io.StringIO()
        with mock.patch.dict(PUBLIC_SETS, {SET: spec}), contextlib.redirect_stderr(err):
            docs = load_public(SET, self.data)
        return docs, err.getvalue()

    def test_ids_offsets_labels(self):
        docs, err = self.load()
        self.assertEqual(err, '')
        self.assertTrue(docs.data_matches_published)
        self.assertEqual(list(docs), [(SET, 'trace-aaa:0'), (SET, 'trace-aaa:1'), (SET, 'trace-aaa:2'),
                                      (SET, 'trace-bbb:0')])
        d = docs[(SET, 'trace-aaa:0')]
        self.assertEqual((d['part'], d['lang'], d['text']), ('conversations', 'en', 'Hi, I am Zed Qux.'))
        self.assertEqual(d['gold'], [{'start': 9, 'end': 16, 'type': 'private_person'}])
        self.assertEqual(d['text'][9:16], 'Zed Qux')
        self.assertEqual(docs[(SET, 'trace-aaa:1')]['gold'], [])
        self.assertEqual(docs[(SET, 'trace-bbb:0')]['gold'], [])

    def test_code_point_offsets(self):
        d = load_public_doc(self, 'trace-aaa:2')
        self.assertEqual([d['text'][g['start']:g['end']] for g in d['gold']], ['zq@example.com', '12'])
        self.assertEqual([g['type'] for g in d['gold']], ['private_email', 'account_number'])

    def test_ids_hold_no_text(self):
        docs, _ = self.load()
        for _, doc_id in docs:
            self.assertRegex(doc_id, r'^trace-[a-z0-9-]+:\d+$')

    def test_hash_mismatch_warns_once_and_continues(self):
        docs, err = self.load('0' * 64)
        self.assertEqual(len(docs), 4)
        self.assertFalse(docs.data_matches_published)
        lines = err.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn('differs', lines[0])
        self.assertIn(str(self.path), lines[0])
        self.assertIn(public.PII_TRACE_PARQUET_SHA256, lines[0])

    def test_span_outside_text_stops_with_document_id(self):
        bad = json.loads(json.dumps(CONVS))
        bad[0]['spans'][0]['end'] = 99
        self.write(bad)
        with self.assertRaises(ValueError) as cm:
            self.load()
        self.assertIn('trace-aaa:0', str(cm.exception))

    def test_span_in_assistant_message_stops(self):
        bad = json.loads(json.dumps(CONVS))
        bad[0]['spans'][0]['source'] = 'assistant'
        self.write(bad)
        with self.assertRaises(ValueError) as cm:
            self.load()
        self.assertIn('trace-aaa', str(cm.exception))

    def test_registry(self):
        spec = PUBLIC_SETS[SET]
        self.assertEqual(spec['rule'], 'redact')
        self.assertEqual(spec['revision'], '1c3eb67bbd43e8571b4433a9d3d76271f9970eb9')
        self.assertEqual(sum(spec['parts'].values()), spec['rows'])
        self.assertEqual(spec.get('trained_on', []), [])


def load_public_doc(case, doc_id):
    docs, _ = case.load()
    return docs[(SET, doc_id)]


if __name__ == '__main__':
    unittest.main()
