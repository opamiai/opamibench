"""export-hf writes four JSONL files and a card from the committed results files (stdlib only)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "tests" / "check_forbidden_terms.py"
FILES = ["README.md", "breakdown.jsonl", "public_sets.jsonl", "published.jsonl", "reported.jsonl"]


def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "opamibench", "export-hf", *args], cwd=ROOT,
                          capture_output=True, text=True)


def rows(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()]


class ExportHf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name) / "hf"
        cls.done = run_cli(str(cls.out))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_exit_and_exact_file_list(self):
        self.assertEqual(self.done.returncode, 0, self.done.stderr)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), FILES)

    def test_no_forbidden_keys_and_run_by_everywhere(self):
        for name in FILES[1:]:
            data = rows(self.out / name)
            self.assertTrue(data, name)
            for r in data:
                self.assertFalse({"text", "gold", "spans"} & set(r), name)
                self.assertTrue(r.get("run_by"), name)

    def test_run_by_sources(self):
        self.assertEqual({r["run_by"] for r in rows(self.out / "published.jsonl")}, {"Opami"})
        reported = json.loads((ROOT / "results" / "public-reported.json").read_text())["reported"]
        want = {r["run_by"] for v in reported.values() for r in v}
        got = {r["run_by"] for r in rows(self.out / "reported.jsonl")}
        self.assertEqual(got, want)
        self.assertNotIn("Opami", got)

    def test_row_counts_match_sources(self):
        sets = json.loads((ROOT / "results" / "public-sets.json").read_text())["results"]
        self.assertEqual(len(rows(self.out / "public_sets.jsonl")), sum(len(v) for v in sets.values()))
        pub = json.loads((ROOT / "results" / "published.json").read_text())
        self.assertEqual(len(rows(self.out / "published.jsonl")), sum(len(v) for v in pub.values()))
        brk = json.loads((ROOT / "results" / "public-breakdown.json").read_text())["rows"]
        self.assertEqual(len(rows(self.out / "breakdown.jsonl")), len(brk))

    def test_card(self):
        card = (self.out / "README.md").read_text(encoding="utf-8")
        self.assertTrue(card.startswith("---\n"))
        self.assertIn("license: cc-by-4.0", card)
        self.assertIn("task_categories:", card)
        self.assertIn("github.com/opamiai/opamibench", card)
        self.assertIn("No model, no set text, no gold labels and no predictions", card)
        from opamibench import public
        exported = {r["set"] for r in rows(self.out / "public_sets.jsonl")}
        self.assertTrue(exported)
        for set_id in exported:
            line = next((l for l in card.splitlines() if l.startswith(f"- `{set_id}`:")), None)
            self.assertIsNotNone(line, set_id)
            self.assertIn(public.PUBLIC_SETS[set_id]["url"], line)
        self.assertIn("REDACT Dataset Terms", card)
        self.assertIn("gated", card)
        self.assertIn("CC BY 4.0 on its dataset page", card)

    def test_nonempty_dir_stops_with_one_line(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "x").write_text("keep")
            r = run_cli(d)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1)
            self.assertEqual([p.name for p in Path(d).iterdir()], ["x"])

    def test_empty_existing_dir_is_fine(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_cli(d).returncode, 0)

    @unittest.skipUnless(shutil.which("git"), "git not on PATH")
    def test_forbidden_terms_check_passes_on_output(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as terms:
            shutil.copytree(self.out, repo, dirs_exist_ok=True)
            tf = Path(terms) / "terms.txt"
            tf.write_text("zebracorn\n", encoding="utf-8")  # a made-up term; the real list is outside the repo
            if os.environ.get("OPAMIBENCH_FORBIDDEN_TERMS"):
                tf = Path(os.environ["OPAMIBENCH_FORBIDDEN_TERMS"]).expanduser()
            env["OPAMIBENCH_FORBIDDEN_TERMS"] = str(tf)
            for cmd in (["init", "-q"], ["add", "-A"],
                        ["-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                         "commit", "-qm", "export"]):
                subprocess.run(["git", "-C", repo, *cmd], check=True, env=env, capture_output=True)
            r = subprocess.run([sys.executable, str(CHECK), "--repo", repo], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
