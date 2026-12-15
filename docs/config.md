# Configuration Reference

Kingdom is configured via `.kd/config.json`. All fields are optional — sensible
defaults are provided for zero-config operation.

## Minimal example

```json
{}
```

This gives you two agents (`claude` and `codex`), both on the council, with
default timeouts. Neither model is pinned: each provider CLI chooses its own
current default.

## Model selection policy

Kingdom keeps its built-in agents unpinned so zero-config projects follow the
provider CLIs and do not break when account access or model catalogs differ.
Set `model` only when a project intentionally needs a stable role or model.
Kingdom records the observed model when the provider exposes it, otherwise the
configured selection or `unknown`. Response frontmatter also records model and
effort source, backend, and the exact CLI version used. `kd doctor` validates
pinned Codex models and effort levels against the account-visible model catalog.

## Full example

```json
{
  "agents": {
    "claude": {
      "backend": "claude_code",
      "model": "opus",
      "effort": "high",
      "prompt": "You are a senior Python developer.",
      "prompts": {
        "council": "Focus on architecture.",
        "review": "Be thorough but concise."
      },
      "extra_flags": ["--max-turns", "10"]
    },
    "codex": {
      "backend": "codex",
      "model": "gpt-5.6-sol",
      "effort": "high"
    },
    "cursor": {
      "backend": "cursor"
    }
  },
  "prompts": {
    "council": "Default council system prompt for all agents.",
    "review": "Default review prompt."
  },
  "council": {
    "members": ["claude", "codex"],
    "review_members": ["claude", "codex"],
    "timeout": 600,
    "preamble": "You are advising on a Python CLI project.",
    "thinking_visibility": "auto",
    "writable": false,
    "ask": {
      "mode": "broadcast",
      "auto_messages": -1
    },
    "chat": {
      "mode": "natural",
      "auto_rounds": 1
    }
  }
}
```

Use separate `members` and `review_members` lists to choose reviewers.
Omit model names to use each provider's default.

## Top-level keys

| Key | Type | Description |
|---|---|---|
| `agents` | object | Agent definitions (keyed by name) |
| `prompts` | object | Default per-phase prompts for all agents |
| `council` | object | Council composition and behavior |

No other top-level keys are allowed.

## `agents.<name>`

Each agent is an object with:

| Key | Type | Required | Default | Description |
|---|---|---|---|---|
| `backend` | string | **yes** | — | Agent backend: `claude_code`, `codex`, or `cursor` |
| `model` | string | no | `""` | Model override; empty inherits the provider CLI selection |
| `prompt` | string | no | `""` | System prompt prepended to all queries |
| `prompts` | object | no | `{}` | Per-phase prompt overrides (see below) |
| `extra_flags` | list[string] | no | `[]` | Extra CLI flags passed to the backend |
| `effort` | string | no | `""` | Backend-aware effort override; empty inherits the provider default |

Built-in agents `claude` and `codex` are always present. You can override their
settings or add new agents by name.

Claude supports `low`, `medium`, `high`, `xhigh`, and `max`. Codex additionally
accepts `ultra`; the selected model must support the requested level. Cursor's
CLI does not expose a separate effort flag, so setting `effort` on a Cursor
backend is a validation error. `effort` is the only Kingdom configuration key
for this setting.

### `agents.<name>.prompts`

Per-phase prompt overrides for a specific agent. These take priority over the
global `prompts` section.

The supported phases are `council` and `review`.

## `prompts`

Default prompts applied to all agents when no per-agent override exists.

| Key | Type | Default | Description |
|---|---|---|---|
| `council` | string | `""` | System prompt for council queries |
| `review` | string | `""` | System prompt for code review |

## `council`

| Key | Type | Default | Description |
|---|---|---|---|
| `members` | list[string] | all agents | Agent names to include in the council |
| `review_members` | list[string] | `members` | Agent names used for automated reviews |
| `timeout` | integer | `600` | Query timeout in seconds (must be > 0) |
| `ask` | object | see below | One-shot council query settings |
| `chat` | object | see below | Interactive council chat settings |
| `preamble` | string | *(none)* | Text prepended to every council query (must be non-empty if specified) |
| `thinking_visibility` | string | `"auto"` | Show reasoning tokens: `auto`, `show`, or `hide` |
| `writable` | boolean | `false` | Allow council members to write files |

Council members must reference agents defined in the `agents` section.

`council.ask` accepts `mode` (`broadcast` or `sequential`) and `auto_messages`
(`-1` = automatic, `0` = disabled, or a positive count). `council.chat`
accepts `mode` (`natural`, `round_robin`, `manual`, or `broadcast`) and a
non-negative `auto_rounds` count.
