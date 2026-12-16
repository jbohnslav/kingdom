# Upgrading to the project-wide workflow

Run `kd update` for an installed tool. Use `kd status` to find active work,
`kd tk ls` for selected tickets and `kd tk ls --all` for the full inventory.
Start working with `kd tk start <id>`. No branch setup or migration is required.

## Where your files are

Kingdom reads existing branch, backlog and archive tickets in the main
checkout. It leaves the files in place, including when you change their
status. Older open backlog files appear in the backlog until selected.
If an ID appears more than once the CLI lists candidate paths and refuses
to guess. Review the files and their references before resolving duplicates.

Linked worktrees always use the main checkout for tickets and activity.
Inside a Git repository, a nested `.kd/` directory no longer selects a
separate project. In a bare repository with linked worktrees, the shared
directory is under the bare repository.
Kingdom leaves any separate copies alone. Check for work saved only in a
linked copy before removing that worktree. Use `kd tk find <id>` to locate
the file to edit. Tracked ticket changes appear in the main checkout and
can be committed there separately.

New tickets live under `.kd/tickets/`. Existing ignore rules stay in place.
Fresh projects ignore tickets by default. To track them, remove `tickets/`
from `.kd/.gitignore` and add the files from the main checkout. Local files
survive a restart but need your own backup for disk failure protection.

## Command changes

The first `kd tk create` replaces branch initialization. Pull and defer
change status in place. The workspace readiness check, board moves, Lord
and Peasant commands and separate design workflow are retired. Existing
documents, sessions and worktrees are left alone. Old worker settings are
ignored. Council chat, ask and review remain available. Use
`kd council list --all` to find older conversations.

For Codex subagent isolation, refresh the Kingdom plugin with `kd update`
and review the new Bash `PreToolUse` hook in a fresh Codex session.
When a child inherits its parent's thread ID, Kingdom matches the shell
call to the child ID supplied by the hook. The temporary record contains
only that ID and is removed after the call. If your host supplies neither
a distinct thread nor matching hooks, set a separate `KD_CONTEXT` per Hand.

`kd tk assign` and `kd tk unassign` are retired. Old assignee fields remain
in Markdown. Use `kd tk start <id>` to record your focus and `kd status`
to see which sessions are working on each ticket.

Use `kd tk status` for `open`, `backlog`, `in_progress`, `in_review` or
`blocked`. Use `kd tk close` and `kd tk reopen` for closure and reopening.
Older custom statuses remain readable with `kd tk ls --all` and `kd tk show`.

For rollback, keep a copy of your original `.kd/`. Older releases cannot
discover new project-level tickets. Save those files separately before
restoring a prior version.
