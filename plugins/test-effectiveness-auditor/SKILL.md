---
name: test-effectiveness-auditor
description: "Would today's tests catch an old bug if it came back? Undoes the production part of past fixes on current code and runs the suite. Use this skill when: (1) the user asks 'how good are our tests?', 'do our tests actually catch bugs?', 'would we catch this bug again?', 'measure test effectiveness', or 'audit our test suite'; (2) a team has anecdotal impressions about test quality but no data; (3) before investing in more tests, to identify which gaps matter most; (4) after an incident slipped through CI, to understand whether the test suite should have caught it; (5) when evaluating whether a CI pipeline is paying for itself. Produces a report at ~/Documents/<project>_test_effectiveness_audit.md with caught / missed / could-not-apply counts, a classified gap list, and targeted recommendations. Read-only relative to project source — does not modify code or auto-write tests."
---

# Test Effectiveness Auditor v2.0.1

Answers one question: **would today's tests catch this bug if it came back?** Coverage says
which lines ran, not whether any test would fail if they were wrong. This audit takes bugs the
project really had, puts each one back into today's code, and sees whether the suite notices.

Two methods, in priority order:

1. **Put the bug back** (main result): for each past fix, make a temporary worktree of the
   current HEAD, undo only the production part of that fix, and run the whole suite.
2. **CI history** (second signal): pull the CI runs that forced a change before merge, and sort
   them into real catches and noise (lint, formatting, flaky, infrastructure).

Version 1 ran the tests from just before each fix instead. That mostly showed that bugs which
got through had got through. [`references/pre_fix_replay.md`](references/pre_fix_replay.md)
keeps it for the one case where it still helps.

Mutation testing, removing test layers to compare, and coverage changes are not done here.

## When to run

- On demand when the user asks about test quality or effectiveness
- After an incident to triage "tests should have caught this" vs "fundamentally hard to catch"
- Before a test-investment cycle (writing more tests), to target the biggest gaps first
- Proactively suggest after you notice: a team asking "should we write more tests?", a project with `docs/findings/` or `docs/issues/` accumulating, or a manager expressing doubt about CI ROI

## Scope and non-goals

- **Read-only relative to project source.** The skill creates temp worktrees, runs tests, and reads git history. It never edits project code.
- **Never auto-writes tests.** Recommendations are produced as a human-reviewed backlog; the user decides which gaps to close.
- **Says when it cannot tell.** A missing dependency, tests that cannot load, a timeout or an
  unreadable output gives "could not check", never caught or missed.

## The audit workflow

### Phase 1: Discover

Gather the raw material before doing anything else. Parallel reads where possible.

#### 1a. Canonical test command

The test command is what Method 1 will execute inside a worktree. Check these in order and stop at the first hit:

1. `Makefile` targets named `test`, `ci`, `check` — use the actual shell command the target runs
2. `.github/workflows/*.yml` — find the step that invokes pytest/jest/go test/etc. and extract the exact command
3. `cloudbuild*.yaml` — same treatment
4. `pyproject.toml` `[tool.pytest.ini_options]` addopts or `setup.cfg` `[tool:pytest]`
5. Fallback: `pytest <tests_dir>` where `<tests_dir>` is wherever `test_*.py` files are concentrated

Record the exact command AND any required environment (e.g. `PYTHONPATH=.`, activating a venv, `SKIP_VI_TESTS=1`). If the command needs credentials or external services, note that and downgrade Method 1 scope.

#### 1b. Incident signal sources

For each signal below, list everything it finds:

- `docs/findings/*` — substantive post-mortems
- `docs/issues/*` — bug write-ups
- `docs/diagnostics/*`, `docs/audits/*` — project-specific incident docs
- Root-level `discovery_*.md`, `incident_*.md`, `postmortem_*.md`
- Git log: `git log --oneline --all -i --grep='fix\|bug\|revert\|hotfix\|incident' -n 500`
- GitHub closed issues with the `bug` label (if the project uses GitHub Issues): `gh issue list --state closed --label bug --limit 100 --json number,title,closedAt,url`

De-duplicate: a single incident often has a write-up AND a fix commit AND an issue. Merge into one record.

#### 1c. CI history

- `gh api repos/<owner>/<repo>/actions/runs?per_page=100` — filter to last 6 months
- If no GH Actions: `gcloud builds list --project=<project-id> --limit=200 --format=json` (Cloud Build) — note project ID must be supplied by the user
- If neither: record `ci_history_available=false` in the report; Method 2 degrades to "N/A — project does not run tests in CI" which is itself a finding worth reporting

#### 1d. Earlier results

