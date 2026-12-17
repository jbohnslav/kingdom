---
id: "aed8"
status: closed
deps: []
links: []
created: 2026-12-15T15:02:11Z
type: bug
priority: 2
closed_at: 2026-12-15T18:09:58Z
resolution: completed
close_reason: "Tested first create before a commit, on detached HEAD, in a linked subdirectory and from two concurrent processes. Verified bundled skill installation."
closed_context: codex:e2c0c98ab28cf2c5
parent: fe51
---
# Initialize Kingdom on the first ticket creation

Let a Hand run `kd tk create "Title"` in a fresh Git repository. Create
the shared ticket directory and ignore rules from c5da as needed. Remove
the top-level `kd start` command and its branch selection machinery.
Keep `kd tk start <id>` for agent activity.

## Acceptance Criteria

- [x] First creation works before the first commit, with detached HEAD,
      from a subdirectory and from a linked worktree. It writes one ticket
      under the main checkout without requiring a branch or current pointer.
- [x] Cover default open and explicit backlog creation. Concurrent first
      creates preserve both tickets and existing configuration.
- [x] Update setup guidance and errors. Verify first-use skill installation
      behavior explicitly, since the old startup path also installs skills.

## Worklog

- 2026-12-15 — The old startup flow reported detached HEAD after
  `git init -b main` before the first commit. Ticket creation already calls
  `ensure_base_layout` but first requires a preexisting Kingdom root.
- [2026-12-15 13:09] [codex:e2c0c98ab28cf2c5] — Closed: Tested first create before a commit, on detached HEAD, in a linked subdirectory and from two concurrent processes. Verified bundled skill installation.

## Lifecycle

- 2026-12-15T18:09:58Z [codex:e2c0c98ab28cf2c5] — closed (completed): Tested first create before a commit, on detached HEAD, in a linked subdirectory and from two concurrent processes. Verified bundled skill installation.
