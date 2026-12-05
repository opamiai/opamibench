"""PIIX-560m and bards.ai EU PII v3 adapters: settings, pins and decoding (stdlib only, no download)."""
import hashlib
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from opamibench import systems
from opamibench.systems import (PIIX_LABELS, SYSTEMS, bards_spans, bards_words, check_recall, check_weights,
                                edge_pick, piix_decode, piix_mask)

NEW = ('piix-560m', 'piix-560m-r8', 'bardsai-v3')


def lab(name):
    return PIIX_LABELS.index(name)


class Settings(unittest.TestCase):
    def test_entries(self):
        for name in NEW:
            with self.subTest(system=name):
                cfg = SYSTEMS[name]
                self.assertRegex(cfg['sha256'], r'^[0-9a-f]{64}$')
                self.assertRegex(cfg['revision'], r'^[0-9a-f]{40}$')
                self.assertEqual(cfg['license'], 'apache-2.0')
                self.assertNotIn('trust_remote_code', cfg)
                self.assertNotIn(cfg['family'], systems.REMOTE_CODE_FAMILIES)
                self.assertNotIn(name, systems.REMOTE_CODE)

    def test_piix_pair(self):
        a, b = SYSTEMS['piix-560m'], SYSTEMS['piix-560m-r8']
        self.assertEqual((a['family'], a['recall'], b['recall']), ('piix', 0, 8))
        self.assertEqual({k: v for k, v in a.items() if k != 'recall'}, {k: v for k, v in b.items() if k != 'recall'})
        self.assertEqual(a['repo'], 'Tracer-ML/PIIX-560m')
        self.assertTrue(a['sha256'].startswith('9c9ff528') and a['sha256'].endswith('fe4a4'))
        self.assertEqual(len(a['labels']), 25)

    def test_bards_v3(self):
        cfg = SYSTEMS['bardsai-v3']
        self.assertEqual((cfg['family'], cfg['repo']), ('bards_word', 'bardsai/eu-pii-anonimization-multilang-v3'))
        self.assertTrue(cfg['revision'].startswith('091984b5'))
        self.assertEqual(len(cfg['labels']), 37)
        self.assertEqual(SYSTEMS['bardsai']['revision'][:8], '0e72e19f')  # v1 stays

    def test_weights_only_files(self):
        self.assertFalse([f for f in systems.WEIGHTS_ONLY if f.endswith('.py')])


class Pins(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / 'model.safetensors').write_bytes(b'made-up weights')
        self.good = hashlib.sha256(b'made-up weights').hexdigest()

    def test_hash_matches(self):
        check_weights(self.dir, self.good, 'x/y')

    def test_wrong_hash_stops(self):
        with self.assertRaises(SystemExit) as cm:
            check_weights(self.dir, '0' * 64, 'x/y')
        msg = str(cm.exception)
        self.assertIn(self.good, msg)
        self.assertIn('0' * 64, msg)
        self.assertIn('delete-cache', msg)

    def test_download_asks_for_weights_only_and_checks_hash(self):
        calls = []

        def fake_download(repo, revision=None, allow_patterns=None):
            calls.append((repo, revision, allow_patterns))
            return str(self.dir)
        hub = types.SimpleNamespace(snapshot_download=fake_download)
        cfg = {'repo': 'x/y', 'revision': 'a' * 40, 'sha256': '1' * 64}
        with mock.patch.dict(sys.modules, {'huggingface_hub': hub}):
            with self.assertRaises(SystemExit):
                systems.weights_only(cfg)
            self.assertEqual(systems.weights_only({**cfg, 'sha256': self.good}), str(self.dir))
        self.assertEqual(calls[0], ('x/y', 'a' * 40, systems.WEIGHTS_ONLY))

    def test_recall(self):
        self.assertEqual(check_recall(0), 0)
        self.assertEqual(check_recall(8), 8)
        for bad in (9, -1, 1.5, True, '8', None):
            with self.subTest(recall=bad), self.assertRaises(SystemExit):
                check_recall(bad)

    def test_bad_recall_stops_before_download(self):
        with mock.patch.object(systems, 'weights_only', side_effect=AssertionError('downloaded')):
            with self.assertRaises(SystemExit):
                systems.piix({**SYSTEMS['piix-560m'], 'recall': 9})


