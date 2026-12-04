"""predictions/*.jsonl and results/published.json name the same systems (stdlib only)."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class PredictionsNamedTest(unittest.TestCase):
    def test_files_match_published_systems(self):
        files = {p.stem for p in (ROOT / "predictions").glob("*.jsonl")}
        systems = set(json.loads((ROOT / "results" / "published.json").read_text()))
        no_rows = sorted(files - systems)
        no_file = sorted(systems - files)
        if no_rows or no_file:
            self.fail(
                "predictions/*.jsonl and results/published.json differ.\n"
                "Files with no published rows: "
                + (", ".join(f"predictions/{s}.jsonl" for s in no_rows) or "none")
                + "\nPublished systems with no file: "
                + (", ".join(no_file) or "none")
            )


if __name__ == "__main__":
    unittest.main()
