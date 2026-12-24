# Incident classification taxonomy

`scripts/would_catch.py` gives each past fix a verdict: `caught`, `missed`, `could_not_apply` or
`could_not_check`. This page says how to read them.

## `could_not_apply` and `could_not_check`

Neither is a judgement on the tests. Report the counts and leave both out of the rate.

- `could_not_apply`: the fix changed only tests, Markdown, CI or version numbers; or its lines (or
  the lines next to them) changed since; or undoing it changes nothing, or (Python) only comments
  or layout.
- `could_not_check`: timeout; tests that cannot load (missing dependency, import or build error);
  no tests ran; fewer tests ran than on unchanged code; or (Python) the tests passed and only
  docstrings differ, which is a bug only if users see that text.

Many `could_not_check` means an environment problem, not a test problem.

## `caught`

A test failed with the bug put back. Read the failing names. If the failing tests have nothing to do
with the fix (compare the commit subject, the changed files and any write-up), use `ambiguous`.

## `gap_testable` (a missed bug a test could express)

- Logic errors in a pure function
- Data-transformation bugs (wrong filter, off-by-one, missing NULL handling)
- API contract mismatch between two internal modules
- Assertion missing where an invariant was violated
- Config-handling bugs where the config values themselves are in-repo

These are the actionable entries for the gap backlog.

## `gap_hard` (a missed bug that unit tests are poorly placed to catch)

- Upstream data schema change in an external system
- Third-party API contract change or behavior change
- Cloud infra config drift (secret rotation, IAM change, missing VPC route)
- Race condition detectable only under production load
- UI/rendering bug that no assertion in the existing framework captures

These are worth recording but not prioritizing for new unit tests. The right fix is usually a contract test, a monitor, or a schema-drift detector — not a unit test.

Edge case: a bug triggered by external data drift MAY be catchable by a test that pins the data contract (e.g. schema validation on ingest). If that test would be small and low-maintenance, prefer `gap_testable`. If the contract is too fluid or the data source too unstable, prefer `gap_hard`.

## `ambiguous`

A test failed, but not clearly because of the bug: a flaky test, or an unrelated part of the
project. Do not count it as caught or missed. List it for a person to decide.

## Method 2 (CI history) sub-classifications

Applied to each PR-blocking CI failure, not to incidents:

### `real_catch`
The CI failure represented a real bug the author was about to merge. Examples:
- Logic test failing for a regression in business logic
- Integration test catching a broken contract between services
- Data test catching a malformed migration

### `author_hygiene`
The failure would have been caught by a local pre-commit or a linter if the author had run it. Examples:
- Black / prettier formatting
- Pyflakes / ESLint warnings
- Type-check errors the IDE would flag

Still valuable (it's a safety net), but these don't speak to "test effectiveness" in the "catches bugs" sense. Report them as a separate bucket.

### `flake`
Re-run of the same SHA passed without code change. These are test-suite quality debt — they erode signal over time. Report the rate separately.

### `infra`
Failure caused by CI runner, base image, secret rotation, external service outage. Not a code problem, not a test problem. Report separately.

## Reporting convention

In the audit report, present Method 1 counts and rate:
- **Catch rate** = `caught / (caught + gap_testable + gap_hard)`
- Report `ambiguous`, `could_not_apply` and `could_not_check` as separate counts

For Method 2:
- **Effective CI catch rate** = `real_catch / (real_catch + author_hygiene + flake + infra)`
- Report each bucket as raw count AND percent; the composition matters as much as the total rate
