"""An entry with aggregates-only raw outputs must not say its raw output is in the repo."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class AggregatesOnlyNoteTest(unittest.TestCase):
    def test_note_does_not_claim_raw_output_in_repo(self):
        results = json.loads((ROOT / "results" / "public-sets.json").read_text())["results"]
        seen = 0
        for set_id, systems in results.items():
            for system, e in systems.items():
                if not str(e.get("raw_outputs", "")).startswith("aggregates only"):
                    continue
                seen += 1
                note = e.get("note", "")
                with self.subTest(set=set_id, system=system):
                    self.assertNotIn("exact set of spans", note)
                    self.assertNotIn("The raw output is", note)
        self.assertEqual(seen, 9)


if __name__ == "__main__":
    unittest.main()
