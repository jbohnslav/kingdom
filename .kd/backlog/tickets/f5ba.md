---
id: "f5ba"
status: closed
deps: [37d7]
links: []
created: 2026-12-15T15:02:45Z
type: bug
priority: 2
closed_at: 2026-12-15T18:09:58Z
resolution: completed
close_reason: "Verified shared focus in the CLI and wheel. Switching one Hand left the other on the original ticket."
closed_context: codex:e2c0c98ab28cf2c5
parent: fe51
---
# Show every Hand working on a ticket

When a second Hand starts work on the same ticket, both should remain
visible. Each session records its own focus. A ticket's assignee never
restricts who can work on it.

## Acceptance Criteria

- [x] Two Hands can start the same ticket. Status shows both on one ticket,
      and each Hand can still identify its current work.
- [x] One Hand switching tickets or ending its session leaves the other's
      focus intact.
- [x] After a restart, a fresh Hand can continue without releasing an
      assignment, overriding a claim or waiting for a timeout.

## Worklog

- 2026-12-15 — A second context started a claimed ticket, saw
  in_progress → in_progress and silently displaced the original Hand.
  Manual Council review recommended explicit takeover regardless of activity.
- 2026-12-15 — The King wants visibility without ownership enforcement.
  The bug is that the first Hand disappears when the second joins.
- [2026-12-15 13:09] [codex:e2c0c98ab28cf2c5] — Closed: Verified shared focus in the CLI and wheel. Switching one Hand left the other on the original ticket.

## Lifecycle

- 2026-12-15T18:09:58Z [codex:e2c0c98ab28cf2c5] — closed (completed): Verified shared focus in the CLI and wheel. Switching one Hand left the other on the original ticket.
