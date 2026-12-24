#!/usr/bin/env python3
"""Would today's tests catch this bug if it came back?

For each fix commit: make a temporary worktree of the current HEAD, undo only the
production part of that old fix, run today's tests, and report one verdict:

  caught           a test failed
  missed           every test still passed
  could_not_apply  the fix cannot be undone on today's code
  could_not_check  the tests ran, or tried to, but gave no verdict

Usage:
  would_catch.py --project DIR --test-command "pytest -q" --fix SHA [--fix SHA ...]
                 [--timeout 1200] [--exclude GLOB ...] [--json OUT] [--exit-code-only]

The project is not edited. Uncommitted changes are not included: HEAD is tested.
If your package is installed in editable mode, the tests may import your real
checkout and every fix will read as missed. Point the command at the worktree,
for example "PYTHONPATH=src:. pytest -q".

Exit 0 at least one fix was caught or missed. Exit 2 no verdict: see the message.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import os
import re
import signal
import subprocess
import sys
import tempfile

TEST_DIRS = {"tests", "test", "__tests__", "spec", "specs", "testdata", "fixtures", "e2e"}
TEST_NAMES = ("test_*.py", "*_test.py", "conftest.py", "*_test.go", "*.test.*", "*.spec.*",
              "*Test.java", "*Tests.cs", "*_spec.rb", "*_test.rb")
NOT_PRODUCT = ("*.md", "*.rst", "LICENSE*", "CHANGELOG*", "VERSION", ".github/*", "docs/*")
CODE = (".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".rb", ".java", ".sh")
VERSION_LINE = re.compile(r"""^\s*["']?_*version_*["']?\s*[:=]\s*["']?v?\d+\.\d+""", re.I)
CANNOT_LOAD = (
    "errors during collection", "error during collection", "ERROR collecting",
    "ImportError while importing test module", "ImportError while loading conftest",
    "Failed to import test module", "ERR_MODULE_NOT_FOUND", "Cannot find module",
    "does not provide an export named", "[build failed]", "[setup failed]", "could not compile",
)
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
CLEAN_ENV["PYTHONDONTWRITEBYTECODE"] = "1"


class Refused(Exception):
    """There is no verdict to give. Printed, then exit 2."""


def git(cwd, *args, check=True, data=None):
    r = subprocess.run(["git", *args], cwd=cwd, env=CLEAN_ENV, input=data, capture_output=True)
    if check and r.returncode != 0:
        raise Refused(f"git {args[0]} failed: {r.stderr.decode(errors='replace').strip()}")
    return r


def read_output(text):
    """(tests run, tests failed) from a runner's summary, or (None, None) if unknown."""
    ran = failed = 0
    seen = False

    def count(line, word):
        return sum(int(n) for n in re.findall(rf"(\d+) {word}\b", line))

    # pytest
    for line in re.findall(r"^.*(?:\bin [\d.]+s\b).*$", text, re.M):
        if re.search(r"\d+ (passed|failed|errors?|skipped|deselected|xfailed|xpassed)\b|no tests ran", line):
            bad = count(line, "failed") + count(line, "errors?")
            ran += bad + count(line, "passed") + count(line, "xpassed")
            failed += bad
            seen = True
    # unittest
    for m in re.finditer(r"^Ran (\d+) tests? in .*$", text, re.M):
        tail = text[m.end():m.end() + 300]
        status = re.search(r"^(?:OK|FAILED|NO TESTS RAN)\b.*$", tail, re.M)
        parts = dict(re.findall(r"(\w+)=(\d+)", status.group(0))) if status else {}
        ran += int(m.group(1)) - int(parts.get("skipped", 0))
        failed += int(parts.get("failures", 0)) + int(parts.get("errors", 0))
        seen = True
    # node --test
    totals = re.findall(r"^(?:ℹ|#) tests (\d+)$", text, re.M)
    if totals:
        skipped = re.findall(r"^(?:ℹ|#) (?:skipped|todo) (\d+)$", text, re.M)
        ran += sum(map(int, totals)) - sum(map(int, skipped))
        failed += sum(map(int, re.findall(r"^(?:ℹ|#) fail (\d+)$", text, re.M)))
        seen = True
    # jest and vitest
    for line in re.findall(r"^\s*Tests:?\s+\d.*(?:\d+ total|\(\d+\))\s*$", text, re.M):
        ran += count(line, "passed") + count(line, "failed")
        failed += count(line, "failed")
        seen = True
    # cargo
    for passed, bad in re.findall(r"^test result: \w+\. (\d+) passed; (\d+) failed", text, re.M):
        ran += int(passed) + int(bad)
        failed += int(bad)
        seen = True
    # go: one line per package
    packages = re.findall(r"^(ok|FAIL)[ \t]+\S+[ \t]+(?:[\d.]+s|\(cached\))", text, re.M)
    if packages:
        ran += len(packages)
        failed += packages.count("FAIL")
        seen = True
    return (ran, failed) if seen else (None, None)


