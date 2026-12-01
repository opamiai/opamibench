"""Every self-hosted CI job must refuse fork pull requests.

Jobs that run on our own runners (labels opami-ci or opami-root, or
self-hosted) must carry the guard below as the job's own `if:` key, so code
from a fork pull request never runs there. The check fails closed:

- A job counts as GitHub-hosted only when it has one `runs-on:` key whose
  value is a single-line literal ubuntu-*, windows-* or macos-* label, or a
  one-line list of them, and no opami-ci, opami-root or self-hosted text in
  its block. Every other job (expressions, mappings, block scalars, no
  runs-on at all) counts as self-hosted and needs the guard.
- Any line the parser cannot place is a violation: a line at the job indent
  that is not a plain `name:` key (for example a flow-style job), a line
  less indented than the jobs, a tab in the indent, a column-0 key that
  looks like jobs but is not a plain `jobs:` key, or more than one of them.
- A workflow with a `jobs:` key but no parsed jobs fails, and so does a
  workflow with no readable column-0 `jobs:` key (GitHub requires jobs in
  every workflow, so such a file is one the check cannot read). A leading
  byte order mark is stripped first.
- The guard counts only when the job has exactly one `if` key (quoted or in
  any case), that key is the exact guard line, no more-indented line follows
  it (YAML would fold that into the value), and every direct key of the job
  is a plain `key:` line (no explicit `?` keys, merge keys, tags or escapes
  that could hide a second `if`).

With no workflow files the repo test passes with nothing to check; the
parser cases below prove the check works anyway.
"""
import re
import unittest
from pathlib import Path

GUARD = ("if: github.event_name != 'pull_request' || "
         "github.event.pull_request.head.repo.full_name == github.repository")
SELF_HOSTED = re.compile(r"opami-ci|opami-root|self-hosted")
JOBS_LIKE = re.compile(r"""^["']?jobs["']?\s*:""")
JOBS_KEY = re.compile(r"jobs:\s*(#.*)?$")
JOB_KEY = re.compile(r"""(["']?)[\w.-]+\1:\s*(#.*)?$""")
RUNS_ON = re.compile(r"""(["']?)runs-on\1\s*:(.*)$""")
IF_KEY = re.compile(r"""(["']?)if\1\s*:""", re.IGNORECASE)
PLAIN_KEY = re.compile(r"""(["']?)[\w.-]+\1\s*:(\s|$)""")
HOSTED_LABEL = re.compile(r"""(["']?)(ubuntu|windows|macos)-[\w.-]+\1""")
ROOT = Path(__file__).resolve().parent.parent


def indent_of(line):
    return len(line) - len(line.lstrip(" "))


def key_indent(block):
    """Indent of the job's direct keys."""
    return min(indent_of(l) for l in block)


def parse(text):
    """Return (problems, jobs). jobs is None when the file has no column-0
    key that looks like jobs, else a list of (name, block lines). A leading
    byte order mark is stripped. Blank and comment lines are ignored; the job
    indent is taken from the first line under `jobs:`."""
    text = text.lstrip("\ufeff")
    lines = [l.rstrip() for l in text.splitlines()
             if l.strip() and not l.lstrip().startswith("#")]
    problems = [f"tab in indent: {l.strip()}"
                for l in lines if re.match(r" *\t", l)]
    tops = [i for i, l in enumerate(lines) if JOBS_LIKE.match(l)]
    if not tops:
        return problems, None
    if len(tops) > 1:
        return problems + ["more than one jobs key"], []
    if not JOBS_KEY.match(lines[tops[0]]):
        return problems + [f"jobs key the check cannot read: {lines[tops[0]]}"], []
    result, job_indent = [], None
    name, block = None, []

    def flush():
        if name is not None:
            result.append((name, block))

    for line in lines[tops[0] + 1:]:
        ind = indent_of(line)
        if ind == 0:
            break
        if job_indent is None:
            job_indent = ind
        if ind < job_indent:
            problems.append(f"line less indented than the jobs: {line.strip()}")
        elif ind == job_indent:
            flush()
            if JOB_KEY.match(line.strip()):
                name, block = line.strip().split(":")[0].strip("'\""), []
            else:
                problems.append(f"line at job indent is not a plain job key: "
                                f"{line.strip()}")
                name, block = None, []
        elif name is not None:
            block.append(line)
    flush()
    return problems, result


def hosted_value(value):
    """True if a runs-on value is a literal GitHub-hosted label or a
    one-line list of them."""
    value = re.sub(r"\s+#.*$", "", value).strip()
    if value.startswith("[") and value.endswith("]"):
        items = value[1:-1].split(",")
    else:
        items = [value]
    return all(HOSTED_LABEL.fullmatch(i.strip()) for i in items)


