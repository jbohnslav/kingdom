"""Project storage, file locks and execution contexts."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def normalize_branch_name(branch: str) -> str:
    """Normalize a branch name for use as a directory name.

    Converts slashes to dashes, lowercases, removes non-ASCII characters,
    and collapses multiple dashes into single dashes.

    Examples:
        - 'feature/oauth-refresh' -> 'feature-oauth-refresh'
        - 'JRB/Fix-Bug' -> 'jrb-fix-bug'
        - 'my--branch' -> 'my-branch'
    """
    normalized = unicodedata.normalize("NFKD", branch)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    lowercased = ascii_only.lower()
    with_dashes = lowercased.replace("/", "-")
    cleaned = re.sub(r"[^a-z0-9-]", "-", with_dashes)
    no_double_dashes = re.sub(r"-+", "-", cleaned)
    result = no_double_dashes.strip("-")
    if not result:
        raise ValueError(f"Branch name normalizes to empty string: {branch!r}")
    return result


def branches_root(base: Path) -> Path:
    return state_root(base) / "branches"


def branch_root(base: Path, branch: str) -> Path:
    return branches_root(base) / normalize_branch_name(branch)


def backlog_root(base: Path) -> Path:
    return state_root(base) / "backlog"


def archive_root(base: Path) -> Path:
    return state_root(base) / "archive"


def state_root(base: Path) -> Path:
    return base / ".kd"


class ProjectRootNotFoundError(ValueError):
    """No Kingdom state could be discovered from the invocation context."""


def git_worktrees(directory: Path) -> Iterator[Path]:
    """Yield Git's main checkout first, preserving path bytes including newlines."""
    try:
        result = subprocess.run(
            ["git", "worktree", "list", "--porcelain", "-z"],
            cwd=directory,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"Cannot list Git worktrees: {exc}") from exc
    if result.returncode or not result.stdout.startswith(b"worktree "):
        raise ValueError("Cannot locate the main Git checkout. Set KD_BASE explicitly.")
    for record in result.stdout.split(b"\0"):
        if record.startswith(b"worktree "):
            yield Path(os.fsdecode(record.removeprefix(b"worktree ")))


def project_checkout(cwd: Path | None = None) -> Path:
    """Choose the main checkout even when a linked tree contains a copy of .kd."""
    explicit = os.environ.get("KD_BASE")
    if explicit:
        base = Path(explicit).resolve()
        if not state_root(base).is_dir():
            raise ValueError(f"KD_BASE={base} does not contain a .kd/ directory")
        return base

    here = (cwd or Path.cwd()).resolve()
    for directory in (here, *here.parents):
        marker = directory / ".git"
        if marker.is_file():
            return next(git_worktrees(directory)).resolve()
        if marker.is_dir():
            return directory
    # Non-Git fixtures and exported collections can still be read.
    for directory in (here, *here.parents):
        if state_root(directory).is_dir():
            return directory
    raise ProjectRootNotFoundError("No Kingdom project found. Run kd tk create inside a Git repository.")


def find_project_root(cwd: Path | None = None) -> Path:
    """Find initialized storage without creating files on reads."""
    base = project_checkout(cwd)
    if not state_root(base).is_dir():
        raise ProjectRootNotFoundError('No .kd/ directory found. Run kd tk create "Title" first.')
    return base


def runtime_root(base: Path) -> Path:
    return state_root(base) / "runtime"


def execution_context_root(base: Path) -> Path:
    return runtime_root(base) / "contexts"


def ticket_lifecycle_lock_path(base: Path) -> Path:
    return runtime_root(base) / ".ticket-assignment.lock"


@dataclass(frozen=True)
class ExecutionContext:
    context_id: str
    host: str
    role: str
    session_id: str
    parent_agent_id: str | None
    agent_type: str | None
    cwd: str
    last_seen: datetime
    source: str


TERMINAL_CONTEXT_ENV_VARS = (
    "KD_TERMINAL_ID",
    "TMUX_PANE",
    "STY",
    "WEZTERM_PANE",
    "TERM_SESSION_ID",
    "ITERM_SESSION_ID",
    "KITTY_WINDOW_ID",
    "WT_SESSION",
    "TTY",
    "SSH_TTY",
)

MAX_CONTEXT_IDENTIFIER_LENGTH = 256
DEFAULT_CONTEXT_STALE_AFTER = timedelta(hours=24)


