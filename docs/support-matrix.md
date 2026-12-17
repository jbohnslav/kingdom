# Supported host integration matrix

Updated 2026-12-16 for Kingdom 2.0.0. **Live** means a real host exercised
the behavior. **Contract** means isolated CLI tests or recorded event
fixtures cover it. Version numbers identify the tools observed during
verification. They are not minimum requirements.

| Host | Setup and removal | Ticket focus and reminders | Compaction | Native subagents |
| --- | --- | --- | --- | --- |
| Claude Code 2.1.347 | **Contract.** `kd plugin enable` and `disable` preserve unrelated hooks and settings. | **Contract.** Sessions keep distinct ticket bindings. Stop can show an advisory notice. | **Contract.** Pre- and post-compaction requests target the bound ticket. | **Contract.** A child inherits the parent ticket and records a handoff on completion. |
| Codex CLI 0.178.0 | **Live.** Refreshed the personal marketplace plugin and reviewed all ten hooks. **Contract.** Uninstall preserves unrelated files and settings. | **Live.** Concurrent sessions retained separate focus. **Contract.** Stop can show an advisory notice. | **Contract.** Both compaction events target the bound ticket. | **Live.** Two concurrent children switched tickets independently and left separate handoffs in each of two runs. |
| Cursor Agent | **Limited.** `kd update` refreshes the skill in an existing Cursor home. Hook installation and removal are manual. | **Contract.** Stable conversation IDs isolate bindings. Shell commands may lack that context. Stop stays silent. | **Limited.** Only the pre-compaction checkpoint is available. | **Limited.** Creation records provenance but cannot inject ticket context. Stop lacks the child ID needed to distinguish concurrent completions. |

Claude Code was version-checked only. `cursor-agent` was unavailable.
The Claude and Codex Stop reminders are advisory and appear at most once
per turn when work was observed without a ticket update. Cursor's
`followup_message` would force another turn, so Kingdom does not send it.

## Codex verification

The live runs used the plugin and CLI from `c78a2ff` before the release
version bump. The first used native thread IDs. In the second, both child
probes passed the parent thread ID to their CLI commands. Neither set
`KD_CONTEXT`. In both runs, `kd status --json` showed three active
contexts, then only the parent on its original ticket. Each child left a
handoff on its own ticket. The temporary shell-call records were removed.

Review the refreshed hooks in `/hooks` in a fresh Codex session. If a host
provides neither a distinct thread ID nor a matching hook event, set a
distinct `KD_CONTEXT` for each session.

## Cursor capability boundary

Cursor support follows the limited-adapter result in
[Cursor hook capability](cursor-hooks.md), not Claude or Codex parity. The
[Cursor Hooks reference](https://cursor.com/docs/hooks) documents the stable
conversation and subagent identifiers used by the contract. The
[Cursor 3.11 changelog](https://cursor.com/changelog/side-chat) introduced the
broader lifecycle surface. Cloud agents also omit `sessionStart` and
`sessionEnd`, and may begin before repository hooks load.

## Deterministic evidence

`tests/fixtures/host_events.json` records content-free host payloads.
`tests/test_host_integration_matrix.py` checks the event sets against the
configured hooks, same-branch session isolation, reminders, compaction
and subagent handoffs. Run it with `uv run pytest tests/test_host_integration_matrix.py`.
