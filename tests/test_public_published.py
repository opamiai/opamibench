"""Checks results/public-sets.json (stdlib only, no download)."""
import json
import re
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYS = {"fully_hidden", "precision", "precision_kind", "run_date", "source",
        "rerunnable", "raw_outputs", "note", "run_by"}
OPTIONAL = {"known_gap", "native"}
SET_IDS = {"pii-arena-en", "pii-arena-multi", "redact", "tonic-privacybench", "pii-trace", "spy"}


def _valid_day(s):
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return False
    try:
        date.fromisoformat(s)
    except ValueError:
        return False
    return True


def _valid_run_date(s):
    if not isinstance(s, str):
        return False
    parts = s.split("/")
    return len(parts) in (1, 2) and all(_valid_day(p) for p in parts) and parts == sorted(parts)


class PublicSetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((ROOT / "results" / "public-sets.json").read_text())
        cls.systems = set(json.loads((ROOT / "opamibench" / "systems.json").read_text()))

    def entries(self):
        self.assertEqual(list(self.data), ["results"])
        for set_id, per_system in self.data["results"].items():
            for system, entry in per_system.items():
                yield set_id, system, entry

    def test_systems_known_or_not_rerunnable(self):
        for set_id, system, e in self.entries():
            with self.subTest(set=set_id, system=system):
                if system not in self.systems:
                    self.assertIs(e["rerunnable"], False)
                    self.assertTrue(e["note"].strip())

    def test_entry_shape(self):
        for set_id, system, e in self.entries():
            with self.subTest(set=set_id, system=system):
                self.assertFalse(KEYS - set(e))
                self.assertFalse(set(e) - KEYS - OPTIONAL)
                self.assertTrue(_valid_run_date(e["run_date"]), e["run_date"])
                self.assertTrue(e["source"].strip())
                self.assertIsInstance(e["rerunnable"], bool)
                self.assertIsInstance(e["note"], str)
                self.assertIsInstance(e["fully_hidden"], (int, float))
                self.assertTrue(0 <= e["fully_hidden"] <= 100)
                if e["precision"] is not None:
                    self.assertTrue(0 <= e["precision"] <= 100)
                    self.assertIn(e["precision_kind"], ("characters", "mask spans"))
                self.assertTrue(e["run_by"].strip())
                if "native" in e:
                    self.assertEqual(set(e["native"]), {"metric", "value", "scorer_url", "scorer_revision"})
                if "known_gap" in e:
                    self.assertEqual(set(e["known_gap"]), {"points", "cause"})

    def test_set_ids(self):
        self.assertEqual(set(self.data["results"]), SET_IDS)
        try:
            from opamibench.public import PUBLIC_SETS
        except ImportError:
            self.skipTest("opamibench/public.py does not exist yet")
        ids = {s if isinstance(s, str) else getattr(s, "id", None) or s["id"] for s in PUBLIC_SETS}
        self.assertLessEqual(SET_IDS, ids)


PARTS = {
    "pii-arena-en": {"nemotron-pii", "ameau01", "kiji-en", "privy", "tonicai", "nym-en", "dialogpii-en"},
    "pii-arena-multi": {"kiji-multi", "nym-multi", "dialogpii-multi", "redact-multi"},
    "redact": {"sample1000"},
    "pii-trace": {"conversations"},
    "spy": {"medical_consultations", "legal_questions"},
    "tonic-privacybench": {
        f"{name}{kind}"
        for name in ("daniel_lincoln_financial_group", "isabella_chipotle", "megan_donovan_eli_lilly",
                     "morgan_morgan_stanley", "nora_caterpillar", "renee_tyson_foods")
        for kind in ("", "_documents")
    },
}
ROW_ID = {
    "pii-arena-en": re.compile(r"\S+"),
    "pii-arena-multi": re.compile(r"\S+"),
    "redact": re.compile(r"\d{4}"),
    "pii-trace": re.compile(r"\d+"),
    "spy": re.compile(r"[1-9]\d*"),
    "tonic-privacybench": re.compile(r"[1-9]\d*"),
}
PUBLIC = ROOT / "predictions" / "public"


