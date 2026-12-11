"""Tests for tests/check_forbidden_terms.py. Made-up terms only, temporary repos only."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "check_forbidden_terms.py"
TERM = "zebracorn"
OTHER = "quokkaplan"


def base_env():
    env = {k: v for k, v in os.environ.items()
           if k != "OPAMIBENCH_FORBIDDEN_TERMS" and not k.startswith("GIT_")}
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


@unittest.skipUnless(shutil.which("git"), "git not on PATH")
class ForbiddenTerms(unittest.TestCase):
    def setUp(self):
        self._repo_dir = tempfile.TemporaryDirectory()
        self._out_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._repo_dir.cleanup)
        self.addCleanup(self._out_dir.cleanup)
        self.repo = Path(self._repo_dir.name)
        self.out = Path(self._out_dir.name)
        self.env = base_env()
        self.git("init", "-q")
        self.write("README.txt", "hello\n")
        self.commit("first")

    def git(self, *args, env=None):
        cmd = ["git", "-c", "user.name=Test Person", "-c", "user.email=t@example.com",
               "-c", "commit.gpgsign=false", *args]
        return subprocess.run(cmd, cwd=self.repo, env=env or self.env, check=True,
                              capture_output=True)

    def write(self, name, data):
        path = self.repo / name
        if isinstance(data, str):
            data = data.encode("utf-8")
        path.write_bytes(data)
        self.git("add", name)

    def commit(self, message, *extra, env=None):
        self.git("commit", "-q", "-m", message, *extra, env=env)

    def terms(self, text=TERM + "\n"):
        path = self.out / "terms.txt"
        path.write_text(text, encoding="utf-8")
        return path

    def run_check(self, terms_path="default", repo=None):
        env = dict(self.env)
        if terms_path == "default":
            terms_path = self.terms()
        if terms_path is not None:
            env["OPAMIBENCH_FORBIDDEN_TERMS"] = str(terms_path)
        proc = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo or self.repo)],
                              env=env, capture_output=True, text=True)
        combined = (proc.stdout + proc.stderr).casefold()
        for term in (TERM, OTHER):
            self.assertNotIn(term, combined)
        return proc

    def head(self):
        return self.git("rev-parse", "HEAD").stdout.decode().strip()

    def test_clean_repo(self):
        p = self.run_check()
        self.assertEqual(p.returncode, 0)
        self.assertIn("no matches", p.stderr)

    def test_content_match_other_case(self):
        self.write("notes.txt", f"one\ntwo {TERM.upper()}\n")
        self.commit("add notes")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        self.assertIn("notes.txt:2", p.stdout)

    def test_name_match(self):
        self.write(f"{TERM}_notes.txt", f"inside {TERM}\n")
        self.commit("add file")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        # README.txt sorts before zebracorn_notes.txt
        self.assertIn("file #2: name matches", p.stdout)
        self.assertIn("file #2:1", p.stdout)

    def test_commit_message(self):
        self.write("a.txt", "x\n")
        self.commit(f"about {TERM}")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"commit {self.head()}: message", p.stdout)

    def test_author_name(self):
        self.write("a.txt", "x\n")
        self.commit("change", f"--author={TERM} <a@example.com>")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"commit {self.head()}: author", p.stdout)
        self.assertNotIn(": committer", p.stdout)

    def test_committer_name(self):
        self.write("a.txt", "x\n")
        env = dict(self.env, GIT_COMMITTER_NAME=TERM, GIT_COMMITTER_EMAIL="c@example.com")
        self.commit("change", env=env)
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"commit {self.head()}: committer", p.stdout)
        self.assertNotIn(": author", p.stdout)

    def test_untracked_file_ignored(self):
        (self.repo / "loose.txt").write_text(TERM + "\n")
        self.assertEqual(self.run_check().returncode, 0)

    def test_other_branch_ignored(self):
        self.git("checkout", "-q", "-b", "other")
        self.write("b.txt", "x\n")
        self.commit(f"about {TERM}")
        self.git("checkout", "-q", "-")
        self.assertEqual(self.run_check().returncode, 0)

    def test_non_utf8_file_skipped(self):
        self.write("blob.bin", b"\xff\xfe" + TERM.encode("utf-16-le"))
        self.commit("add blob")
        p = self.run_check()
        self.assertEqual(p.returncode, 0)
        self.assertIn("1 skipped", p.stderr)

    def test_comments_and_blank_lines_ignored(self):
        self.write("a.txt", f"{TERM}\n")
        self.commit("add")
        p = self.run_check(self.terms(f"# {TERM}\n\n   \n{OTHER}\n"))
        self.assertEqual(p.returncode, 0)

    def test_setup_unset(self):
        p = self.run_check(terms_path=None)
        self.assertEqual(p.returncode, 2)
        self.assertIn("OPAMIBENCH_FORBIDDEN_TERMS", p.stderr)

    def test_setup_missing_file(self):
        p = self.run_check(self.out / "nope.txt")
        self.assertEqual(p.returncode, 2)
        self.assertIn("OPAMIBENCH_FORBIDDEN_TERMS", p.stderr)

    def test_setup_only_comments(self):
        p = self.run_check(self.terms("# nothing\n\n"))
        self.assertEqual(p.returncode, 2)

    def test_setup_term_file_inside_repo(self):
        inside = self.repo / "sub" / "terms.txt"
        inside.parent.mkdir()
        inside.write_text(TERM + "\n", encoding="utf-8")
        p = self.run_check(inside)
        self.assertEqual(p.returncode, 2)
        self.assertRegex(p.stderr, re.compile("inside the repo"))

    def trailer_commit(self, message):
        self.write("t.txt", message)
        self.commit(message)
        return self.head()

    def check_trailers(self, p):
        for value in ("pangolin@example.com", "Ferdinand Madeup"):
            self.assertNotIn(value, p.stdout + p.stderr)

    def test_trailer_co_authored_by(self):
        sha = self.trailer_commit("change\n\nCo-authored-by: Ferdinand Madeup <pangolin@example.com>")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"commit {sha}: trailer Co-authored-by\n", p.stdout)
        self.assertNotIn("Signed-off-by", p.stdout)
        self.check_trailers(p)

    def test_trailer_signed_off_by(self):
        sha = self.trailer_commit("change\n\nSigned-off-by: Ferdinand Madeup <pangolin@example.com>")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"commit {sha}: trailer Signed-off-by\n", p.stdout)
        self.assertNotIn("Co-authored-by", p.stdout)
        self.check_trailers(p)

    def test_trailer_mid_message_other_case(self):
        sha = self.trailer_commit("change\n\n   cO-AuThOrEd-By: Ferdinand Madeup <pangolin@example.com>\n\nmore text")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"commit {sha}: trailer Co-authored-by\n", p.stdout)
        self.check_trailers(p)

    def test_trailer_both_keys_one_repeated(self):
        sha = self.trailer_commit(
            "change\n\nCo-authored-by: Ferdinand Madeup <pangolin@example.com>\n"
            "Signed-off-by: Ferdinand Madeup <pangolin@example.com>\n"
            "co-authored-by: Ferdinand Madeup <pangolin@example.com>")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        lines = [l for l in p.stdout.splitlines() if l.startswith("commit ")]
        self.assertEqual(lines, [f"commit {sha}: trailer Co-authored-by",
                                 f"commit {sha}: trailer Signed-off-by"])
        self.assertIn("2 matches in 0 files and 1 commits", p.stderr)
        self.check_trailers(p)

    def test_trailer_near_misses_clean(self):
        self.trailer_commit(
            "change\n\nCo-authored-by Ferdinand Madeup\nSigned-off-by : Ferdinand Madeup\n"
            "see Co-authored-by: Ferdinand Madeup\nCoauthored-by: Ferdinand Madeup")
        p = self.run_check()
        self.assertEqual(p.returncode, 0)
        self.assertIn("no matches", p.stderr)

    def test_trailer_older_commit(self):
        self.git("update-ref", "refs/remotes/origin/main", self.head())
        sha = self.trailer_commit("old\n\nSigned-off-by: Ferdinand Madeup <pangolin@example.com>")
        self.write("b.txt", "x\n")
        self.commit("newer clean commit")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"commit {sha}: trailer Signed-off-by", p.stdout)

    def test_trailer_already_on_origin_main(self):
        self.trailer_commit("old\n\nSigned-off-by: Ferdinand Madeup <pangolin@example.com>")
        self.git("update-ref", "refs/remotes/origin/main", self.head())
        self.write("b.txt", "x\n")
        self.commit("newer clean commit")
        p = self.run_check()
        self.assertEqual(p.returncode, 0)
        self.assertNotIn("trailer", p.stdout)

    def test_trailer_no_origin_main_reads_all_of_head(self):
        sha = self.trailer_commit("old\n\nSigned-off-by: Ferdinand Madeup <pangolin@example.com>")
        self.write("b.txt", "x\n")
        self.commit("newer clean commit")
        p = self.run_check()
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"commit {sha}: trailer Signed-off-by\n", p.stdout)

    def test_trailer_other_branch_ignored(self):
        self.git("checkout", "-q", "-b", "other")
        self.trailer_commit("x\n\nCo-authored-by: Ferdinand Madeup <pangolin@example.com>")
        self.git("checkout", "-q", "-")
        self.assertEqual(self.run_check().returncode, 0)

    def test_trailer_unset_term_file(self):
        self.trailer_commit("x\n\nCo-authored-by: Ferdinand Madeup <pangolin@example.com>")
        p = self.run_check(terms_path=None)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn("trailer", p.stdout)

    def test_trailer_keys_direct(self):
        sys.path.insert(0, str(SCRIPT.parent))
        self.addCleanup(sys.path.remove, str(SCRIPT.parent))
        from check_forbidden_terms import trailer_keys
        self.assertEqual(trailer_keys(""), [])
        self.assertEqual(trailer_keys("Co-authored-by: A"), ["Co-authored-by"])
        self.assertEqual(trailer_keys("x\r\nSIGNED-OFF-BY: A\r\n"), ["Signed-off-by"])
        self.assertEqual(trailer_keys("x\r\n  signed-off-by: A\r\nCo-Authored-By: B\r\nSigned-off-by: C"),
                         ["Co-authored-by", "Signed-off-by"])
        self.assertEqual(trailer_keys("Co-authored-by A\nSigned-off-by : A\nx Co-authored-by: A"), [])

    def test_setup_not_a_git_repo(self):
        plain = self.out / "plain"
        plain.mkdir()
        p = self.run_check(repo=plain)
        self.assertEqual(p.returncode, 2)


if __name__ == "__main__":
    unittest.main()