def is_self_hosted(block):
    if not block or SELF_HOSTED.search("\n".join(block)):
        return True
    ki = key_indent(block)
    runs_on = [i for i, l in enumerate(block)
               if indent_of(l) == ki and RUNS_ON.match(l.strip())]
    if len(runs_on) != 1:
        return True
    i = runs_on[0]
    if i + 1 < len(block) and indent_of(block[i + 1]) > ki:
        return True
    return not hosted_value(RUNS_ON.match(block[i].strip()).group(2))


def has_guard(block):
    """The guard must be the job's one and only `if` key, at the indent of
    the job's direct keys, with no continuation lines after it."""
    if not block:
        return False
    ki = key_indent(block)
    keys = [i for i, l in enumerate(block) if indent_of(l) == ki]
    if not all(PLAIN_KEY.match(block[i].strip()) for i in keys):
        return False
    ifs = [i for i in keys if IF_KEY.match(block[i].strip())]
    if len(ifs) != 1 or block[ifs[0]].strip() != GUARD:
        return False
    nxt = ifs[0] + 1
    return nxt >= len(block) or indent_of(block[nxt]) <= ki


def violations(text, label="workflow"):
    problems, parsed = parse(text)
    out = [f"{label}: {p}" for p in problems]
    if parsed is None:
        return out + [f"{label}: no column-0 jobs: key the check can read"]
    if not parsed and not problems:
        out.append(f"{label}: has a jobs: key but no jobs were parsed")
    return out + [f"{label}: job '{name}' runs self-hosted without the fork guard"
                  for name, block in parsed
                  if is_self_hosted(block) and not has_guard(block)]


class CiGuard(unittest.TestCase):
    def test_self_hosted_jobs_have_fork_guard(self):
        files = sorted((ROOT / ".github" / "workflows").glob("*.y*ml"))
        problems = []
        for f in files:
            problems += violations(f.read_text(encoding="utf-8"), f.name)
        self.assertEqual(problems, [])


