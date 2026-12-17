---
id: "2f5afe1"
status: closed
deps: []
links: []
created: 2026-12-16T03:26:32Z
type: task
priority: 2
closed_at: 2026-12-16T04:33:16Z
resolution: completed
close_reason: "Retry requires this session’s exact current thread or an explicit ID. Verified a different Hand could not resend a live scratch prompt."
closed_context: codex:e2c0c98ab28cf2c5
---
# Require an explicit Council thread on retry when this Hand has no current thread

With only Hand A's thread present, a fresh Hand B calling council retry without an ID selected A's thread and dispatched A's prompt. Reproduced with the provider mocked. Shared project storage broadened the old most-recent fallback across worktrees.

## Acceptance Criteria

- [x] Retry uses the caller's thread or asks for an explicit ID. A missing or stale pointer can never trigger an unrelated provider call.

## Lifecycle

- 2026-12-16T04:33:16Z [codex:e2c0c98ab28cf2c5] — closed (completed): Retry requires this session’s exact current thread or an explicit ID. Verified a different Hand could not resend a live scratch prompt.

## Worklog

- [2026-12-15 23:33] [codex:e2c0c98ab28cf2c5] — Closed: Retry requires this session’s exact current thread or an explicit ID. Verified a different Hand could not resend a live scratch prompt.
