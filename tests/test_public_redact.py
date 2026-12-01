"""REDACT loader: a tiny hand-made file in REDACT's shape. No REDACT text or gold is used."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from opamibench import systems
from opamibench.public import PUBLIC_SETS, count_public, load_public, score_public

TEXT = 'Ann Lee met Bob at 5 Main St'


def rec(lang='EN', text=TEXT, entities=(), record_id='r1'):
    return {'record_id': record_id, 'text': text, 'axes': {'language': lang}, 'entities': list(entities)}


def ent(start, end, kind='person'):
    return {'start': start, 'end': end, 'entity_type': kind}


class RedactLoader(unittest.TestCase):
    def load(self, records):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / 'redact'
        folder.mkdir()
        (folder / 'pii_benchmark_sample1000.json').write_text(json.dumps(records), encoding='utf-8')
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            docs = load_public('redact', tmp.name)
        return docs, err.getvalue()

    def test_null_start_dropped(self):
        docs, _ = self.load([rec(entities=[ent(0, 7), ent(None, None), {'start': None, 'end': 5}, ent(12, 15)])])
        gold = docs[('redact', 'sample1000:0000')]['gold']
        self.assertEqual([(g['start'], g['end']) for g in gold], [(0, 7), (12, 15)])

    def test_duplicate_record_id_kept_as_two_documents(self):
        docs, _ = self.load([rec(record_id='same'), rec(record_id='same', lang='ES')])
        self.assertEqual(list(docs), [('redact', 'sample1000:0000'), ('redact', 'sample1000:0001')])
        d = docs[('redact', 'sample1000:0001')]
        self.assertEqual((d['part'], d['lang'], d['set']), ('sample1000', 'es', 'redact'))

    def test_language_codes(self):
        langs = ['EN', 'ES', 'FR', 'FR_CA', 'PT_BR', 'PT_EU', 'DE']
        docs, _ = self.load([rec(lang=c) for c in langs])
        self.assertEqual([d['lang'] for d in docs.values()], ['en', 'es', 'fr', 'fr', 'pt', 'pt', 'de'])

    def test_ids_are_four_digits(self):
        docs, _ = self.load([rec() for _ in range(12)])
        self.assertEqual(list(docs)[-1], ('redact', 'sample1000:0011'))

    def test_hash_warning(self):
        _, err = self.load([rec()])
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn('differs', err)
        self.assertIn(PUBLIC_SETS['redact']['files']['pii_benchmark_sample1000.json'], err)

    def test_mask_span_precision_touching_and_overlapping(self):
        docs, _ = self.load([rec(entities=[ent(0, 7), ent(12, 15), ent(19, 28)])])
        # [0,3)+[3,7) touch and merge; [5,9) overlaps and extends the merge to [0,9);
        # [12,14) misses the end of "Bob"; [16,18) lies in "at" (no gold)
        preds = {('redact', 'sample1000:0000'): {'spans': [[0, 3], [3, 7], [5, 9], [12, 14], [16, 18]]}}
        row = score_public(preds, docs)[0]
        c = row['counts']
        # merged: [0,9) [12,14) [16,18); hidden: Ann Lee only; precision: 2 of 3 merged spans touch gold
        self.assertEqual((c['gold_spans'], c['fully_hidden'], c['any_overlap']), (3, 1, 2))
        self.assertEqual((c['prec_hit'], c['prec_total']), (2, 3))
        self.assertEqual(row['precision_kind'], 'mask spans')
        self.assertEqual(count_public('redact', TEXT, [(0, 7)], [(0, 3), (3, 7)])['prec_total'], 1)

    def test_redact_prompt_labels(self):
        for name in ('urchade', 'nuner', 'knowledgator', 'fastino'):
            labels = systems.system_config(name, 'redact')['labels']
            self.assertEqual(len(labels), 46, name)
            self.assertNotEqual(labels, systems.system_config(name)['labels'], name)


if __name__ == '__main__':
    unittest.main()