A result belongs to one HEAD and one test command. If
`~/Documents/<project>_test_effectiveness.json` exists with the same `head` and `test_command`,
reuse it and run only the fixes it does not list, with `--json` set to a second file: the script
overwrites the file it is given. Otherwise run them all again.

### Phase 2: Select the fixes to put back

Do NOT take every git commit matching "fix": that is hundreds of commits and most are cosmetic
(typos, renames, doc fixes). Prioritise:

1. Every incident with a write-up in `docs/findings/`, `docs/issues/`, `docs/diagnostics/`,
   `docs/audits/`. A person already judged these worth writing down.
2. Every commit matching `revert` or `hotfix`. These almost always mean the bug reached production.
3. Commits matching `fix(<critical-component>):`, where the component comes from the most-changed
   source files.
4. Cap at 10 for a first pass. Beyond that the report is noise.

For each one, resolve:
- `incident_id`: a readable name (for example `mask_zero_injection_bug`)
- `fix_commit`: the SHA where the fix landed. If a merge was squashed, that is the squash commit.
- `source`: write-up path or commit message

Show this list to the user and get it confirmed before spending minutes to hours running it.
The user may drop entries ("that was a doc fix") or add ones the search missed.

### Phase 3: Put each bug back

```bash
python3 scripts/would_catch.py --project "$PROJECT" \
  --test-command "$TEST_COMMAND" \
  --fix <fix_commit> --fix <fix_commit> \
  --json ~/Documents/<project>_test_effectiveness.json
```

The script first runs the suite on unchanged code and stops if it is not green or if it cannot
see that any test ran. Then, for each fix, in a temporary worktree of HEAD, it undoes the changes
to production files (tests, Markdown, CI files and version numbers are left as they are) and runs
the suite. The user's working tree is not touched. Uncommitted changes are not tested.

| verdict | meaning |
|---|---|
| `caught` | a test failed |
| `missed` | every test still passed. A note says if the tests never even loaded the changed files |
| `could_not_apply` | the fix cannot be undone: those lines, or lines next to them, changed since; or it changed no production file, or (Python) only comments or layout |
| `could_not_check` | timeout, tests could not load, no tests ran, or fewer ran than before; or (Python) the tests passed and only docstrings differ |

Before trusting the numbers:

- **Every suite in the command.** Tests you leave out cannot catch anything.
- **Editable installs.** If the package is installed with `pip install -e`, the tests may import
  the real checkout, not the worktree, and everything reads `missed`. Use a command that points at
  the worktree, for example `PYTHONPATH=src:. pytest -q`. The script does not install anything.
- **A miss that is not a bug.** A "fix" commit can be a typo, a type hint or a line wrap. Read the
  diff of every `missed` before calling it a gap. The script sets aside comment-only and
  docstring-only changes in Python; it cannot see the others.
- **Files you would not call production** (generated files, fixtures in odd places): add
  `--exclude 'pattern'`.
- **Runner not recognised** (it reads pytest, unittest, node --test, jest, vitest, cargo, go):
  after checking the command really runs tests, add `--exit-code-only`.
- The default time limit is 20 minutes per run (`--timeout`, in seconds).

### Phase 4: Read the results

See `references/classification_taxonomy.md` for the full rules.

- **`caught`**: read the names of the failing tests. If none has anything to do with the bug
  (a flaky or unrelated test), mark it `ambiguous` and ask the user. A fix that shipped with its
  own test will usually be caught; say how many of the catches are that kind.
- **`missed`**: decide between **`gap_testable`** (a unit or integration test could express the
  behaviour: logic error, data transformation, broken contract between layers) and
  **`gap_hard`** (external API change, upstream schema drift, config or secret change, load-only
  race). When unsure, say `gap_testable`.
- **`could_not_apply`** and **`could_not_check`**: report the counts, with the reason. Neither
  says anything about how good the tests are. Do not fold them into the rate.

### Phase 5: CI history analysis (Method 2)

If `ci_history_available=true` in Phase 1:

1. Pull all CI runs in the last 6 months where `conclusion == "failure"` that were attached to PRs later merged (i.e. the failure forced a change, not a PR the author abandoned).
2. For each failed run, fetch the logs or the failing step's summary.
3. Classify each failure as one of:
   - `real_catch` — genuinely prevented a bug (logic error, integration break, data issue)
   - `author_hygiene` — lint, formatting, type error that the author would have caught locally if they'd run the linter before pushing (still worth having, but the skill's claim on "test effectiveness" is weaker)
   - `flake` — the retry passed without code change
   - `infra` — CI image update, secret rotation, external service outage
4. Report the split as `real_catch / (real_catch + author_hygiene + flake + infra)` — this is the "effective catch" rate of CI.

If `ci_history_available=false`, write a single paragraph explaining why Method 2 is N/A for this project and recommend enabling CI tests as a finding.

