"""Run: python -m unittest discover tests  (stdlib only, about 10 seconds)."""
import json
import unittest
from pathlib import Path

from opamibench.score import count, load_data, read_predictions, score, summary
from opamibench.systems import chunks

ROOT = Path(__file__).resolve().parent.parent


class Score(unittest.TestCase):
    def test_counts(self):
        # gold [0,5) fully masked, gold [10,14) half masked; [20,25) masked by mistake
        c = count(30, [(0, 5), (10, 14)], [(0, 3), (2, 5), (12, 14), (20, 25)])
        self.assertEqual((c['fully_hidden'], c['any_overlap']), (1, 2))
        self.assertEqual((c['char_tp'], c['char_fp'], c['char_fn']), (7, 5, 2))
        s = summary(c)
        self.assertEqual(s['fully_hidden_share'], 0.5)
        self.assertAlmostEqual(s['false_positive_characters_per_1000'], 1000 * 5 / 30)

    def test_clean_control(self):
        self.assertEqual(count(10, [], [(1, 2)], clean_control=True)['clean_fp_docs'], 1)
        self.assertEqual(count(10, [], [], clean_control=True)['clean_fp_docs'], 0)

    def test_partial_labels_recall_only(self):
        c = count(30, [(0, 5)], [(0, 5), (20, 25)], complete_labels=False)
        self.assertEqual((c['fully_hidden'], c['char_fp'], c['precision_chars']), (1, 0, 0))
        s = summary(c)
        self.assertEqual(s['fully_hidden_share'], 1.0)
        self.assertIsNone(s['character_mask_precision'])
        self.assertIsNone(s['false_positive_characters_per_1000'])

    def test_bad_span_rejected(self):
        with self.assertRaises(ValueError):
            count(10, [], [(5, 11)])

    def test_published_results_reproduce(self):
        published = json.loads((ROOT / 'results/published.json').read_text())
        docs = load_data()
        for name, rows in published.items():
            got = score(read_predictions(ROOT / f'predictions/{name}.jsonl'), docs)
            self.assertEqual(json.loads(json.dumps(got)), rows, name)

    def test_chunks_cover_text(self):
        for text in ('a' * 1500, 'word ' * 400, 'line\n' * 300, ''):
            pieces = chunks(text)
            self.assertEqual(''.join(p for _, p in pieces), text)
            self.assertTrue(all(len(p) <= 600 for _, p in pieces[:-1]))


if __name__ == '__main__':
    unittest.main()
