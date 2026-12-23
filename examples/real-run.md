# A real run: wan-huiyan/memory-hygiene

Run on 2026-12-23 at its public head `7b30e95`, on all five commits up to that head whose
subject starts `fix:` or `fix(`.

## With both test suites

```bash
python3 would_catch.py --project memory-hygiene \
  --test-command "npm test && python3 -m unittest discover -s tests/context_routing" \
  --fix 7b30e95 --fix 70b1b6b --fix a6eaa0c --fix 63666d7 --fix eeb5bed
```

Tested at 7b30e9593 with `npm test && python3 -m unittest discover -s tests/context_routing` (169 tests).

| fix | subject | verdict | note |
|---|---|---|---|
| 7b30e9593 | fix: name which provider failure fired, and cap fan-out by relevance ( | caught |  |
| 70b1b6ba4 | fix: drop the release workflow's paths filter — it fails by NOT RUNNIN | could not apply | the fix changed only tests, Markdown, CI or version numbers |
| a6eaa0c49 | fix: resolve session-handoff's label_audit.py across all three install | could not apply | the fix changed only tests, Markdown, CI or version numbers |
| 63666d740 | fix: sync package.json and README to v3.3.0 (version drift) | could not apply | the fix changed only tests, Markdown, CI or version numbers |
| eeb5bed59 | fix(plugin): restructure to canonical plugins/<name>/ layout (#1) | could not apply | those lines, or lines next to them, have changed since |

Caught 1, missed 0, could not apply 4, could not check 0.
Of the 1 bugs that could be put back, the tests caught 1.

Three of the five changed only tests, Markdown, CI or version numbers, so there was no code to put
back, and one no longer reverses. This is one bug, not a score for the suite.

## The same newest fix, with only the JavaScript tests

```bash
python3 would_catch.py --project memory-hygiene --test-command "npm test" --fix 7b30e95
```

Tested at 7b30e9593 with `npm test` (56 tests).

| fix | subject | verdict | note |
|---|---|---|---|
| 7b30e9593 | fix: name which provider failure fired, and cap fan-out by relevance ( | missed | the tests never loaded the changed files: they are untested, or the tests import another copy |

Caught 0, missed 1, could not apply 0, could not check 0.
Of the 1 bugs that could be put back, the tests caught 0.

The fix is in Python and its tests are Python, so `npm test` never loaded the changed files. The
note says so. Give the tool every suite you rely on.
