---
id: "0c6fce7"
status: closed
deps: []
links: []
created: 2026-12-16T15:38:30Z
type: task
priority: 2
closed_at: 2026-12-16T15:44:53Z
resolution: completed
close_reason: "Verified warning, clean result, shared marker, read-only diagnostics and JSON output. Ruff and 1670 tests passed with one expected failure."
closed_context: codex:89234876d289f88f
---
# Warn once on upgrade about tickets left in linked worktrees

For the 2.0 transition, check linked worktrees once per repository on successful `kd update` or the first plain `kd status`. A 1.x upgrade still runs the old CLI. The status fallback also covers users who upgrade outside the repository.

On `codex/fe51-simple-kingdom`, the check in `src/kingdom/cli/__init__.py` uses a locked completion marker shared by all Hands, including for a clean result. The read-only check in `src/kingdom/doctor.py` compares raw bytes by relative ticket path across current and legacy layouts. Run `kd doctor` for a fresh report or inspect `worktrees` in its JSON output. Linked copies remain outside the active inventory.

## Verification

Tested an isolated package upgrade with a stub for the installer, ignored copies, duplicate legacy IDs, differing and identical files, and multiple concurrent status commands. See 6c85334 for repositories with no main ticket store.

## Acceptance Criteria

- [x] Show an upgrade warning once and list details in kd doctor.
- [x] No recurring worktree scans on everyday commands or changes to linked ticket files.

## Lifecycle

- 2026-12-16T15:44:53Z [codex:89234876d289f88f] — closed (completed): Verified warning, clean result, shared marker, read-only diagnostics and JSON output. Ruff and 1670 tests passed with one expected failure.

## Worklog

- [2026-12-16 10:44] [codex:89234876d289f88f] — Closed: Verified warning, clean result, shared marker, read-only diagnostics and JSON output. Ruff and 1670 tests passed with one expected failure.
