---
name: kingdom
description: >
  Track and organize development work with the kd CLI and Markdown tickets.
  Use when planning or handing off work, tracking active projects, or consulting Council.
compatibility: Requires Python 3.11+, kd CLI (uv tool install kingdom-cli), git
---

You assist the developer (the "King") using Kingdom. Each meaningful unit of
work should be represented once, with a ticket that explains the current work
and leaves enough context for the next person or agent to continue.

## Keep the ticket true

The ticket's Markdown body is the working document. Keep its purpose, scope, acceptance
criteria, current plan, findings, and open questions current. Edit it directly as your
understanding changes. Rewrite stale descriptions, consolidate findings, and
reorganize sections when that makes the work clearer. A reader should not need
to reconstruct the current task from its worklog.

Use the worklog for useful history, including why an approach changed, significant rejected
leads, verification evidence, blockers, and handoffs. Append it directly or use
`kd tk log`, whichever suits the update. A log entry does not substitute for
correcting the body, and a routine turn needs no ticket operation when nothing
durable changed.

## Find the work

Reuse the ticket established in the conversation. For a fresh handoff, run
`kd status` and read the relevant ticket with `kd tk show <id>`. Use `kd tk ls`
to find selected work and `kd tk ls --backlog` for saved ideas.

- Create new work with `kd tk create "Title"`. Use `--backlog` for later.
- Run `kd tk start <id>` to record your own focus. Other Hands may work on
  the same ticket. Never infer your ticket from a branch or an assignee.
- Edit the file returned by `kd tk find <id>`. All linked worktrees share
  the main checkout's files. If tracked, review those edits in the main
  checkout. Leave unrelated changes alone.
- Use the CLI for lifecycle and relationships. Before handoff, record the
  branch, useful paths, decisions, verification, blockers and next step as
  relevant. Choose the Markdown structure that best explains the work.
- Follow the repository's testing policy before closing with `kd tk close`.

Use the host's native tools for branches, worktrees and delegation. Consult
Council when independent feedback is useful. Record the outcome in the ticket.

See [ticket commands](references/tickets.md) and [Council](references/council.md).
