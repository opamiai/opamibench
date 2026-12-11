"""Fail when a forbidden term appears in tracked files, file names or commits on HEAD.

Usage:
    OPAMIBENCH_FORBIDDEN_TERMS=~/somewhere/terms.txt \
        python tests/check_forbidden_terms.py [--repo PATH]

The term file is plain UTF-8, one term per line. Blank lines and lines starting
with # are ignored. Matching is case-insensitive. The file must live outside
the repo. The matched term and the matching text are never printed, only
locations: `<path>:<line>`, `file #<n>: name matches`, `file #<n>:<line>`
and `commit <hash>: message|author|committer`.

A second commit-message rule reports any commit in origin/main..HEAD (commits not
yet on the public main; all of HEAD when origin/main is missing or the range cannot
be read) whose message has a line starting (case-insensitive, leading spaces allowed) with `Co-authored-by:` or
`Signed-off-by:`. Commits already on origin/main are not reported. It prints `commit <hash>: trailer <Key>` with the key in its
canonical spelling, never the value, and counts as a match (exit 1).

Exit codes: 0 no match, 1 at least one match, 2 setup error.
The file is not named test_*, so `python -m unittest discover tests` skips it.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ENV_VAR = "OPAMIBENCH_FORBIDDEN_TERMS"
TRAILER_KEYS = ("Co-authored-by", "Signed-off-by")


class SetupError(Exception):
    pass


def load_terms(repo):
    value = os.environ.get(ENV_VAR, "")
    if not value.strip():
        raise SetupError(f"{ENV_VAR} is not set or is empty")
    term_path = Path(os.path.expanduser(value)).resolve()
    repo = repo.resolve()
    if repo == term_path or repo in term_path.parents:
        raise SetupError(f"the file named by {ENV_VAR} is inside the repo folder; keep it outside")
    try:
        text = term_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise SetupError(f"the file named by {ENV_VAR} is missing or cannot be read as UTF-8")
    terms = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            terms.append(line.casefold())
    if not terms:
        raise SetupError(f"the file named by {ENV_VAR} holds no terms")
    return terms


def git(repo, *args):
    try:
        done = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        raise SetupError(f"git step failed: {args[0] if args[0] != '-c' else 'log'}")
    return done.stdout


def hit(text, terms):
    folded = text.casefold()
    return any(t in folded for t in terms)


def trailer_keys(message):
    """Return the TRAILER_KEYS that start a line of the message, each once, in key order."""
    lines = [line.lstrip().casefold() for line in message.splitlines()]
    return [key for key in TRAILER_KEYS
            if any(line.startswith(key.casefold() + ":") for line in lines)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    args = parser.parse_args(argv)
    repo = Path(args.repo)
    try:
        terms = load_terms(repo)
        listing = git(repo, "ls-files", "-z")
        log = git(repo, "-c", "log.showSignature=false", "log", "--no-show-signature", "HEAD",
                  "--format=%H%x00%an <%ae>%x00%cn <%ce>%x00%B%x1e")
    except SetupError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    try:
        unpublished = set(git(repo, "rev-list", "origin/main..HEAD").decode().split())
    except SetupError:
        unpublished = None  # no origin/main: every commit on HEAD counts

    matches = 0
    files_hit = 0
    commits_hit = 0
    skipped = 0
    names = [n.decode("utf-8", "surrogateescape") for n in listing.split(b"\0") if n]
    for number, name in enumerate(names, 1):
        name_match = hit(name, terms)
        lines_hit = []
        try:
            text = (repo / name).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            skipped += 1
            text = None
        if text is not None:
            for lineno, line in enumerate(text.split("\n"), 1):
                if hit(line, terms):
                    lines_hit.append(lineno)
        label = f"file #{number}" if name_match else name
        if name_match:
            print(f"file #{number}: name matches")
            matches += 1
        for lineno in lines_hit:
            print(f"{label}:{lineno}")
            matches += 1
        if name_match or lines_hit:
            files_hit += 1

    commits = log.decode("utf-8", "replace").split("\x1e")
    scanned_commits = 0
    for record in commits:
        record = record.lstrip("\n")
        if not record:
            continue
        parts = record.split("\x00", 3)
        if len(parts) != 4:
            print("error: could not parse git log", file=sys.stderr)
            return 2
        scanned_commits += 1
        sha, author, committer, message = parts
        found = [(w, v) for w, v in (("message", message), ("author", author),
                                     ("committer", committer)) if hit(v, terms)]
        for what, _ in found:
            print(f"commit {sha}: {what}")
            matches += 1
        keys = trailer_keys(message) if unpublished is None or sha in unpublished else []
        for key in keys:
            print(f"commit {sha}: trailer {key}")
            matches += 1
        if found or keys:
            commits_hit += 1

    if matches:
        print(f"{matches} matches in {files_hit} files and {commits_hit} commits", file=sys.stderr)
        return 1
    print(f"no matches: {len(names)} files, {scanned_commits} commits scanned, "
          f"{skipped} skipped (not UTF-8 or missing)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
