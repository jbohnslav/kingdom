# Kingdom architecture

The CLI uses Git to locate the main checkout. A linked checkout may have
its own copy of `.kd/`, which Kingdom leaves untouched. Git commands for
review run in the invoking worktree.

- `state.py` locates the project and keeps per-session activity under
  `.kd/runtime/`. The shared lock serializes creation and lifecycle updates.
- `ticket.py` reads and writes Markdown. The inventory covers `.kd/tickets/`
  and legacy branch, backlog and archive folders. File locks and atomic
  replacements protect updates. Stored relationships use full IDs.
- `overview.py` groups active tickets by parent, counts completed children
  and joins optional activity records by location and ID. The CLI and chat
  use the same overview. The Markdown body stays free-form.
- `cli/hook.py` uses exact session bindings for reminders and handoffs.
  A session records focus without reserving work.
- `council/` runs configured providers. Project conversations live under
  `.kd/threads/`. Review adds the requested ticket, or the calling Hand's
  current ticket if available, to a summary of Git changes.

Start with the [CLI workflow](../README.md) or the [upgrade guide](upgrading.md).
