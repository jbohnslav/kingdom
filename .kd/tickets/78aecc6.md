---
id: "78aecc6"
status: closed
deps: []
links: []
created: 2026-12-16T15:25:22Z
type: bug
priority: 2
closed_at: 2026-12-16T15:33:31Z
resolution: completed
close_reason: "Verified exact path bytes on macOS. Ruff passed and full suite including Textual passed with 1666 tests and one expected failure."
closed_context: codex:89234876d289f88f
---
# Preserve carriage returns in main checkout paths during worktree discovery

On `codex/fe51-simple-kingdom`, the [PR #79 review](https://github.com/jbohnslav/kingdom/pull/79#issuecomment-7775598987) prompted a check of unusual Git paths. Python's text mode translated a literal carriage return to a newline. In `src/kingdom/state.py`, `project_checkout` now reads Git's first NUL-delimited record as bytes and decodes it with `os.fsdecode`.

## Acceptance Criteria

- [x] A linked worktree resolves the exact main checkout path when the name contains a carriage return.

## Verification

The regression test in `tests/test_project.py` failed before the fix and passed afterward. Manually verified that `uv run kd tk create` from a linked worktree wrote only to the correct main checkout and `uv run kd tk find` returned the exact path bytes.

## Lifecycle

- 2026-12-16T15:33:31Z [codex:89234876d289f88f] — closed (completed): Verified exact path bytes on macOS. Ruff passed and full suite including Textual passed with 1666 tests and one expected failure.

## Worklog

- [2026-12-16 10:33] [codex:89234876d289f88f] — Closed: Verified exact path bytes on macOS. Ruff passed and full suite including Textual passed with 1666 tests and one expected failure.
