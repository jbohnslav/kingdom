---
id: "c5da"
status: closed
deps: [104b]
links: []
created: 2026-12-15T15:40:12Z
type: task
priority: 2
closed_at: 2026-12-15T18:09:58Z
resolution: completed
close_reason: "Real linked checkout test kept a tracked copy intact and recovered the handoff after worktree removal. Verified ignore defaults and opt-in tracking."
closed_context: codex:e2c0c98ab28cf2c5
parent: fe51
---
# Share the main checkout's tickets across all worktrees

Create all new tickets and epics in `.kd/tickets/`. Keep each file at the
same path as its status changes. Read older branch, backlog and archive files
where they are. No migration is required.

On first ticket creation (aed8), include `tickets/` in the generated `.kd/.gitignore`.
Preserve existing projects' tracking choices on upgrade or repeated setup.

## Existing files

Leave old ticket files in place. Do not require a migration or implement
legacy board management to preserve them. Keep old backlog ideas out of
the everyday list even if their frontmatter says `open`.

## Shared storage

Resolve the main checkout through Git before looking for `.kd/` in a
linked worktree. Use the main checkout for tickets, their write locks
and agent activity. This applies even when the linked checkout has its
own tracked copy. Leave that copy alone. No per-worktree inventory,
comparison, synchronization or reconciliation is needed.

Return the main checkout's ticket path from `kd tk find` so agents can
edit the right Markdown directly. Run Git operations and code review in
the invoking checkout. A tracked ticket edit appears in the main checkout.

## Acceptance Criteria

- [x] In a fresh Git repository, verify with `git check-ignore` that both
      open and backlog tickets are ignored while `.kd/config.json` remains
      eligible for tracking. Removing the ticket rule opts into tracking.
- [x] Reinitializing an existing project preserves custom ignore rules
      and tracked tickets. No upgrade untracks files.
- [x] `kd tk create "Title"` writes `status: open`. Adding `--backlog`
      writes `status: backlog`. Verify both with and without an existing
      branch workspace. Both commands create files in `.kd/tickets/`.
- [x] New tickets and epics keep the same `.kd/tickets/<id>.md` path
      through backlog, active work, closure and reopening, even when a
      legacy branch board or `.kd/current` exists.
- [x] First creation and upgrades preserve the paths and contents of
      existing branch, backlog and archive tickets.
- [x] With one selected open task and many ideas saved for later,
      `kd tk ls` shows the selected task and hides the ideas. The backlog
      view still finds them after a restart, including legacy backlog ideas.

- [x] Create and start a ticket in a linked worktree. Main and linked
      checkouts immediately see the same agent activity and resolve the
      same Markdown path. Direct edits are visible before any Git commit.
- [x] Repeat with a different tracked copy in the linked checkout. Leave
      it byte-for-byte unchanged. Verify review diffs the invoking tree.
- [x] Remove the disposable linked worktree. The ticket and its worklog
      remain available in the main checkout.

## Worklog

- 2026-12-15 — Counted tracked ticket statuses on master. Of 27 open
  tickets, 24 are in backlog, two in archives and one on a branch.
  Filtering by raw status alone would put old ideas in the everyday list.
- [2026-12-15 13:09] [codex:e2c0c98ab28cf2c5] — Closed: Real linked checkout test kept a tracked copy intact and recovered the handoff after worktree removal. Verified ignore defaults and opt-in tracking.

## Lifecycle

- 2026-12-15T18:09:58Z [codex:e2c0c98ab28cf2c5] — closed (completed): Real linked checkout test kept a tracked copy intact and recovered the handoff after worktree removal. Verified ignore defaults and opt-in tracking.
