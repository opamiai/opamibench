"""Tonic PrivacyBench loader and the alnum rule, on a tiny hand-made JSONL fixture (no Tonic data)."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opamibench import public
from opamibench.public import PUBLIC_SETS, count_public, load_public

SET = 'tonic-privacybench'


def row(text, spans):
    return json.dumps({'text': text, 'ground_truth_spans': [
        {'start': s, 'end': e, 'label': 'x'} for s, e in spans]})


class Loader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        d = self.data / 'tonic-privacybench' / 'human_annotations'
        d.mkdir(parents=True)
        (d / 'ann_acme.jsonl').write_text(
            row('Ann Lee, 12', [(0, 7), (9, 11), (9, 11)]) + '\n' + row('none', []) + '\n', encoding='utf-8')
        (d / 'ann_acme_documents.jsonl').write_text(row('Bob', [(0, 3)]) + '\n', encoding='utf-8')
        spec = {**PUBLIC_SETS[SET], 'files': {'human_annotations/ann_acme.jsonl': None,
                                              'human_annotations/ann_acme_documents.jsonl': None}}
        p = mock.patch.dict(PUBLIC_SETS, {SET: spec})
        p.start()
        self.addCleanup(p.stop)

    def test_ids_parts_and_every_span_kept(self):
        docs = load_public(SET, self.data)
        self.assertEqual(sorted(i for _, i in docs), ['ann_acme:1', 'ann_acme:2', 'ann_acme_documents:1'])
        d = docs[(SET, 'ann_acme:1')]
        self.assertEqual((d['part'], d['lang']), ('ann_acme', 'en'))
        self.assertEqual(len(d['gold']), 3)  # the duplicate span is kept
        self.assertEqual(docs[(SET, 'ann_acme:2')]['gold'], [])

    def test_hash_warning(self):
        f = 'human_annotations/ann_acme.jsonl'
        PUBLIC_SETS[SET]['files'][f] = '0' * 64
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            docs = load_public(SET, self.data)
        self.assertIn('differs from the file of the published run', err.getvalue())
        self.assertFalse(docs.data_matches_published)


class Registry(unittest.TestCase):
    def test_real_registry_pins_12_files(self):
        real = public.PUBLIC_SETS
        self.assertEqual(len(real[SET]['files']), 12)
        self.assertEqual(sum(real[SET]['parts'].values()), real[SET]['rows'])


class Alnum(unittest.TestCase):
    def hidden(self, text, gold, mask):
        c = count_public('alnum', text, [gold], [mask])
        return c['fully_hidden'], c['any_overlap'], c['prec_total']

    def test_space_and_hyphen_holes_are_hidden(self):
        # "AB-12 34": mask covers letters and digits, not "-" or " "
        self.assertEqual(self.hidden('AB-12 34', (0, 8), (0, 2)), (0, 1, 0))
        c = count_public('alnum', 'AB-12 34', [(0, 8)], [(0, 2), (3, 5), (6, 8)])
        self.assertEqual(c['fully_hidden'], 1)

    def test_unmasked_letter_or_digit_is_not_hidden(self):
        self.assertEqual(self.hidden('AB-12', (0, 5), (0, 1))[0], 0)
        c = count_public('alnum', 'AB-12', [(0, 5)], [(0, 2), (3, 4)])  # the last digit is open
        self.assertEqual((c['fully_hidden'], c['any_overlap']), (0, 1))

    def test_gold_without_alnum_counts_as_hidden(self):
        # Same as the internal code: all() over no characters is True, so a gold span such as "--"
        # is fully hidden even with an empty mask. It still counts as a gold span, with no overlap.
        c = count_public('alnum', 'a -- b', [(2, 4)], [])
        self.assertEqual((c['gold_spans'], c['fully_hidden'], c['any_overlap']), (1, 1, 0))

    def test_no_precision(self):
        rows = public._row(SET, 'all', None, count_public('alnum', 'Ann', [(0, 3)], [(0, 3)]), 1, 0)
        self.assertIsNone(rows['precision'])
        self.assertIsNone(rows['precision_kind'])


if __name__ == '__main__':
    unittest.main()
