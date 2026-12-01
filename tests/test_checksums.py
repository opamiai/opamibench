"""Check data/ against data/SHA256SUMS. Standard library only.

check_data() is pure: it takes the data directory, so the self-tests run it
on temporary directories with made-up files.
"""
import hashlib
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")
FIX = "If the change to data/ is intended: cd data && shasum -a 256 *.jsonl > SHA256SUMS"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_data(data_dir: Path) -> list[str]:
    """Return sorted problem strings; empty when every file matches SHA256SUMS."""
    data_dir = Path(data_dir)
    sums = data_dir / "SHA256SUMS"
    if not sums.is_file():
        return ["data/SHA256SUMS is missing"]
    problems = []
    listed = {}
    text = sums.read_bytes().decode("utf-8", errors="replace")
    for n, raw in enumerate(text.split("\n"), start=1):
        line = raw.rstrip()
        if not line:
            continue
        m = LINE.match(line)
        if not m:
            problems.append(f"SHA256SUMS line {n}: not '<sha256>  <file name>'")
            continue
        expected, name = m.group(1).lower(), m.group(2)
        if "/" in name or "\\" in name or name in (".", ".."):
            problems.append(f"SHA256SUMS line {n}: '{name}' is not a plain file name")
            continue
        if name in listed:
            problems.append(f"SHA256SUMS line {n}: '{name}' listed twice")
            continue
        listed[name] = expected
    if not listed and not problems:
        return ["data/SHA256SUMS lists no files"]
    for name, expected in listed.items():
        path = data_dir / name
        if not path.is_file():
            problems.append(f"{name}: listed in SHA256SUMS but missing")
            continue
        actual = sha256_of(path)
        if actual != expected:
            problems.append(f"{name}: sha256 {actual} does not match SHA256SUMS {expected}")
    for path in data_dir.glob("*.jsonl"):
        if path.name not in listed:
            problems.append(f"{path.name}: not listed in SHA256SUMS")
    return sorted(problems)


class RealData(unittest.TestCase):
    def test_data_matches_sha256sums(self):
        problems = check_data(ROOT / "data")
        if problems:
            self.fail("\n" + "\n".join(problems + [FIX]))


class SelfTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.files = {"alpha.jsonl": b'{"a": 1}\n', "beta.jsonl": b'{"b": 2}\n'}
        for name, content in self.files.items():
            (self.dir / name).write_bytes(content)
        (self.dir / "README.md").write_text("made-up readme\n")
        self.write_sums(self.good_lines())

    def good_lines(self):
        return [f"{hashlib.sha256(c).hexdigest()}  {n}" for n, c in self.files.items()]

    def write_sums(self, lines):
        (self.dir / "SHA256SUMS").write_text("\n".join(lines) + "\n")

    def assert_problem(self, fragments):
        problems = check_data(self.dir)
        self.assertTrue(
            any(all(f in p for f in fragments) for p in problems),
            f"no problem with {fragments} in {problems}",
        )

    def test_correct_dir(self):
        self.assertEqual(check_data(self.dir), [])

    def test_upper_case_hex(self):
        lines = [l.split("  ")[0].upper() + "  " + l.split("  ")[1] for l in self.good_lines()]
        self.write_sums(lines)
        self.assertEqual(check_data(self.dir), [])

    def test_binary_mode_marker(self):
        self.write_sums([l.replace("  ", " *", 1) for l in self.good_lines()])
        self.assertEqual(check_data(self.dir), [])

    def test_blank_lines_count_for_line_numbers(self):
        self.write_sums(["", ""] + self.good_lines() + ["garbage"])
        self.assert_problem(["line 5", "not '<sha256>"])

    def test_changed_byte(self):
        (self.dir / "alpha.jsonl").write_bytes(b'{"a": 2}\n')
        self.assert_problem(["alpha.jsonl", "does not match"])

    def test_deleted_file(self):
        (self.dir / "beta.jsonl").unlink()
        self.assert_problem(["beta.jsonl", "missing"])

    def test_unlisted_jsonl(self):
        (self.dir / "gamma.jsonl").write_bytes(b"{}\n")
        self.assert_problem(["gamma.jsonl", "not listed"])

    def test_malformed_line(self):
        self.write_sums(self.good_lines() + ["not a checksum line"])
        self.assert_problem(["line 3", "not '<sha256>"])

    def test_name_with_slash(self):
        self.write_sums(self.good_lines() + ["a" * 64 + "  sub/file.jsonl"])
        self.assert_problem(["line 3", "sub/file.jsonl", "not a plain file name"])

    def test_name_dotdot(self):
        self.write_sums(self.good_lines() + ["a" * 64 + "  .."])
        self.assert_problem(["line 3", "'..'", "not a plain file name"])

    def test_duplicate_name(self):
        self.write_sums(self.good_lines() + [self.good_lines()[0]])
        self.assert_problem(["line 3", "alpha.jsonl", "listed twice"])

    def test_sums_absent(self):
        (self.dir / "SHA256SUMS").unlink()
        self.assertEqual(check_data(self.dir), ["data/SHA256SUMS is missing"])

    def test_sums_empty(self):
        (self.dir / "SHA256SUMS").write_text("")
        self.assertEqual(check_data(self.dir), ["data/SHA256SUMS lists no files"])


if __name__ == "__main__":
    unittest.main()