def validate_context_identifier(name: str, value: str) -> str:
    identifier = value.strip()
    if not identifier:
        raise ValueError(f"{name} must not be empty")
    if len(identifier) > MAX_CONTEXT_IDENTIFIER_LENGTH:
        raise ValueError(f"{name} must be at most {MAX_CONTEXT_IDENTIFIER_LENGTH} characters")
    if any(character in identifier for character in ("\n", "\r", "\0")):
        raise ValueError(f"{name} must be a single-line identifier")
    return identifier


def normalize_context_host(host: str) -> str:
    normalized = re.sub(r"[^a-z0-9-]+", "-", host.strip().lower()).strip("-")
    if not normalized:
        raise ValueError("context host must contain a letter or number")
    return normalized


def compact_context_id(context_id: str, digest_length: int = 8) -> str:
    host, separator, digest = context_id.partition(":")
    if not separator or len(digest) <= digest_length or not re.fullmatch(r"[0-9a-f]+", digest):
        return context_id
    return f"{host}:{digest[:digest_length]}"


def terminal_fallback_identity() -> tuple[str, str] | None:
    for name in TERMINAL_CONTEXT_ENV_VARS:
        value = os.environ.get(name)
        if value:
            return name, validate_context_identifier(name, value)

    for fd in (0, 1, 2):
        try:
            return "TTY", validate_context_identifier("TTY", os.ttyname(fd))
        except OSError:
            pass
    return None


def codex_call_path(base: Path, call_id: str) -> Path:
    """Pair a Codex shell call with its hook without storing the command."""
    digest = hashlib.sha256(call_id.encode()).hexdigest()
    return runtime_root(base) / f"codex-call-{digest}.json"


def codex_call_agent(cwd: Path | None) -> str | None:
    """Only a matching native shell hook can identify an inherited child."""
    call_id = os.environ.get("CODEX_TOOL_CALL_ID")
    if not call_id:
        return None
    try:
        path = codex_call_path(project_checkout(cwd), call_id)
        return read_json(path)["agent_id"]
    except (FileNotFoundError, ProjectRootNotFoundError):
        return None


def resolve_execution_context(
    *,
    session_id: str | None = None,
    host: str | None = None,
    role: str | None = None,
    parent_agent_id: str | None = None,
    agent_type: str | None = None,
    cwd: Path | None = None,
    now: datetime | None = None,
    prefer_session_id: bool = False,
) -> ExecutionContext | None:
    explicit_context = os.environ.get("KD_CONTEXT")
    codex_thread = os.environ.get("CODEX_THREAD_ID")
    if not session_id and codex_thread and not explicit_context and (child := codex_call_agent(cwd)):
        stable_id = validate_context_identifier("agent_id", child)
        source = "hook"
        resolved_host = "codex"
        role = "subagent"
    elif session_id and prefer_session_id:
        stable_id = validate_context_identifier("session_id", session_id)
        source = "hook"
        resolved_host = host or os.environ.get("KD_HOST") or "hook"
    elif explicit_context:
        stable_id = validate_context_identifier("KD_CONTEXT", explicit_context)
        source = "KD_CONTEXT"
        resolved_host = host or os.environ.get("KD_HOST") or "kingdom"
    elif session_id:
        stable_id = validate_context_identifier("session_id", session_id)
        source = "hook"
        resolved_host = host or os.environ.get("KD_HOST") or "hook"
    elif codex_thread:
        stable_id = validate_context_identifier("CODEX_THREAD_ID", codex_thread)
        source = "CODEX_THREAD_ID"
        resolved_host = host or "codex"
    else:
        terminal_identity = terminal_fallback_identity()
        if terminal_identity is None:
            return None
        terminal_source, terminal_id = terminal_identity
        stable_id = f"{terminal_source}:{terminal_id}"
        source = terminal_source
        resolved_host = host or "terminal"

    normalized_host = normalize_context_host(resolved_host)
    resolved_role = normalize_context_host(
        role or os.environ.get("KD_ROLE") or ("subagent" if parent_agent_id else "agent")
    )
    digest = hashlib.sha256(f"{normalized_host}\0{stable_id}".encode()).hexdigest()[:16]
    validated_parent = (
        validate_context_identifier("parent_agent_id", parent_agent_id) if parent_agent_id is not None else None
    )
    return ExecutionContext(
        context_id=f"{normalized_host}:{digest}",
        host=normalized_host,
        role=resolved_role,
        session_id=stable_id,
        parent_agent_id=validated_parent,
        agent_type=normalize_context_host(agent_type) if agent_type else None,
        cwd=str((cwd or Path.cwd()).resolve()),
        last_seen=now or datetime.now(UTC),
        source=source,
    )