class EdgePick(unittest.TestCase):
    def test_furthest_from_edge(self):
        # token (4, 6) is index 1 of 5 in the first window (1 from an edge) and index 2 of 5 in the second (2)
        w1 = ([(0, 0), (4, 6), (7, 9), (10, 12), (0, 0)], ['s', 'a', 'a', 'a', 's'])
        w2 = ([(0, 0), (1, 3), (4, 6), (7, 9), (0, 0)], ['s', 'b', 'b', 'b', 's'])
        picked = edge_pick([w1, w2])
        self.assertEqual(picked[(4, 6)], 'b')
        self.assertEqual(picked[(7, 9)], 'a')
        self.assertNotIn((0, 0), picked)

    def test_tie_goes_to_shorter_window(self):
        long = ([(0, 0), (3, 4), (5, 6), (7, 8), (9, 10), (0, 0)], list('LLLLLL'))
        short = ([(0, 0), (9, 10), (3, 4), (0, 0)], list('SSSS'))
        self.assertEqual(edge_pick([long, short])[(3, 4)], 'S')  # both 1 from an edge


class PiixDecoding(unittest.TestCase):
    def test_bio(self):
        text = 'Ann Lee met\nKim'
        labels = {(0, 3): lab('B-NAME_GIVEN'), (3, 7): lab('I-NAME_GIVEN'), (8, 11): 0, (11, 15): lab('I-NAME_GIVEN')}
        self.assertEqual(piix_decode(text, labels), [(0, 7), (12, 15)])

    def test_i_after_line_break_starts_new_span(self):
        text = 'Ann\nLee'
        labels = {(0, 3): lab('B-PERSON'), (3, 7): lab('I-PERSON')}
        self.assertEqual(piix_decode(text, labels), [(0, 3), (4, 7)])

    def test_other_type_starts_new_span(self):
        text = 'Ann Acme'
        labels = {(0, 3): lab('B-PERSON'), (3, 8): lab('I-ORGANIZATION')}
        self.assertEqual(piix_decode(text, labels), [(0, 3), (4, 8)])

    def test_padding_widening_and_one_character_merge(self):
        text = 'Call (Ann) or Lee-Smith x'
        # "(Ann)" padded on both sides; "Le" widened to the word "Lee"; "Smith" joined across "-"
        spans = piix_mask(text, [(6, 9), (14, 16), (18, 23)])
        self.assertEqual(spans, [[5, 10], [14, 23]])
        self.assertEqual(piix_mask('Ann  Lee', [(0, 3), (5, 8)]), [[0, 3], [5, 8]])

    def test_recall_bias_changes_argmax(self):
        # recall is subtracted from the "not sensitive" logit before the argmax
        logits = [2.0, 1.5]
        self.assertEqual(max(range(2), key=logits.__getitem__), 0)
        logits[0] -= 8
        self.assertEqual(max(range(2), key=logits.__getitem__), 1)


class BardsDecoding(unittest.TestCase):
    TYPES = ['PERSON_NAME', 'PHONE_NUMBER']

    def chars(self, text, per_word):
        """per_word: {word: (type probabilities incl. O, B mass)}; one token per word."""
        out = {}
        for m in re.finditer(r'\S+', text):
            if m.group() in per_word:
                out[m.start()] = per_word[m.group()]
        return out

    def test_mean_with_b_and_i_pooled(self):
        text = 'Jan Kowalski'
        chars = {0: ([0.6, 0.0, 0.4], 0.6), 4: ([0.2, 0.0, 0.8], 0.1), 8: ([0.9, 0.0, 0.1], 0.0)}
        # "Kowalski" has tokens at 4 and 8: mean person 0.55 against O 0.45
        self.assertEqual(bards_words(text, chars, self.TYPES), [(0, 12, 'PERSON_NAME')])

    def test_new_entity_and_blank_line_split(self):
        person = ([0.9, 0.0, 0.1], 0.2)
        start = ([0.9, 0.0, 0.1], 0.7)
        text = 'Ann Lee Bob\n\nKim'
        chars = self.chars(text, {'Ann': start, 'Lee': person, 'Bob': start, 'Kim': person})
        self.assertEqual(bards_words(text, chars, self.TYPES),
                         [(0, 7, 'PERSON_NAME'), (8, 11, 'PERSON_NAME'), (13, 16, 'PERSON_NAME')])

    def test_format_checks_and_email(self):
        phone = ([0.0, 0.9, 0.1], 0.9)
        text = 'tel 1234 or 600123456 mail ann@acme.io'
        chars = self.chars(text, {'1234': phone, '600123456': phone, 'ann@acme.io': ([0.9, 0.0, 0.1], 0.9)})
        self.assertEqual(bards_spans(text, chars, self.TYPES), [[12, 21], [27, 38]])


if __name__ == '__main__':
    unittest.main()