class PublicRawOutputsTest(unittest.TestCase):
    """predictions/public/<set-id>/<system>.jsonl: offsets and ids only, named by results/public-sets.json."""

    @classmethod
    def setUpClass(cls):
        results = json.loads((ROOT / "results" / "public-sets.json").read_text())["results"]
        cls.named_sets = results
        cls.named = {(s, system): e["raw_outputs"]
                     for s, per in results.items() for system, e in per.items()}

    def test_part_lists_cover_set_ids(self):
        self.assertEqual(set(PARTS), SET_IDS)

    def test_aggregates_only_sets_have_no_outputs(self):
        for set_id in ("pii-trace", "spy", "piibench"):
            self.assertEqual(list((PUBLIC / set_id).glob("*")) if (PUBLIC / set_id).exists() else [], [], set_id)
        self.assertNotIn("piibench", set(self.named_sets))
        for (set_id, system), path in self.named.items():
            if set_id in ("pii-trace", "spy"):
                self.assertEqual(path, "aggregates only; outputs kept local", (set_id, system))

    def test_named_paths_exist(self):
        for (set_id, system), path in self.named.items():
            if path is None or set_id in ("pii-trace", "spy"):
                continue
            with self.subTest(set=set_id, system=system):
                self.assertEqual(path, f"predictions/public/{set_id}/{system}.jsonl")
                self.assertTrue((ROOT / path).is_file(), path)

    def test_every_file_is_named(self):
        named = {p for (s, _), p in self.named.items() if p and s not in ("pii-trace", "spy")}
        for f in sorted(PUBLIC.rglob("*.jsonl")):
            with self.subTest(file=str(f.relative_to(ROOT))):
                self.assertIn(f.relative_to(ROOT).as_posix(), named)

    def test_lines(self):
        files = sorted(PUBLIC.rglob("*.jsonl"))
        for f in files:
            set_id = f.parent.name
            with self.subTest(file=str(f.relative_to(ROOT))):
                self.assertIn(set_id, SET_IDS)
                self.assertEqual(f.parent.parent, PUBLIC)
                seen = set()
                for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                    where = f"{f.name}:{n}"
                    row = json.loads(line)
                    self.assertFalse({"text", "gold", "label", "type"} & set(row), where)
                    self.assertIn(set(row), ({"set", "id", "spans"}, {"set", "id", "skipped"}), where)
                    self.assertEqual(row["set"], set_id, where)
                    self.assertIsInstance(row["id"], str, where)
                    part, sep, rid = row["id"].partition(":")
                    self.assertTrue(sep, where)
                    self.assertIn(part, PARTS[set_id], where)
                    self.assertTrue(ROW_ID[set_id].fullmatch(rid), where)
                    self.assertNotIn(row["id"], seen, where)
                    seen.add(row["id"])
                    if "skipped" in row:
                        self.assertIsInstance(row["skipped"], str, where)
                        self.assertTrue(row["skipped"].strip(), where)
                        continue
                    self.assertIsInstance(row["spans"], list, where)
                    for span in row["spans"]:
                        self.assertIsInstance(span, list, where)
                        self.assertEqual(len(span), 2, where)
                        self.assertTrue(all(type(x) is int for x in span), where)
                        self.assertTrue(0 <= span[0] < span[1], where)


class PublicReportedTest(unittest.TestCase):
    def test_shape(self):
        data = json.loads((ROOT / "results" / "public-reported.json").read_text())
        self.assertEqual(list(data), ["reported"])
        from opamibench.public import PUBLIC_SETS
        for set_id, rows in data["reported"].items():
            self.assertIn(set_id, PUBLIC_SETS)
            self.assertNotEqual(set_id, "piibench")
            self.assertTrue(rows)
            for r in rows:
                with self.subTest(set=set_id, row=r):
                    self.assertEqual(set(r), {"system", "metric", "value", "source_url", "run_by"})
                    self.assertTrue(r["system"].strip() and r["metric"].strip() and r["run_by"].strip())
                    self.assertNotEqual(r["run_by"], "Opami")
                    self.assertIsInstance(r["value"], (int, float))
                    self.assertTrue(r["source_url"].startswith("https://"), r["source_url"])


if __name__ == "__main__":
    unittest.main()