class ParserCases(unittest.TestCase):
    def test_guarded_passes(self):
        wf = f"jobs:\n  a:\n    runs-on: opami-ci\n    {GUARD}\n    steps:\n      - run: x\n"
        self.assertEqual(violations(wf), [])

    def test_unguarded_fails(self):
        wf = "jobs:\n  a:\n    runs-on: [self-hosted, opami-root]\n    steps:\n      - run: x\n"
        self.assertEqual(len(violations(wf)), 1)

    def test_github_hosted_needs_no_guard(self):
        wf = "jobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: x\n"
        self.assertEqual(violations(wf), [])

    def test_github_hosted_list_and_quotes_need_no_guard(self):
        for value in ("[ubuntu-latest, macos-14]", "'windows-2022'",
                      '"ubuntu-24.04"  # comment'):
            wf = f"jobs:\n  a:\n    runs-on: {value}\n    steps:\n      - run: x\n"
            self.assertEqual(violations(wf), [], value)

    def test_hosted_prefix_with_expression_fails(self):
        wf = "jobs:\n  a:\n    runs-on: ubuntu-${{ inputs.v }}\n    steps:\n      - run: x\n"
        self.assertEqual(len(violations(wf)), 1)

    def test_step_level_guard_fails(self):
        wf = (f"jobs:\n  a:\n    runs-on: opami-ci\n    steps:\n"
              f"      - run: x\n        {GUARD}\n")
        self.assertEqual(len(violations(wf)), 1)

    def test_mapping_labels(self):
        wf = ("jobs:\n  a:\n    runs-on:\n      group: ours\n"
              "      labels: opami-root\n    steps:\n      - run: x\n")
        self.assertEqual(len(violations(wf)), 1)

    def test_mapping_labels_expression(self):
        wf = ("jobs:\n  a:\n    runs-on:\n      labels: ${{ inputs.r }}\n"
              "    steps:\n      - run: x\n")
        self.assertEqual(len(violations(wf)), 1)

    def test_block_scalar_runs_on(self):
        wf = ("jobs:\n  a:\n    runs-on: >-\n      ${{ inputs.r }}\n"
              "    steps:\n      - run: x\n")
        self.assertEqual(len(violations(wf)), 1)

    def test_no_runs_on_fails(self):
        wf = "jobs:\n  a:\n    uses: ./.github/workflows/other.yml\n"
        self.assertEqual(len(violations(wf)), 1)

    def test_matrix_runs_on(self):
        wf = ("jobs:\n  a:\n    strategy:\n      matrix:\n        runner: [opami-ci]\n"
              "    runs-on: ${{ matrix.runner }}\n    steps:\n      - run: x\n")
        self.assertEqual(len(violations(wf)), 1)

    def test_expression_runs_on(self):
        wf = "jobs:\n  a:\n    runs-on: ${{ inputs.runner }}\n    steps:\n      - run: x\n"
        self.assertEqual(len(violations(wf)), 1)

    def test_four_space_indent(self):
        bad = "jobs:\n    a:\n        runs-on: opami-ci\n        steps:\n          - run: x\n"
        good = bad.replace("        steps:", f"        {GUARD}\n        steps:")
        self.assertEqual(len(violations(bad)), 1)
        self.assertEqual(violations(good), [])

    def test_column_zero_comment_and_trailing_comment(self):
        wf = ("jobs: # all jobs\n  a:\n    runs-on: ubuntu-latest\n"
              "# comment at column 0\n\n  b:\n    runs-on: opami-ci\n"
              "    steps:\n      - run: x\n")
        self.assertEqual(len(violations(wf)), 1)
        self.assertIn("'b'", violations(wf)[0])

    def test_flow_style_job_after_guarded_job_fails(self):
        wf = (f"jobs:\n  a:\n    runs-on: opami-ci\n    {GUARD}\n"
              "  b: {runs-on: opami-ci, steps: [{run: x}]}\n")
        found = violations(wf)
        self.assertEqual(len(found), 1)
        self.assertIn("b: {runs-on", found[0])

    def test_line_less_indented_than_jobs_fails(self):
        wf = (f"jobs:\n    a:\n        runs-on: ubuntu-latest\n"
              "  b:\n    runs-on: opami-ci\n")
        self.assertGreaterEqual(len(violations(wf)), 1)

    def test_unreadable_jobs_key_fails(self):
        for wf in ('"jobs":\n  a:\n    runs-on: opami-ci\n',
                   "jobs: {a: {runs-on: opami-ci}}\n",
                   "'jobs' :\n  a:\n    runs-on: opami-ci\n"):
            self.assertEqual(len(violations(wf)), 1, wf)

    def test_two_jobs_keys_fail(self):
        wf = (f"jobs:\n  a:\n    runs-on: opami-ci\n    {GUARD}\n"
              "jobs:\n  b:\n    runs-on: opami-ci\n")
        self.assertEqual(len(violations(wf)), 1)

    def test_tab_indent_fails(self):
        wf = "jobs:\n  a:\n\truns-on: opami-ci\n"
        self.assertGreaterEqual(len(violations(wf)), 1)

    def test_jobs_key_without_jobs_fails(self):
        self.assertEqual(len(violations("jobs:\n")), 1)

    def test_no_jobs_key_fails(self):
        self.assertEqual(len(violations("name: x\n")), 1)

    def test_flow_mapping_workflow_fails(self):
        wf = "{on: push, jobs: {a: {runs-on: opami-ci, steps: [{run: x}]}}}\n"
        self.assertEqual(len(violations(wf)), 1)

    def test_bom_is_stripped(self):
        bad = "\ufeffjobs:\n  a:\n    runs-on: opami-ci\n    steps:\n      - run: x\n"
        good = bad.replace("    steps:", f"    {GUARD}\n    steps:")
        found = violations(bad)
        self.assertEqual(len(found), 1)
        self.assertIn("'a'", found[0])
        self.assertEqual(violations(good), [])

    def test_guard_with_continuation_line_fails(self):
        for cont in ("      || true", "     || true", "        && false"):
            wf = (f"jobs:\n  a:\n    runs-on: opami-ci\n    {GUARD}\n"
                  f"{cont}\n    steps:\n      - run: x\n")
            self.assertEqual(len(violations(wf)), 1, cont)

    def test_guard_followed_by_comment_passes(self):
        wf = (f"jobs:\n  a:\n    runs-on: opami-ci\n    {GUARD}\n"
              "    # fork guard\n    steps:\n      - run: x\n")
        self.assertEqual(violations(wf), [])

    def test_second_if_key_fails(self):
        for extra in ("if: always()", "'if': always()", '"if": always()',
                      "IF: always()", "if : always()"):
            for order in ((GUARD, extra), (extra, GUARD)):
                wf = (f"jobs:\n  a:\n    runs-on: opami-ci\n    {order[0]}\n"
                      f"    {order[1]}\n    steps:\n      - run: x\n")
                self.assertEqual(len(violations(wf)), 1, order)

    def test_quoted_if_key_must_be_exact_guard(self):
        quoted = GUARD.replace("if:", "'if':", 1)
        wf = (f"jobs:\n  a:\n    runs-on: opami-ci\n    {quoted}\n"
              "    steps:\n      - run: x\n")
        self.assertEqual(len(violations(wf)), 1)

    def test_hidden_key_forms_next_to_guard_fail(self):
        for extra in ("? if\n    : always()", "<<: *defaults",
                      '"i\\x66": always()', "!!str if: always()"):
            wf = (f"jobs:\n  a:\n    runs-on: opami-ci\n    {GUARD}\n"
                  f"    {extra}\n    steps:\n      - run: x\n")
            self.assertEqual(len(violations(wf)), 1, extra)


if __name__ == "__main__":
    unittest.main()
