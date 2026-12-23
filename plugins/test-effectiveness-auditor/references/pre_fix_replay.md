# The older method: run the tests from just before the fix

Version 1 of this skill checked out the commit before each fix and ran the suite as it stood then.
It asks "did the tests of that day catch this bug?".

**It is not a measure of today's tests.** If the bugs you pick got through, the tests of that day
mostly passed, so the answer is largely decided before you run it.

It can still help where tests do not run in CI: a failing run at the pre-fix commit shows a test
that would have stopped the bug had anyone run it.

```bash
bash scripts/replay_incident.sh --project "$PROJECT" --incident-id "$ID" \
  --pre-fix-sha "$(git -C "$PROJECT" rev-parse "$FIX^")" --test-command "$TEST_COMMAND"
```

Treat a failure as a catch only if the failing test is about the bug. A missing dependency at that
old commit also fails, and means nothing.