def run_tests(command, cwd, timeout):
    """(exit code, output). Exit code None means it timed out."""
    p = subprocess.Popen(["bash", "-c", command], cwd=cwd, env=CLEAN_ENV, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return None, ""
    finally:
        # The whole group, even when the shell itself has ended: a server or watcher the
        # tests started would otherwise keep running in a worktree that is about to go.
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        p.communicate()


class Worktree:
    def __init__(self, project):
        self.project = project

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="would-catch-")
        self.path = os.path.join(self.tmp.name, "tree")
        git(self.project, "worktree", "add", "-q", "--detach", self.path, "HEAD")
        return self.path

    def __exit__(self, *exc):
        git(self.project, "worktree", "remove", "--force", self.path, check=False)
        self.tmp.cleanup()


def is_test(path):
    parts = path.split("/")
    return bool(TEST_DIRS.intersection(parts[:-1])) or any(
        fnmatch.fnmatch(parts[-1], pattern) for pattern in TEST_NAMES)


def only_version_lines(project, fix, path):
    diff = git(project, "diff", "--no-renames", "-U0", f"{fix}^", fix, "--", path).stdout
    lines = [ln[1:] for ln in diff.decode(errors="replace").splitlines()
             if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    return bool(lines) and all(VERSION_LINE.match(ln) for ln in lines)


def split_fix(project, fix, excludes):
    """(production files to undo, files left as they are)"""
    names = git(project, "diff", "--no-renames", "--name-only", "-z", f"{fix}^", fix).stdout
    undo, leave = [], []
    for path in filter(None, names.decode().split("\0")):
        skip = (is_test(path)
                or any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(os.path.basename(path), p)
                       for p in (*NOT_PRODUCT, *excludes))
                or only_version_lines(project, fix, path))
        (leave if skip else undo).append(path)
    return undo, leave


def python_shape(source, docstrings):
    """The code of a Python file without comments or layout, and without docstrings if asked."""
    tree = ast.parse(source)
    if not docstrings:
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                    and body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)):
                node.body = body[1:]
    return ast.dump(tree)


def only_words_differ(project, tree):
    """'comments' or 'docstrings' if the undo changed nothing else in any file, otherwise ''."""
    paths = git(tree, "diff", "--no-renames", "--name-only", "-z", "HEAD").stdout.decode().split("\0")
    kind = "comments"
    for path in filter(None, paths):
        full = os.path.join(tree, path)
        before = git(tree, "show", f"HEAD:{path}", check=False)
        if not path.endswith(".py") or before.returncode != 0 or not os.path.isfile(full):
            return ""
        with open(full, "rb") as fh:
            after = fh.read()
        try:
            if python_shape(before.stdout, True) == python_shape(after, True):
                continue
            if python_shape(before.stdout, False) != python_shape(after, False):
                return ""
        except (SyntaxError, ValueError):  # not Python this interpreter can read
            return ""
        kind = "docstrings"
    return kind


def failing_names(text):
    found = re.findall(r"^(?:FAILED|FAIL:|ERROR:|✖) +(.+?)(?: \([\d.]+ms\))?$", text, re.M)
    return sorted({n.strip() for n in found
                   if n.strip() != "failing tests:" and not n.startswith("(")})[:20]


def check_fix(args, project, fix, base_ran, base_output):
    row = {"fix": fix, "subject": git(project, "log", "-1", "--format=%s", fix).stdout.decode().strip(),
           "verdict": "", "note": "", "undone": [], "left_alone": [], "failing": []}

    def verdict(name, note=""):
        row["verdict"], row["note"] = name, note
        return row

    if git(project, "rev-parse", "--verify", "-q", f"{fix}^", check=False).returncode != 0:
        return verdict("could_not_apply", "it has no parent commit")
    undo, row["left_alone"] = split_fix(project, fix, args.exclude)
    if not undo:
        return verdict("could_not_apply", "the fix changed only tests, Markdown, CI or version numbers")
    row["undone"] = undo
    patch = git(project, "diff", "--binary", "--full-index", "--no-renames",
                f"{fix}^", fix, "--", *undo).stdout
    with Worktree(project) as tree:
        applied = git(tree, "apply", "-R", "--3way", "--whitespace=nowarn", check=False, data=patch)
        if applied.returncode != 0:
            return verdict("could_not_apply", "those lines, or lines next to them, have changed since")
        if git(tree, "diff", "--quiet", "HEAD", check=False).returncode == 0:
            return verdict("could_not_apply", "undoing it changes nothing on today's code")
        words = only_words_differ(project, tree)
        if words == "comments":
            return verdict("could_not_apply", "undoing it changes only comments or layout")
        code, out = run_tests(args.test_command, tree, args.timeout)
        if code is None:
            return verdict("could_not_check", "the tests timed out")
        if code != 0 and any(m in out and m not in base_output for m in CANNOT_LOAD):
            return verdict("could_not_check", "some tests could not load; run it by hand and read why")
        ran, failed = read_output(out)
        if not args.exit_code_only:
            if ran is None:
                return verdict("could_not_check", "cannot tell how many tests ran")
            if ran == 0:
                return verdict("could_not_check", "no tests ran")
        if code != 0:
            if args.exit_code_only or failed:
                row["failing"] = failing_names(out)
                return verdict("caught")
            return verdict("could_not_check", "the command failed but no test did")
        if not args.exit_code_only and ran < base_ran:
            return verdict("could_not_check", f"only {ran} tests ran, {base_ran} before")

        if words == "docstrings":
            return verdict("could_not_check", "the tests pass, but only docstrings differ: that is a "
                                              "bug only if users see the text")

        # Passed. Break the same files on purpose: if that passes too, nothing loads them.
        broken = [p for p in undo if p.endswith(CODE) and os.path.isfile(os.path.join(tree, p))]
        for path in broken:
            with open(os.path.join(tree, path), "a") as fh:
                fh.write("\n}{ deliberately broken\n")
        if broken and run_tests(args.test_command, tree, args.timeout)[0] == 0:
            return verdict("missed", "the tests never loaded the changed files: they are untested, "
                                     "or the tests import another copy")
        return verdict("missed")


