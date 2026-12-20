# Upgrading to the project-wide workflow

Run `kd update` for an installed tool. Use `kd status` to find active work,
`kd tk ls` for selected tickets and `kd tk ls --all` for the full inventory.
Start working with `kd tk start <id>`. No branch setup or migration is required.

## Updating the CLI and skills

`kd update` upgrades an existing uv tool. If you installed Kingdom another
way, use that package manager to upgrade it. Kingdom stops before creating
a second installation or changing skills.

uv selects the newest compatible release allowed by your index, cooldown
and saved tool requirements. It keeps your Python selection, extra packages
and version pins. The command checks the installed executable, reports its
version and path, and lists changes to managed skill files.
If another `kd` comes first on PATH, compare `uv tool list --show-paths`
with `command -v kd`.

An exact pin keeps Kingdom at that version. Inspect your settings with
`uv tool list --show-version-specifiers --show-with --show-python`.
To intentionally replace a pin or local source with an index release,
run `uv tool install --upgrade kingdom-cli` and include any original
`--python`, `--with` and other install options you want to keep.

An unchanged version can mean a release is still in your organization's
package cooldown. To ask uv why it can't select 2.0.0 without changing
the installation, run

```bash
uv pip install --dry-run --refresh --python "$(uv tool dir)/kingdom-cli/bin/python" 'kingdom-cli==2.0.0'
```

If Kingdom 1.1.0 fails to start with a `click_type` error, reinstall with
a compatible Typer version. This keeps Kingdom eligible for later releases.

```bash
uv tool install --reinstall --with 'typer>=0.21.1,<0.22' kingdom-cli
kd --version
```

## Where your files are

Kingdom reads existing branch, backlog and archive tickets in the main
checkout. It leaves the files in place, including when you change their
status. Older open backlog files appear in the backlog until selected.
If an ID appears more than once the CLI lists candidate paths and refuses
to guess. Review the files and their references before resolving duplicates.

Linked worktrees always use the main checkout for tickets and activity.
Inside a Git repository, a nested `.kd/` directory no longer selects a
separate project. In a bare repository with linked worktrees, the shared
directory is under the bare repository. Use `kd tk find <id>` to locate the
file to edit. Commit tracked ticket changes from the main checkout.

**Before removing a linked worktree, run `kd doctor`.** Git can silently
delete ignored tickets when it removes a worktree. Under “Linked worktree
tickets”, Doctor lists files missing from the main checkout or differing
at the same relative path. Back up these files and bring over edits you
need. Kingdom never merges or deletes these copies during upgrade.

Kingdom 2.0 checks once per repository during `kd update` or on the first
plain `kd status` if you upgraded with 1.x or outside the repository.
The check records completion in the Git directory under `kingdom/`
(`.git/kingdom/` in a standard checkout), falling back to `.kd/runtime/`
for other layouts. Ticket commands and `kd status --json`
skip the check. Both `kd doctor` and `kd doctor --json` repeat it without
writing files, even if only a linked worktree has tickets. The JSON report
lists findings under `worktrees`.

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
