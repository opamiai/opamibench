"""Checks results/public-breakdown.json against results/public-sets.json (stdlib only, no download)."""
import json
import unittest
from collections import defaultdict
from pathlib import Path

from tests.test_public_reproduce import TOLERANCE

ROOT = Path(__file__).resolve().parent.parent
COUNTS = ("gold_spans", "fully_hidden", "missed")


class BreakdownTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = json.loads((ROOT / "results" / "public-sets.json").read_text())["results"]
        rows = json.loads((ROOT / "results" / "public-breakdown.json").read_text())["rows"]
        cls.groups = defaultdict(lambda: defaultdict(list))
        for r in rows:
            cls.groups[(r["set"], r["system"])][r["group"]].append(r)

    def test_no_piibench(self):
        for set_id, _ in self.groups:
            self.assertNotIn("piibench", set_id)

    def test_every_system_has_one_all_row_and_an_entry(self):
        for (set_id, system), g in self.groups.items():
            with self.subTest(set=set_id, system=system):
                self.assertIn(system, self.results[set_id])
                self.assertEqual(len(g["all"]), 1)

    def test_all_row_matches_entry(self):
        for (set_id, system), g in self.groups.items():
            entry = self.results[set_id][system]
            row = g["all"][0]
            allowed = (entry["known_gap"]["points"] if "known_gap" in entry else TOLERANCE) + 1e-9
            with self.subTest(set=set_id, system=system):
                self.assertLessEqual(abs(100 * row["fully_hidden"] / row["gold_spans"] - entry["fully_hidden"]), allowed)
                if entry["precision"] is not None:
                    self.assertLessEqual(abs(100 * row["prec_hit"] / row["prec_total"] - entry["precision"]), allowed)
                self.assertEqual(row["precision_kind"], entry["precision_kind"])

    def test_rows_sum_to_all(self):
        for (set_id, system), g in self.groups.items():
            total = g["all"][0]
            for group in ("lang", "type"):
                with self.subTest(set=set_id, system=system, group=group):
                    for c in COUNTS:
                        self.assertEqual(sum(r[c] for r in g[group]), total[c], c)

    def test_missed_is_gold_minus_hidden(self):
        for (set_id, system), g in self.groups.items():
            for r in (x for rows in g.values() for x in rows):
                self.assertEqual(r["missed"], r["gold_spans"] - r["fully_hidden"])

    def test_every_committed_prediction_file_has_rows(self):
        for f in sorted((ROOT / "predictions" / "public").rglob("*.jsonl")):
            with self.subTest(file=f.relative_to(ROOT).as_posix()):
                self.assertIn((f.parent.name, f.stem), self.groups)


if __name__ == "__main__":
    unittest.main()