def audit(args):
    project = os.path.abspath(args.project)
    if not os.path.isdir(project):
        raise Refused(f"no such folder: {project}")
    git(project, "rev-parse", "--show-toplevel")
    fixes = []
    for given in args.fix:
        r = git(project, "rev-parse", "--verify", "-q", f"{given}^{{commit}}", check=False)
        if r.returncode != 0:
            raise Refused(f"not a commit in this project: {given}")
        fixes.append(r.stdout.decode().strip())

    with Worktree(project) as tree:
        code, out = run_tests(args.test_command, tree, args.timeout)
    tail = "\n".join(out.splitlines()[-15:])
    if code is None:
        raise Refused("the test command timed out on unchanged code")
    ran, _ = read_output(out)
    if code != 0:
        why = ("no tests ran on unchanged code" if ran == 0 else
               "the suite fails before anything is undone")
        raise Refused(f"{why} (exit {code}):\n{tail}")
    if not args.exit_code_only:
        if ran is None:
            raise Refused("cannot tell how many tests ran from this output. If your runner is not "
                          "pytest, unittest, node --test, jest, vitest, cargo or go, and you have "
                          "checked that the command runs tests, add --exit-code-only:\n" + tail)
        if ran == 0:
            raise Refused("no tests ran on unchanged code")
    return {"head": git(project, "rev-parse", "HEAD").stdout.decode().strip(),
            "test_command": args.test_command, "tests_on_head": ran,
            "fixes": [check_fix(args, project, fix, ran, out) for fix in fixes]}


def render(report):
    rows = report["fixes"]
    totals = {v: sum(r["verdict"] == v for r in rows)
              for v in ("caught", "missed", "could_not_apply", "could_not_check")}
    lines = [f"Tested at {report['head'][:9]} with `{report['test_command']}`"
             + (f" ({report['tests_on_head']} tests)." if report["tests_on_head"] else "."), "",
             "| fix | subject | verdict | note |", "|---|---|---|---|"]
    for r in rows:
        subject = r["subject"].replace("|", "/")[:70]
        lines.append(f"| {r['fix'][:9]} | {subject} | {r['verdict'].replace('_', ' ')} | {r['note']} |")
    judged = totals["caught"] + totals["missed"]
    lines += ["", f"Caught {totals['caught']}, missed {totals['missed']}, "
                  f"could not apply {totals['could_not_apply']}, "
                  f"could not check {totals['could_not_check']}."]
    lines.append(f"Of the {judged} bugs that could be put back, the tests caught {totals['caught']}."
                 if judged else "No bug could be put back and judged, so there is no result.")
    return "\n".join(lines), judged


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    ap.add_argument("--test-command", required=True)
    ap.add_argument("--fix", action="append", required=True, help="a fix commit; repeat for more")
    ap.add_argument("--timeout", type=float, default=1200, help="seconds per test run")
    ap.add_argument("--exclude", action="append", default=[], help="extra files not to undo")
    ap.add_argument("--json", help="also write the full report here")
    ap.add_argument("--exit-code-only", action="store_true",
                    help="trust the exit code; do not count tests")
    args = ap.parse_args(argv)
    try:
        report = audit(args)
    except Refused as why:
        print(f"could not check: {why}", file=sys.stderr)
        return 2
    text, judged = render(report)
    print(text)
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(report, fh, indent=2)
    return 0 if judged else 2


if __name__ == "__main__":
    sys.exit(main())
