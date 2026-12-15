"""Advisory-locked Council sessions and per-Hand thread pointers."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from kingdom.state import (
    branch_root,
    locked_json_update,
    read_json,
    resolve_execution_context,
    runtime_root,
    sessions_root,
)


@dataclass
class AgentState:
    """Runtime state for a single agent."""

    name: str
    status: str = "idle"
    resume_id: str | None = None
    pid: int | None = None
    ticket: str | None = None
    thread: str | None = None
    agent_backend: str | None = None
    started_at: str | None = None
    last_activity: str | None = None


def session_path(base: Path, branch: str, agent_name: str) -> Path:
    root = sessions_root(base, branch)
    if not branch:
        root = root / council_context_name()
    return root / f"{agent_name}.json"


# ---------------------------------------------------------------------------
# CRUD operations
# ---------------------------------------------------------------------------


def agent_state_from_dict(data: dict[str, Any], name: str) -> AgentState:
    """Reconstruct AgentState from a persisted JSON dict, filling defaults for missing keys."""
    return AgentState(
        name=data.get("name", name),
        status=data.get("status", "idle"),
        resume_id=data.get("resume_id"),
        pid=data.get("pid"),
        ticket=data.get("ticket"),
        thread=data.get("thread"),
        agent_backend=data.get("agent_backend"),
        started_at=data.get("started_at"),
        last_activity=data.get("last_activity"),
    )


def agent_state_to_dict(state: AgentState) -> dict[str, Any]:
    """Serialize AgentState to a dict, dropping None values."""
    return {k: v for k, v in asdict(state).items() if v is not None}


def get_agent_state(base: Path, branch: str, agent_name: str) -> AgentState:
    """Read the current JSON agent state.

    Returns default idle state if no session file exists.
    """
    json_path = session_path(base, branch, agent_name)
    if not json_path.exists():
        return AgentState(name=agent_name)

    return agent_state_from_dict(read_json(json_path), agent_name)


def update_agent_state(base: Path, branch: str, agent_name: str, **fields: Any) -> AgentState:
    """Read-modify-write agent state under exclusive file lock.

    Concurrent callers won't interleave and lose updates.
    """
    dummy = AgentState(name=agent_name)
    for key in fields:
        if not hasattr(dummy, key):
            raise ValueError(f"Unknown AgentState field: {key}")

    json_path = session_path(base, branch, agent_name)

    def apply_fields(data: dict[str, Any]) -> dict[str, Any]:
        state = agent_state_from_dict(data, agent_name)
        for key, value in fields.items():
            setattr(state, key, value)
        state.name = agent_name
        return {**data, **agent_state_to_dict(state), **fields}

    data = locked_json_update(json_path, apply_fields)
    return agent_state_from_dict(data, agent_name)


def council_context_name() -> str:
    context = resolve_execution_context()
    return context.context_id if context else "default"


def thread_pointer(base: Path, branch: str) -> Path:
    """Keep each Hand's Council conversation independent."""

    if branch:
        return branch_root(base, branch) / "state.json"
    return runtime_root(base) / f"council-{council_context_name()}.json"


def get_current_thread(base: Path, branch: str) -> str | None:
    """Look up the current Council conversation."""
    state_path = thread_pointer(base, branch)
    try:
        data = read_json(state_path)
    except FileNotFoundError:
        return None
    return data.get("current_thread")


def set_current_thread(base: Path, branch: str, thread_id: str | None) -> None:
    """Remember the current thread for this Hand."""
    state_path = thread_pointer(base, branch)

    def apply_thread(data: dict[str, Any]) -> dict[str, Any]:
        if thread_id is None:
            data.pop("current_thread", None)
        else:
            data["current_thread"] = thread_id
        return data

    locked_json_update(state_path, apply_thread)
