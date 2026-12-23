# test-effectiveness-auditor

[![Claude Code](https://img.shields.io/badge/Claude_Code-skill-orange)](https://claude.com/claude-code) [![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**Would today's tests catch this bug if it came back?** For anyone deciding where to spend testing
time on a project with a history of bug fixes. It takes each past fix, undoes only the production
part of it on today's code, runs your tests, and reports:

| caught | missed | could not apply | could not check |
|---|---|---|---|
| a test failed | the bug is back and every test passes | the fix no longer reverses cleanly, or it changed no code | timeout, tests that cannot load, no tests ran |

Coverage shows which lines ran. This shows whether your tests notice your own old bugs.

## A real run

On [`memory-hygiene`](https://github.com/wan-huiyan/memory-hygiene) at `7b30e95`, on all five
`fix:` and `fix(...)` commits up to it ([full output](examples/real-run.md)):

- **1 caught, 0 missed, 4 could not apply** (three changed only tests, Markdown, CI or version
  numbers; one no longer reverses). One bug is a demonstration, not a score.
- The same fix read **missed** when the command left out the Python tests, with a note that the tests
  never loaded the changed files.

The script's own tests build a small repository with one fix for each outcome:
`python3 -m unittest discover -s tests`.

## Run it without Claude

```bash
python3 plugins/test-effectiveness-auditor/scripts/would_catch.py \
  --project /path/to/your/repo --test-command "pytest -q" \
  --fix <commit> --fix <commit>
```

It needs a suite that is green on `HEAD`. It works in temporary git worktrees and does not edit your
files. It does not install dependencies. If your package is installed in editable mode, point the
command at the worktree (for example `PYTHONPATH=src:. pytest -q`), or every bug will read as missed.
It reads the summaries of unittest and `node --test` (both run for real here), and of pytest, jest,
vitest, cargo and go (checked only against sample summary lines).

## Install

Run the two commands one at a time:

```
/plugin marketplace add wan-huiyan/test-effectiveness-auditor
```

```
/plugin install test-effectiveness-auditor@wan-huiyan-test-effectiveness-auditor
```

It is also listed in the [claude-ecosystem-hygiene](https://github.com/wan-huiyan/claude-ecosystem-hygiene)
marketplace:

```
/plugin marketplace add wan-huiyan/claude-ecosystem-hygiene
```

```
/plugin install test-effectiveness-auditor@claude-ecosystem-hygiene
```

Or copy the skill by hand:

```bash
git clone --depth 1 https://github.com/wan-huiyan/test-effectiveness-auditor.git /tmp/test-effectiveness-auditor
mkdir -p ~/.claude/skills && cp -R /tmp/test-effectiveness-auditor/plugins/test-effectiveness-auditor ~/.claude/skills/test-effectiveness-auditor
```

## What Claude does with it

Ask "audit our test suite: would we catch our old bugs again?" The skill:

1. Finds your test command and your past incidents (`docs/findings/`, `docs/issues/`, git log).
2. Proposes up to 10 fixes and waits for you to confirm them.
3. Runs `would_catch.py` on them.
4. Splits the misses into bugs a test could express and bugs it is poorly placed to catch.
5. Looks at CI history: of the failures that forced a change before merge, how many were real
   catches rather than lint, flaky tests or infrastructure.
6. Writes a report with a list of gaps to `~/Documents/<project>_test_effectiveness_audit.md`.

It never edits your code or writes tests. You decide which gaps to close.

## Limitations

- Old fixes often cannot be undone on current code, so some bugs cannot be judged.
- A fix that shipped with its own test will usually read as caught. The misses are the useful rows.
- Only bugs that were fixed in a commit can be put back.
- The CI history step needs `gh` (GitHub) or `gcloud` (Cloud Build) access.
- This is not mutation testing. For planted, artificial faults use a tool such as
  [mutmut](https://github.com/boxed/mutmut).

## Related

- [memory-hygiene](https://github.com/wan-huiyan/memory-hygiene): clean up Claude Code's persistent memory
- [claude-ecosystem-hygiene](https://github.com/wan-huiyan/claude-ecosystem-hygiene): audit your Claude Code setup; includes an A/B harness

## Version History

- v2.0.0 (2026-12-23): the main method now puts old bugs back into current code
  (`scripts/would_catch.py`). The old method, running old tests on old code, mostly showed that
  bugs which got through had got through. `replay_incident.sh` now exits 2 when it cannot create
  its worktree. Fixed the install commands.
- v1.0.0 (2026-04-24): Initial release. Historical replay and CI history.

## License

MIT
