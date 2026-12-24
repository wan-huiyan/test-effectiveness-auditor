"""would_catch.py on a small fixture repo with one fix for each possible verdict."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "test-effectiveness-auditor", "scripts")
SCRIPT = os.path.join(SCRIPTS, "would_catch.py")
TESTS = f"{sys.executable} -B -m unittest discover -s tests -t ."
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(repo, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo, env=CLEAN_ENV, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, message, files):
    for path, text in files.items():
        full = os.path.join(repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)
    git(repo, "add", "--", *files)
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD")


CLAMP = "def clamp(x, lo, hi):\n    return max(lo, min(x, hi))\n"
SHOUT = "def shout(s):\n    return s.upper()\n"
BASE_TEST = ("import unittest\nfrom calc import clamp\n\n\nclass T(unittest.TestCase):\n"
             "    def test_inside(self):\n        self.assertEqual(clamp(5, 0, 9), 5)\n")


def build(repo):
    git(repo, "init", "-q")
    fixes = {}
    commit(repo, "start", {
        "calc.py": "def clamp(x, lo, hi):\n    return min(x, hi)\n",
        "text.py": "def shout(s):\n    return s\n",
        "pad.py": "def pad(s):\n    return s\n",
        "unused.py": "FLAG = 0\n",
        "note.py": "# the frist one\nONE = 1\n",
        "doc.py": 'def two():\n    """Retruns two."""\n    return 2\n',
        "usage.py": 'def run():\n    """Runs teh job."""\n',
        "tests/__init__.py": "",
        "tests/test_calc.py": BASE_TEST,
        "tests/test_text.py": "import unittest\nimport text\nimport pad\n\n\nclass T(unittest.TestCase):\n"
                              "    def test_type(self):\n        self.assertIsInstance(text.shout('a'), str)\n",
    })
    # Fixed, and the fix brought a test: today's tests catch it coming back.
    fixes["caught"] = commit(repo, "fix: clamp ignores the low bound", {
        "calc.py": CLAMP,
        "tests/test_low.py": "import unittest\nfrom calc import clamp\n\n\nclass T(unittest.TestCase):\n"
                             "    def test_low(self):\n        self.assertEqual(clamp(-1, 0, 9), 0)\n",
    })
    # Fixed with no test.
    fixes["missed"] = commit(repo, "fix: shout did not shout", {"text.py": SHOUT})
    # Fixed, then the same line was rewritten later.
    fixes["rewritten"] = commit(repo, "fix: pad", {"pad.py": "def pad(s):\n    return s + ' '\n"})
    commit(repo, "pad both sides", {"pad.py": "def pad(s):\n    return ' ' + s + ' '\n"})
    # Only a test changed.
    fixes["test_only"] = commit(repo, "fix: flaky assertion", {
        "tests/test_calc.py": BASE_TEST + "        self.assertEqual(clamp(9, 0, 9), 9)\n"})
    # Undoing it removes a module the tests import.
    fixes["unloadable"] = commit(repo, "fix: add the missing helper", {
        "double.py": "def double(x):\n    return 2 * x\n",
        "tests/test_double.py": "import unittest\nfrom double import double\n\n\nclass T(unittest.TestCase):\n"
                                "    def test_double(self):\n        self.assertEqual(double(2), 4)\n",
    })
    # A file no test ever imports.
    fixes["never_loaded"] = commit(repo, "fix: flag", {"unused.py": "FLAG = 1\n"})
    # Only a comment changed: there is no bug to put back.
    fixes["comment_only"] = commit(repo, "fix: comment typo", {"note.py": "# the first one\nONE = 1\n"})
    # Only a docstring changed, and no test reads it.
    fixes["docstring_only"] = commit(repo, "fix: docstring typo", {
        "doc.py": 'def two():\n    """Returns two."""\n    return 2\n'})
    # Only a docstring changed, but it is the help text and a test reads it.
    fixes["help_text"] = commit(repo, "fix: help text", {
        "usage.py": 'def run():\n    """Runs the job."""\n',
        "tests/test_usage.py": "import unittest\nimport usage\n\n\nclass T(unittest.TestCase):\n"
                               "    def test_help(self):\n        self.assertEqual(usage.run.__doc__, 'Runs the job.')\n",
    })
    return fixes


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = os.path.join(cls.tmp.name, "repo")
        os.makedirs(cls.repo)
        cls.fixes = build(cls.repo)
        out = os.path.join(cls.tmp.name, "out.json")
        args = [a for sha in cls.fixes.values() for a in ("--fix", sha)]
        cls.run_ = subprocess.run(
            [sys.executable, SCRIPT, "--project", cls.repo, "--test-command", TESTS,
             "--json", out, *args], env=CLEAN_ENV, capture_output=True, text=True)
        with open(out) as f:
            report = json.load(f)
        cls.by = {name: next(r for r in report["fixes"] if r["fix"] == sha)
                  for name, sha in cls.fixes.items()}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def verdict(self, name):
        return self.by[name]["verdict"]

    def test_exit_zero_when_it_reached_verdicts(self):
        self.assertEqual(self.run_.returncode, 0, self.run_.stdout + self.run_.stderr)

    def test_fix_with_a_test_is_caught(self):
        self.assertEqual(self.verdict("caught"), "caught", self.by["caught"])
        names = self.by["caught"]["failing"]
        self.assertEqual(len(names), 1, names)
        self.assertIn("test_low", names[0])

    def test_fix_without_a_test_is_missed(self):
        self.assertEqual(self.verdict("missed"), "missed", self.by["missed"])
        self.assertNotIn("never loaded", self.by["missed"]["note"])

    def test_rewritten_lines_cannot_be_applied(self):
        self.assertEqual(self.verdict("rewritten"), "could_not_apply", self.by["rewritten"])

    def test_test_only_fix_cannot_be_applied(self):
        self.assertEqual(self.verdict("test_only"), "could_not_apply", self.by["test_only"])

    def test_tests_that_cannot_load_are_not_a_catch(self):
        self.assertEqual(self.verdict("unloadable"), "could_not_check", self.by["unloadable"])

    def test_a_file_no_test_loads_is_said_so(self):
        self.assertEqual(self.verdict("never_loaded"), "missed")
        self.assertIn("never loaded", self.by["never_loaded"]["note"])

    def test_a_comment_only_change_is_not_a_missed_bug(self):
        self.assertEqual(self.verdict("comment_only"), "could_not_apply", self.by["comment_only"])
        self.assertIn("only comments", self.by["comment_only"]["note"])

    def test_a_docstring_only_change_that_passes_is_not_called_missed(self):
        self.assertEqual(self.verdict("docstring_only"), "could_not_check", self.by["docstring_only"])
        self.assertIn("docstrings", self.by["docstring_only"]["note"])

    def test_a_docstring_a_test_reads_is_still_caught(self):
        self.assertEqual(self.verdict("help_text"), "caught", self.by["help_text"])

    def test_the_project_is_left_as_it_was(self):
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)


class CouldNotCheck(unittest.TestCase):
    """Nothing here may read as a result. Exit 2 means no verdict."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        self.fix = build(self.repo)["caught"]

    def tearDown(self):
        self.tmp.cleanup()

    def run_with(self, command, *extra, env=None, fix=None):
        return subprocess.run(
            [sys.executable, SCRIPT, "--project", self.repo, "--test-command", command,
             "--fix", fix or self.fix, *extra],
            env=env or CLEAN_ENV, capture_output=True, text=True)

    def assert_refused(self, result, phrase):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(phrase, result.stdout + result.stderr)

    def test_suite_already_failing(self):
        self.assert_refused(self.run_with(f"{TESTS} && false"), "fails before anything is undone")

    def test_no_tests_ran(self):
        self.assert_refused(
            self.run_with(f"{sys.executable} -m unittest discover -s tests -t . -p 'none*.py'"),
            "no tests ran")

    def test_output_it_cannot_read(self):
        self.assert_refused(self.run_with("true"), "cannot tell how many tests ran")

    def test_timeout(self):
        self.assert_refused(self.run_with("sleep 5", "--timeout", "1"), "timed out")

    def test_a_process_the_tests_left_running_is_stopped(self):
        pid_file = os.path.join(self.tmp.name, "pid")
        self.assert_refused(
            self.run_with(f"sleep 60 & echo $! > '{pid_file}'; {TESTS}", "--timeout", "3"), "timed out")
        with open(pid_file) as f:
            pid = f.read().strip()
        state = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True).stdout.strip()
        self.assertIn(state[:1], ("", "Z"), f"process {pid} is still running")

    def test_project_folder_that_does_not_exist(self):
        self.repo = os.path.join(self.tmp.name, "nowhere")
        self.assert_refused(self.run_with(TESTS), "no such folder")

    def test_missing_tool(self):
        self.assert_refused(self.run_with("no-such-test-runner"), "fails before anything is undone")

    def test_unknown_commit(self):
        self.assert_refused(self.run_with(TESTS, fix="0" * 40), "not a commit")

    def test_ignores_git_variables_from_a_hook(self):
        other = os.path.join(self.tmp.name, "other")
        os.makedirs(other)
        git(other, "init", "-q")
        env = dict(CLEAN_ENV, GIT_DIR=os.path.join(other, ".git"), GIT_WORK_TREE=other)
        result = self.run_with(TESTS, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(git(other, "worktree", "list").count("\n"), 0)
        self.assertEqual(git(other, "status", "--porcelain"), "")


class OldReplayScript(unittest.TestCase):
    def test_a_commit_it_cannot_check_out_is_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            git(tmp, "init", "-q")
            commit(tmp, "start", {"a.py": "A = 1\n"})
            r = subprocess.run(
                ["bash", os.path.join(SCRIPTS, "replay_incident.sh"), "--project", tmp,
                 "--incident-id", "x", "--pre-fix-sha", "0" * 40, "--test-command", "true"],
                env=CLEAN_ENV, capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class ReadingRunnerOutput(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, SCRIPTS)
        import would_catch
        self.read = would_catch.read_output

    def test_summaries(self):
        cases = {
            "===== 2 failed, 5 passed in 0.1s =====": (7, 2),
            "===== 5 passed in 0.1s =====": (5, 0),
            "Ran 4 tests in 0.0s\n\nFAILED (failures=1, errors=2)": (4, 3),
            "Ran 4 tests in 0.0s\n\nOK": (4, 0),
            "ℹ tests 6\nℹ pass 5\nℹ fail 1": (6, 1),
            "# tests 6\n# pass 6\n# fail 0": (6, 0),
            "Tests:       1 failed, 3 passed, 4 total": (4, 1),
            "     Tests  1 failed | 3 passed (4)": (4, 1),
            "test result: FAILED. 3 passed; 1 failed; 0 ignored\n"
            "test result: ok. 2 passed; 0 failed; 0 ignored": (6, 1),
            "ok  \texample.com/a\t0.012s\nFAIL\texample.com/b\t0.034s": (2, 1),
            "ok  \texample.com/a\t(cached)": (1, 0),
            "nothing to see": (None, None),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.read(text), expected)


if __name__ == "__main__":
    unittest.main()