def execution_context_path(base: Path, context: ExecutionContext) -> Path:
    digest = context.context_id.split(":", 1)[-1]
    return execution_context_root(base) / f"{context.host}-{digest}.json"


def record_execution_ticket_context(
    base: Path,
    context: ExecutionContext,
    ticket_id: str,
    *,
    location: str = "project",
) -> None:
    path = execution_context_path(base, context)
    record = {
        "schema_version": 1,
        "context_id": context.context_id,
        "host": context.host,
        "role": context.role,
        "session_id": context.session_id,
        "parent_agent_id": context.parent_agent_id,
        "agent_type": context.agent_type,
        "cwd": context.cwd,
        "source": context.source,
        "ticket_id": ticket_id,
        "location": location,
        "last_seen": context.last_seen.isoformat(),
        "active": True,
    }

    def update(previous: dict[str, Any]) -> dict[str, Any]:
        # A shell changing focus doesn't repeat SubagentStart's provenance.
        if previous.get("parent_agent_id") and not context.parent_agent_id:
            for key in ("role", "parent_agent_id", "agent_type"):
                record[key] = previous.get(key)
        return record

    locked_json_update(path, update)


def finish_execution_context(
    base: Path,
    context: ExecutionContext,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    path = execution_context_path(base, context)
    if not path.exists():
        return None

    timestamp = (now or datetime.now(UTC)).isoformat()

    def finish(data: dict[str, Any]) -> dict[str, Any]:
        if data.get("context_id") != context.context_id:
            return data
        data["active"] = False
        data["completed_at"] = timestamp
        data["last_seen"] = timestamp
        return data

    return locked_json_update(path, finish)


def read_execution_ticket_context(base: Path, context: ExecutionContext) -> dict[str, Any] | None:
    try:
        data = read_json(execution_context_path(base, context))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    if data.get("context_id") != context.context_id:
        return None
    ticket_id = data.get("ticket_id")
    if not isinstance(ticket_id, str) or not ticket_id:
        return None
    return data


def refresh_execution_context_activity(
    base: Path,
    context: ExecutionContext,
    ticket_id: str,
    *,
    now: datetime | None = None,
) -> bool:
    """Refresh an active context only when it is still bound to *ticket_id*."""
    path = execution_context_path(base, context)
    if not path.exists():
        return False

    lock_path = path.parent / f".{path.name}.lock"
    with flock(lock_path):
        try:
            data = read_json(path)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return False
        if (
            data.get("context_id") != context.context_id
            or data.get("ticket_id") != ticket_id
            or data.get("active") is False
        ):
            return False
        data["last_seen"] = (now or datetime.now(UTC)).isoformat()
        write_json(path, data)
    return True


def clear_ticket_execution_contexts(
    base: Path,
    ticket_id: str,
    *,
    now: datetime | None = None,
) -> list[str]:
    contexts_root = execution_context_root(base)
    if not contexts_root.exists():
        return []

    timestamp = (now or datetime.now(UTC)).isoformat()
    cleared = []
    for path in sorted(contexts_root.glob("*.json")):
        lock_path = path.parent / f".{path.name}.lock"
        with flock(lock_path):
            try:
                data = read_json(path)
            except (FileNotFoundError, json.JSONDecodeError, OSError):
                continue
            if data.get("ticket_id") != ticket_id:
                continue
            data["ticket_id"] = None
            data["last_seen"] = timestamp
            data["unbound_at"] = timestamp
            write_json(path, data)
            context_id = data.get("context_id")
            if isinstance(context_id, str):
                cleared.append(context_id)
    return cleared


def parse_context_last_seen(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    return timestamp


def list_execution_contexts(
    base: Path,
    *,
    stale_after: timedelta = DEFAULT_CONTEXT_STALE_AFTER,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    contexts_root = execution_context_root(base)
    if not contexts_root.exists():
        return []

    current_time = now or datetime.now(UTC)
    records: list[tuple[datetime, dict[str, Any]]] = []
    for path in contexts_root.glob("*.json"):
        try:
            data = read_json(path)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            continue
        if not isinstance(data.get("context_id"), str) or not isinstance(data.get("host"), str):
            continue
        last_seen = parse_context_last_seen(data.get("last_seen"))
        if last_seen is None:
            continue
        record = dict(data)
        record["role"] = data.get("role") if isinstance(data.get("role"), str) else "agent"
        record["active"] = data.get("active") is not False
        record["stale"] = current_time - last_seen > stale_after
        records.append((last_seen, record))

    records.sort(key=lambda item: item[0], reverse=True)
    return [record for _, record in records]


def prune_stale_execution_contexts(
    base: Path,
    *,
    stale_after: timedelta = DEFAULT_CONTEXT_STALE_AFTER,
    now: datetime | None = None,
) -> list[str]:
    current_time = now or datetime.now(UTC)
    stale_contexts = [
        context
        for context in list_execution_contexts(base, stale_after=stale_after, now=current_time)
        if context["stale"]
    ]
    stale_ids = {context["context_id"] for context in stale_contexts}
    if not stale_ids:
        return []

    removed = []
    for path in execution_context_root(base).glob("*.json"):
        lock_path = path.parent / f".{path.name}.lock"
        with flock(lock_path):
            try:
                data = read_json(path)
            except (FileNotFoundError, json.JSONDecodeError, OSError):
                continue
            context_id = data.get("context_id")
            last_seen = parse_context_last_seen(data.get("last_seen"))
            if context_id not in stale_ids or last_seen is None or current_time - last_seen <= stale_after:
                continue
            path.unlink(missing_ok=True)
            removed.append(context_id)
    return sorted(removed)


def logs_root(base: Path) -> Path:
    return state_root(base) / "logs"


def sessions_root(base: Path) -> Path:
    return state_root(base) / "sessions"


def tickets_root(base: Path) -> Path:
    return state_root(base) / "tickets"


def threads_root(base: Path) -> Path:
    return state_root(base) / "threads"


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Missing JSON file: {path}")
    content = path.read_text(encoding="utf-8").strip()
    if not content:
        return {}
    return json.loads(content)


def write_json(path: Path, data: dict[str, Any]) -> None:
    """Atomically write *data* as JSON to *path*.

    Writes to a uniquely-named temporary file in the same directory, then
    renames into place so concurrent readers never see a partial write and
    concurrent writers don't clobber each other's temp files.
    """
    serialized = json.dumps(data, indent=2, sort_keys=True)
    # Build a unique temp name using pid + thread id to avoid collisions
    # without relying on tempfile.mkstemp (which uses os.open internally
    # and can break under test mocks that patch os.open).
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(f"{serialized}\n", encoding="utf-8")
    os.rename(tmp, path)


@contextmanager
def flock(lock_path: Path, *, timeout_seconds: float | None = None) -> Iterator[None]:
    """Hold an exclusive advisory lock, retrying if its file was removed while waiting."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_seconds if timeout_seconds is not None else None
    while True:
        with open(lock_path, "a+b") as fp:
            acquired = False
            try:
                if deadline is None:
                    fcntl.flock(fp.fileno(), fcntl.LOCK_EX)
                    acquired = True
                else:
                    while True:
                        try:
                            fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                            acquired = True
                            break
                        except BlockingIOError:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                raise TimeoutError(f"Timed out waiting for lock: {lock_path}") from None
                            time.sleep(min(0.05, remaining))
                # A move may unlink a source lock while holding it. A waiter
                # must then join the replacement lock, not use the old inode.
                try:
                    same_file = os.path.samestat(os.fstat(fp.fileno()), lock_path.stat())
                except FileNotFoundError:
                    same_file = False
                if same_file:
                    yield
                    return
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for lock: {lock_path}")
            finally:
                if acquired:
                    fcntl.flock(fp.fileno(), fcntl.LOCK_UN)


def locked_json_update(
    path: Path,
    updater: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """Atomic read-modify-write of a JSON file under an advisory file lock.

    Acquires an exclusive ``fcntl.flock`` on ``<path>.lock``, reads the current
    JSON (or ``{}`` if missing), passes it to *updater(data)*, and writes the
    result back via :func:`write_json`.  Returns the updated dict.
    """
    lock_path = path.parent / f".{path.name}.lock"
    with flock(lock_path):
        try:
            data = read_json(path)
        except FileNotFoundError:
            data = {}
        data = updater(data)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, data)
    return data


def ensure_base_layout(base: Path, create_gitignore: bool = True) -> dict[str, Path]:
    """Initialize the ticket store without changing an existing ignore policy."""
    root = state_root(base)
    tickets = tickets_root(base)
    tickets.mkdir(parents=True, exist_ok=True)
    if create_gitignore:
        try:
            with (root / ".gitignore").open("x", encoding="utf-8") as ignore:
                ignore.write(
                    "tickets/\nruntime/\nsessions/\nlogs/\nthreads/\n*.json\n*.json.lock\n.*.lock\n!config.json\n"
                )
        except FileExistsError:
            pass  # Existing repositories control their own Git policy.
    return {"state_root": root, "tickets_root": tickets}