### Phase 6: Write the report

Write to `~/Documents/<project-name>_test_effectiveness_audit.md`. ALWAYS use this exact template:

```markdown
# Test Effectiveness Audit — <project-name>
_Generated <YYYY-MM-DD> at commit <short-sha>; skill v<version>._

## Summary

- **Past fixes tried:** N
- **Bugs that could be put back and judged:** J (could not apply: A; could not check: C)
- **Caught by today's tests:** X of J (of which Y only by the test that shipped with the fix)
- **Missed:** J−X (testable gaps: G; hard to catch: H)
- **CI effective-catch rate (Method 2):** Z% of PR-blocking CI failures were real catches, or N/A.

Bottom line: <one honest sentence>.

## Method 1 — Putting old bugs back

| # | Incident | Fix SHA | Verdict | Gap type | Notes |
|---|----------|---------|---------|----------|-------|
| 1 | mask_zero_injection_bug | abc1234 | caught | — | test_mask_mode_propagation.py failed |
| 2 | ... | ... | missed | gap_testable | ... |

### What the misses have in common
- <short grouping, e.g. "2 of 3 testable gaps are data-transformation edge cases">

## Method 2 — CI history

(If applicable.) Breakdown of last-6-months PR-blocking CI failures:
- Real catches: X (Y%)
- Author hygiene: ...
- Flakes: ...
- Infra: ...

## Gap backlog — what to add

Ordered by estimated impact (highest first). Each entry links to the originating incident.

1. **<gap name>** — affected component, type of test that would close it, pointer to incident
2. ...

## Recommendations

- Highest-leverage test investments
- Any CI-config changes (e.g. run tests in CI if not currently run)
- Flaky tests to stabilize

## Methodology notes

- Fixes tried: <how selected>
- Test command: <exact command>
- Classification rules: see references/classification_taxonomy.md
- Environment caveats (e.g. PYTHONPATH=., skipped tests): <list>

## Reproducibility

Raw results: `~/Documents/<project-name>_test_effectiveness.json` (HEAD, command, one row per fix).
```

### Phase 7: Present and hand off

- Surface the report path to the user
- Highlight the 2-3 most actionable findings from the gap backlog
- Offer to open the top-priority gap as a ticket / discussion, but do NOT auto-write tests — the user decides

## Using the helper scripts

The skill bundles four scripts; the agent SHOULD use them to avoid reinventing the wheel:

- `scripts/identify_incidents.py` — input: project path; output: JSON of candidate incidents merged from docs/ + git log. Run once at Phase 1b.
- `scripts/would_catch.py` — input: project path, test command, fix commits; output: a table and JSON with one verdict per fix. Exit 0 if at least one bug was judged, 2 if there is no result. Phase 3.
- `scripts/replay_incident.sh` — the older run at the commit before a fix; only for [`references/pre_fix_replay.md`](references/pre_fix_replay.md).
- `scripts/fetch_ci_history.sh` — input: repo slug OR cloud build project id; output: JSON of CI runs in last 6mo with conclusion + URL. Run once at Phase 1c.

See each script's header comment for full usage.

## Writing guidelines

- Be honest about sample size. A 5-incident audit is a directional signal, not a statistically significant measurement. Say so in the report.
- Be conservative. `could_not_check` and `ambiguous` are honest. Forcing a weak case into caught or missed corrupts the measurement.
- Don't read "missed" as "the test suite is bad". Some bugs are hard to catch with unit or integration tests; `gap_hard` covers that.
- Don't recommend tests the skill hasn't earned. The gap backlog should only suggest tests where a missed bug points at a specific behaviour.

## Limitations

- Needs a test command that runs on this machine. Heavy external services or custom Docker runners
  give many `could_not_check`; use Method 2 then.
- Old fixes often cannot be undone on current code. In a young or fast-changing file most of them
  may read `could_not_apply`.
- Only bugs that were fixed in a commit can be put back.
- A caught bug means some test failed, not that the failure message explains the bug.
- CI history needs `gh` (GitHub) or `gcloud` auth and a project id (Cloud Build). Without them,
  Method 2 is skipped.

## Version history

- v2.0.1 (2026-12-24): a Python fix that changed only comments is now `could_not_apply`, and one
  that changed only docstrings is `could_not_check` when the tests pass. Both read `missed` before.
- v2.0.0 (2026-12-23): the main method now puts old bugs back into current code
  (`scripts/would_catch.py`) instead of running old tests on old code. `replay_incident.sh`
  now exits 2, not 0, when it cannot create its worktree.
- v1.0 (2026-04-24): Initial release. Method 1 (historical replay) + Method 2 (CI history). Kept a per-incident cache.
