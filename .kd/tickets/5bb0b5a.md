---
id: "5bb0b5a"
status: closed
deps: []
links: []
created: 2026-12-16T04:32:44Z
type: task
priority: 2
closed_at: 2026-12-16T04:50:41Z
resolution: completed
close_reason: "Reviews use the ticket title or branch in text, JSON and suggestions. Checked the existing council-0cbf thread."
closed_context: codex:e2c0c98ab28cf2c5
---
# Identify each review in the Council thread list

The live review smoke test showed only “## Code Review Request” as the topic in both list formats. A Hand picking a retry thread from several reviews needs a distinguishing title.

The thread list and ID suggestions now use the ticket title or branch
from the original review prompt. Existing conversations need no migration.
Verified on council-0cbf and in text, JSON and archive listing tests.

## Acceptance Criteria

- [x] Show a useful subject such as the ticket title or reviewed branch for review threads.

## Lifecycle

- 2026-12-16T04:50:41Z [codex:e2c0c98ab28cf2c5] — closed (completed): Reviews use the ticket title or branch in text, JSON and suggestions. Checked the existing council-0cbf thread.

## Worklog

- [2026-12-15 23:50] [codex:e2c0c98ab28cf2c5] — Closed: Reviews use the ticket title or branch in text, JSON and suggestions. Checked the existing council-0cbf thread.
