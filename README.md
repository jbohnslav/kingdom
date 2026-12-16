# Kingdom

Kingdom keeps a shared Markdown record of what you're working on. Run
`kd status` after a restart to find active projects, see progress and pick
up the next step. Several agents can use the same checkout or linked Git
worktrees. Council provides interactive discussion and code review.

## Install

```bash
uv tool install kingdom-cli  # add --python 3.11 if Python 3.11+ is not installed yet
```

Codex users can install the Kingdom skill and lifecycle hooks as one local
plugin:

```bash
kd plugin install codex
```

Start a new Codex task after installation, then use `/hooks` to review and trust
the Kingdom hooks. Later `kd update` runs refresh an existing plugin along with
the CLI and skill files.

See the dated [supported host integration matrix](docs/support-matrix.md) for
verified versions, evidence levels, and known Claude, Codex, and Cursor limits.

## Start with a ticket

Inside a Git repository, create a ticket and start work with its printed ID.

```bash
kd tk create "Make search resumable"
kd tk start <id>
kd tk find <id>
kd tk show
```

The first create initializes `.kd/` and installs missing agent skills.
Use `kd update` to refresh existing installations. Use the
absolute path from `kd tk find` to edit the ticket. Write the spec, decisions,
branch, important paths, test results and next step in ordinary Markdown.
Kingdom leaves interpretation of those notes to you and your agents.

```bash
kd status                  # active projects, progress, age and agents
kd status --json           # projects, tickets and session activity
kd tk ls                   # selected work, including open tickets
kd tk create --backlog "Explore a new ranking model"
kd tk ls --backlog
kd tk pull <id>            # select an idea for work
kd tk defer <id>           # put it back in the backlog
```

Create an epic with `kd tk create --type epic "Search"` and add children with
`kd tk create --parent <epic-id> "Index documents"`. Status groups active
children with their epic and counts closed children, including archived ones.
Use `kd tk show <id>` to read the full handoff.

## Working together

`kd tk start` records one ticket per session. Two Hands can work on the same
ticket. Switching focus leaves the first ticket in progress and the other
Hand's focus intact. Use `kd tk current --id` to see your focus. Where the
host supplies no identity, set a distinct `KD_CONTEXT` for each session.
Session age is a hint. Removing stale records with `kd status --prune-stale`
leaves the tickets intact.

`kd status` groups active tasks and subtasks under their nearest epic.
Progress counts each ticket in that group once, including completed work.
Use `kd tk show --all` for the Markdown of the tickets selected by `kd tk ls`.

New tickets live in the main checkout at `.kd/tickets/<id>.md`. The seven
hex characters are the full ID. An exact ID wins, otherwise a unique prefix
works. New repositories ignore tickets in Git by default. Remove `tickets/`
from `.kd/.gitignore` to track them. Tracked edits appear in the main
checkout, even when made from another worktree.

[Upgrading an existing repository](docs/upgrading.md) explains how to keep
earlier tickets and handle old worktree copies.

## Council

```bash
kd council chat
kd council ask "Where might this plan fail?"
kd council review --base main --ticket <id>
```

Review runs against the checkout you're in. Without `--ticket` it uses your
current ticket if available, otherwise the diff alone. Stage new files to
include them. See [configuration](docs/config.md) to choose members.

## Handoff

Keep the ticket body current as plans change. Use `kd tk log <id>` with
standard input for commands or multiline notes. Record verification before
closing the work.

## Ticket closure outcomes

`kd tk close <id>` records `resolution: completed` by default. The other terminal
resolutions are `wont-do`, `duplicate`, `superseded`, and `invalid`. Each requires
a non-empty `--reason`. `--duplicate-of <id>` and `--superseded-by <id>` record
their target ticket. Closing appends lifecycle history. Reopening clears active
closure fields without erasing that history.

Use `kd tk list --resolution <value>` to filter terminal outcomes.

## Development

Inside a Kingdom checkout, always use `uv run kd` for dogfooding. Bare `kd` may
resolve to a separately installed release instead of the working tree.

```bash
uv sync
uv run pytest --run-textual-integration
uv run ruff check .
uv run ruff format --check .
uv run pre-commit run ruff --all-files
uv run pre-commit run ruff-format --all-files
uv run kd status
```

## License

Apache-2.0 — see [LICENSE](LICENSE) for details.
