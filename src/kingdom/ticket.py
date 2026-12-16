"""Ticket model for integrated ticket management.

This module provides the Ticket dataclass and functions for parsing,
serializing, reading, and writing ticket files. Ticket files use YAML
frontmatter followed by markdown content.

Example ticket file format:
    ---
    id: a1b2
    status: open
    deps: []
    links: []
    created: 2026-02-04T16:00:00Z
    type: task
    priority: 2
    assignee: Jim Robinson-Bohnslav
    ---
    # Ticket title

    Body content here.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path

from kingdom.parsing import parse_frontmatter, parse_iso_datetime, serialize_frontmatter
from kingdom.state import flock

ACTIVE_STATUSES = {"in_progress", "in_review", "blocked"}
STATUSES = {"backlog", "open", "closed", *ACTIVE_STATUSES}
TICKET_TYPES = {"task", "bug", "feature", "epic"}
# Terminal outcomes written by ``kd tk close --resolution``.
TICKET_RESOLUTIONS = ("completed", "wont-do", "duplicate", "superseded", "invalid")


@dataclass
class Ticket:
    """A ticket with YAML frontmatter metadata and markdown body."""

    id: str
    status: str  # backlog, open, in_progress, in_review, closed
    deps: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    created: datetime = field(default_factory=lambda: datetime.now(UTC))
    type: str = "task"  # task, bug, feature, epic
    priority: int = 2  # 0-3, 0 is highest
    assignee: str | None = None
    title: str = ""
    body: str = ""
    closed_at: datetime | None = None
    resolution: str | None = None
    close_reason: str | None = None
    # Stable execution-context ID that invoked close, when one was available.
    closed_context: str | None = None
    # Optional fields that may be present in some tickets
    tags: list[str] = field(default_factory=list)
    parent: str | None = None
    external_ref: str | None = None
    duplicate_of: str | None = None
    superseded_by: str | None = None
    extra: dict[str, str] = field(default_factory=dict)
    source_content: str | None = field(default=None, init=False, repr=False, compare=False)
    source_path: Path | None = field(default=None, init=False, repr=False, compare=False)


def clamp_priority(value: int | str | None) -> int:
    if value is None:
        return 2
    if isinstance(value, str):
        value = value.strip()
        if value.lower().startswith("p") and value[1:].isdigit():
            value = value[1:]
    try:
        p = int(value)
    except (ValueError, TypeError):
        raise ValueError(f"Invalid priority: {value!r} (expected 0-3 or p0-p3)") from None
    if p < 0 or p > 3:
        raise ValueError(f"Priority out of range: {p} (expected 0-3)")
    return p


def safe_clamp_priority(value: int | str | None) -> int:
    """Like clamp_priority but defaults to 2 on invalid input.

    Used when parsing existing ticket files where a bad priority
    shouldn't crash the system.
    """
    try:
        return clamp_priority(value)
    except ValueError:
        return 2


def generate_ticket_id(base: Path | None = None) -> str:
    """Allocate a seven-digit hexadecimal ID across new and historical files."""
    used = {path.stem.lower() for _, path in ticket_paths(base)} if base else set()
    for _ in range(100):
        ticket_id = secrets.token_hex(4)[:7]
        if ticket_id not in used:
            return ticket_id
    raise RuntimeError("Failed to generate a unique ticket ID after 100 attempts")


def coerce_to_str_list(value: str | int | list[str] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        items = [str(item) for item in value]
    else:
        items = [str(value)]
    return list(dict.fromkeys(items))


def parse_close_reason(content: str, value: object) -> str | None:
    """Decode JSON quoting only for the ticket ``close_reason`` field."""
    if not value:
        return None

    frontmatter = content.split("---", 2)[1]
    match = re.search(r"^close_reason:\s*(.*)$", frontmatter, flags=re.MULTILINE)
    if match is None or not match.group(1).startswith('"'):
        return str(value)

    try:
        decoded = json.loads(match.group(1))
    except json.JSONDecodeError:
        return str(value)
    return str(decoded)


def parse_ticket(content: str) -> Ticket:
    frontmatter_dict, body_content = parse_frontmatter(content)

    title = ""
    body_lines = body_content.split("\n")
    body_start = 0
    for i, line in enumerate(body_lines):
        if line.startswith("# "):
            title = line[2:].strip()
            body_start = i + 1
            break

    body = "\n".join(body_lines[body_start:]).strip()

    created_str = frontmatter_dict.get("created")
    if created_str and isinstance(created_str, str):
        created = parse_iso_datetime(created_str)
    else:
        created = datetime.now(UTC)

    closed_at_str = frontmatter_dict.get("closed_at")
    closed_at: datetime | None = None
    if closed_at_str and isinstance(closed_at_str, str):
        closed_at = parse_iso_datetime(closed_at_str)

    deps = coerce_to_str_list(frontmatter_dict.get("deps", []))
    links = coerce_to_str_list(frontmatter_dict.get("links", []))
    tags = coerce_to_str_list(frontmatter_dict.get("tags", []))

    ticket = Ticket(
        id=str(frontmatter_dict.get("id", "")),
        status=str(frontmatter_dict.get("status", "open")),
        deps=deps,
        links=links,
        created=created,
        type=str(frontmatter_dict.get("type", "task")),
        priority=safe_clamp_priority(frontmatter_dict.get("priority", 2)),
        assignee=str(frontmatter_dict.get("assignee")) if frontmatter_dict.get("assignee") else None,
        title=title,
        body=body,
        closed_at=closed_at,
        resolution=(str(frontmatter_dict.get("resolution")) if frontmatter_dict.get("resolution") else None),
        close_reason=parse_close_reason(content, frontmatter_dict.get("close_reason")),
        closed_context=(
            str(frontmatter_dict.get("closed_context")) if frontmatter_dict.get("closed_context") else None
        ),
        tags=tags,
        parent=str(frontmatter_dict.get("parent")) if frontmatter_dict.get("parent") else None,
        external_ref=(str(frontmatter_dict.get("external-ref")) if frontmatter_dict.get("external-ref") else None),
        duplicate_of=(str(frontmatter_dict.get("duplicate-of")) if frontmatter_dict.get("duplicate-of") else None),
        superseded_by=(str(frontmatter_dict.get("superseded-by")) if frontmatter_dict.get("superseded-by") else None),
    )
    known = {
        f.name.replace("_", "-") if f.name in {"duplicate_of", "superseded_by", "external_ref"} else f.name
        for f in fields(Ticket)
    }
    for line in content.split("---", 2)[1].splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() not in known:
            ticket.extra[key.strip()] = value.strip()
    ticket.source_content = content
    return ticket


def serialize_ticket(ticket: Ticket) -> str:
    created_str = ticket.created.strftime("%Y-%m-%dT%H:%M:%SZ")
    closed_str = ticket.closed_at.strftime("%Y-%m-%dT%H:%M:%SZ") if ticket.closed_at else None

    fm = serialize_frontmatter(
        [
            ("id", f'"{ticket.id}"'),
            ("status", ticket.status),
            ("deps", ticket.deps),
            ("links", ticket.links),
            ("created", created_str),
            ("type", ticket.type),
            ("priority", ticket.priority),
            ("closed_at", closed_str),
            ("resolution", ticket.resolution),
            ("close_reason", json.dumps(ticket.close_reason, ensure_ascii=False) if ticket.close_reason else None),
            ("closed_context", ticket.closed_context),
            ("assignee", ticket.assignee),
            ("external-ref", ticket.external_ref),
            ("parent", ticket.parent),
            ("tags", ticket.tags or None),
            ("duplicate-of", ticket.duplicate_of),
            ("superseded-by", ticket.superseded_by),
            *ticket.extra.items(),
        ]
    )

    lines = [fm, f"# {ticket.title}", ""]
    if ticket.body:
        lines.append(ticket.body)
        lines.append("")

    return "\n".join(lines)


def read_ticket(path: Path) -> Ticket:
    if not path.exists():
        raise FileNotFoundError(f"Ticket file not found: {path}")

    return parse_ticket_file(path, path.read_text(encoding="utf-8"))


def parse_ticket_file(path: Path, content: str) -> Ticket:
    """Interpret every on-disk snapshot with the same legacy backlog rules."""
    ticket = parse_ticket(content)
    ticket.source_path = path.resolve()
    # Older backlog files used open for ideas. Only an explicit pull/reopen selects them.
    if (
        path.parent.parts[-3:] == (".kd", "backlog", "tickets")
        and ticket.status == "open"
        and "selected" not in ticket.extra
    ):
        ticket.status = "backlog"
    return ticket


def ticket_lock_path(path: Path) -> Path:
    return path.parent / f".{path.name}.lock"


def split_markdown_body(body: str) -> tuple[str, list[tuple[str, int]], dict[tuple[str, int], str]]:
    """Split a ticket body into its preamble and second-level sections."""
    preamble: list[str] = []
    section_lines: list[str] = []
    section_order: list[tuple[str, int]] = []
    sections: dict[tuple[str, int], str] = {}
    section_key: tuple[str, int] | None = None
    heading_counts: dict[str, int] = {}

    for line in body.splitlines():
        if line.startswith("## "):
            if section_key is not None:
                sections[section_key] = "\n".join(section_lines).strip()
            heading = line[3:].strip()
            occurrence = heading_counts.get(heading, 0)
            heading_counts[heading] = occurrence + 1
            section_key = (heading, occurrence)
            section_order.append(section_key)
            section_lines = []
        elif section_key is None:
            preamble.append(line)
        else:
            section_lines.append(line)

    if section_key is not None:
        sections[section_key] = "\n".join(section_lines).strip()
    return "\n".join(preamble).strip(), section_order, sections


def merge_ticket_body(original: str, proposed: str, current: str) -> str:
    """Three-way merge a body at Markdown section boundaries.

    A section changed by the proposed (last locked) writer wins even when the
    current writer changed that same section. Sections the proposed writer did
    not change retain the current value, including concurrent Worklog appends.
    """
    missing = object()
    original_preamble, _original_order, original_sections = split_markdown_body(original)
    proposed_preamble, proposed_order, proposed_sections = split_markdown_body(proposed)
    current_preamble, current_order, current_sections = split_markdown_body(current)

    preamble = proposed_preamble if proposed_preamble != original_preamble else current_preamble
    keys = [*proposed_order, *(key for key in current_order if key not in proposed_order)]
    selected_sections: list[tuple[tuple[str, int], str]] = []
    for key in keys:
        original_value = original_sections.get(key, missing)
        proposed_value = proposed_sections.get(key, missing)
        current_value = current_sections.get(key, missing)
        selected = proposed_value if proposed_value != original_value else current_value
        if selected is not missing:
            selected_sections.append((key, str(selected)))

    parts = [preamble] if preamble else []
    for (heading, _occurrence), content in selected_sections:
        section = f"## {heading}"
        if content:
            section = f"{section}\n\n{content}"
        parts.append(section)
    return "\n\n".join(parts)


def merge_ticket_update(ticket: Ticket, path: Path) -> Ticket:
    """Merge fields untouched by a stale caller from the current file.

    A caller's change wins when both writers changed the same field. Concurrent
    changes to fields left at their read-snapshot value are preserved. Ticket
    bodies use the same rule per second-level Markdown section.
    """
    if ticket.source_content is None or ticket.source_path != path.resolve():
        return ticket
    if not path.exists():
        raise FileNotFoundError(f"Ticket moved or deleted since it was read: {path}")

    current_content = path.read_text(encoding="utf-8")
    if current_content == ticket.source_content:
        return ticket

    original = parse_ticket_file(path, ticket.source_content)
    current = parse_ticket_file(path, current_content)
    values = {}
    for ticket_field in fields(Ticket):
        name = ticket_field.name
        if name in {"source_content", "source_path"}:
            continue
        proposed_value = getattr(ticket, name)
        original_value = getattr(original, name)
        current_value = getattr(current, name)
        if name == "body" and proposed_value != original_value and current_value != original_value:
            values[name] = merge_ticket_body(original_value, proposed_value, current_value)
        else:
            values[name] = proposed_value if proposed_value != original_value else current_value
    return Ticket(**values)


def update_ticket_snapshot(ticket: Ticket, written: Ticket, path: Path, content: str) -> None:
    for ticket_field in fields(Ticket):
        name = ticket_field.name
        if name in {"source_content", "source_path"}:
            continue
        setattr(ticket, name, getattr(written, name))
    ticket.source_content = content
    ticket.source_path = path.resolve()


def write_ticket(ticket: Ticket, path: Path) -> None:
    with flock(ticket_lock_path(path)):
        written = merge_ticket_update(ticket, path)
        if path.parent.parts[-3:] == (".kd", "backlog", "tickets") and written.status == "open" and path.exists():
            written.extra["selected"] = "true"
        content = serialize_ticket(written)
        atomic_write_ticket_content(path, content)
        update_ticket_snapshot(ticket, written, path, content)


def atomic_write_ticket_content(path: Path, content: str) -> None:
    """Replace a ticket atomically while the caller holds its mutation lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_text(content, encoding="utf-8")
        if path.exists():
            temporary.chmod(path.stat().st_mode)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def list_tickets(directory: Path) -> list[Ticket]:
    if not directory.exists():
        return []

    tickets: list[Ticket] = []
    for ticket_file in directory.glob("*.md"):
        try:
            ticket = read_ticket(ticket_file)
            tickets.append(ticket)
        except (ValueError, FileNotFoundError):
            continue

    tickets.sort(key=lambda t: (t.priority, t.created))
    return tickets


def ticket_paths(base: Path, *, include_archive: bool = True) -> Iterator[tuple[str, Path]]:
    """One inventory, including legacy directories in the main checkout only."""
    root = base / ".kd"
    for path in sorted((root / "tickets").glob("*.md")):
        yield "project", path
    for path in sorted((root / "branches").glob("*/tickets/*.md")):
        yield f"branch:{path.parent.parent.name}", path
    for path in sorted((root / "backlog/tickets").glob("*.md")):
        yield "backlog", path
    if include_archive:
        for path in sorted((root / "archive").glob("*/tickets/*.md")):
            yield f"archive:{path.parent.parent.name}", path


def collect_all_tickets(base: Path, *, include_archive: bool = False) -> list[Ticket]:
    return [ticket for _, ticket in collect_tickets_by_location(base, include_archive=include_archive)]


def ticket_statuses(tickets: Iterable[Ticket]) -> dict[str, str]:
    """Ambiguous legacy references cannot satisfy a dependency."""
    result = {}
    for ticket in tickets:
        result[ticket.id] = "ambiguous" if ticket.id in result else ticket.status
    return result


def collect_ticket_statuses(base: Path) -> dict[str, str]:
    return ticket_statuses(collect_all_tickets(base, include_archive=True))


def resolve_ticket_dependencies(
    base: Path,
    ticket: Ticket,
    status_by_id: dict[str, str] | None = None,
) -> list[tuple[str, str]]:
    """Resolve a ticket's dependency IDs to the statuses used by readiness gates."""
    if not ticket.deps:
        return []
    statuses = status_by_id if status_by_id is not None else collect_ticket_statuses(base)
    return [(dep_id, statuses.get(dep_id, "unknown")) for dep_id in ticket.deps]


def blocking_dependencies(dependencies: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Return dependencies whose resolved status still blocks work."""
    return [(dep_id, status) for dep_id, status in dependencies if status != "closed"]


def find_newly_unblocked(closed_ticket_id: str, base: Path) -> list[Ticket]:
    """Find tickets that become unblocked when a ticket is closed.

    A ticket is "newly unblocked" if:
    - It has the closed ticket as a dependency
    - It is not itself closed
    - All of its dependencies are now closed

    Args:
        closed_ticket_id: ID of the ticket that was just closed.
        base: Project root directory.

    Returns:
        List of tickets that are now unblocked.
    """
    all_tickets = collect_all_tickets(base)

    status_by_id = collect_ticket_statuses(base)
    status_by_id[closed_ticket_id] = "closed"

    newly_unblocked = []
    for ticket in all_tickets:
        if ticket.status == "closed":
            continue
        if closed_ticket_id not in ticket.deps:
            continue
        all_deps_closed = all(status_by_id.get(dep, "unknown") == "closed" for dep in ticket.deps)
        if all_deps_closed:
            newly_unblocked.append(ticket)

    return newly_unblocked


@dataclass(frozen=True)
class TicketMatch:
    """A ticket and its file location returned by find_ticket."""

    ticket: Ticket
    path: Path
    location: str


class AmbiguousTicketMatch(Exception):
    """Raised when a partial ID matches multiple tickets."""

    def __init__(self, partial_id: str, matches: list[TicketMatch]) -> None:
        self.partial_id = partial_id
        self.matches = matches
        candidates = "\n".join(
            f"  {match.ticket.id} — {match.location} — {match.ticket.title}\n    {match.path}" for match in matches
        )
        super().__init__(f"ID '{partial_id}' matches multiple tickets:\n{candidates}")


def find_ticket(base: Path, partial_id: str) -> TicketMatch | None:
    """Prefer an exact ID, otherwise require a unique prefix."""
    query = partial_id.lower()
    if not query:
        return None
    candidates = [(loc, path) for loc, path in ticket_paths(base) if path.stem.lower().startswith(query)]
    exact = [(loc, path) for loc, path in candidates if path.stem.lower() == query]
    matches = [TicketMatch(read_ticket(path), path, loc) for loc, path in exact or candidates]
    if len(matches) > 1:
        raise AmbiguousTicketMatch(partial_id, matches)
    return matches[0] if matches else None


def bound_ticket_path(base: Path, binding: dict) -> tuple[str, Path] | None:
    """Resolve a stored ID exactly, including its location when one was recorded."""
    tid = binding.get("ticket_id")
    location = binding.get("location")
    if not isinstance(tid, str) or not tid:
        return None
    paths = [(loc, path) for loc, path in ticket_paths(base) if path.stem == tid and (not location or loc == location)]
    return paths[0] if len(paths) == 1 else None


def bound_ticket(base: Path, binding: dict | None) -> TicketMatch | None:
    """Never substitute a different ticket for a missing or inactive focus."""
    result = bound_ticket_path(base, binding) if binding else None
    if not result:
        return None
    loc, path = result
    ticket = read_ticket(path)
    if ticket.id != path.stem or ticket.status not in ACTIVE_STATUSES:
        return None
    return TicketMatch(ticket, path, loc)


def delete_ticket(ticket_path: Path) -> None:
    """Delete a ticket while participating in its mutation lock."""
    with flock(ticket_lock_path(ticket_path)):
        if not ticket_path.exists():
            raise FileNotFoundError(f"Ticket file not found: {ticket_path}")
        ticket_path.unlink()


def insert_markdown_section_entry(content: str, section: str, entry: str) -> str:
    """Append an entry to a second-level Markdown section, creating it if needed."""
    heading = f"## {section}"
    lines = content.split("\n")

    section_index = None
    for index, line in enumerate(lines):
        if line.strip() == heading:
            section_index = index
            break

    if section_index is not None:
        insert_index = len(lines)
        for index in range(section_index + 1, len(lines)):
            if lines[index].startswith("## "):
                insert_index = index
                break

        while insert_index > section_index + 1 and lines[insert_index - 1].strip() == "":
            insert_index -= 1

        lines.insert(insert_index, entry)
        if insert_index + 1 < len(lines) and lines[insert_index + 1].strip() != "":
            lines.insert(insert_index + 1, "")
    else:
        while lines and lines[-1].strip() == "":
            lines.pop()
        lines.extend(["", heading, "", entry])

    if lines and lines[-1] != "":
        lines.append("")

    return "\n".join(lines)


def insert_worklog_entry(content: str, entry: str) -> str:
    """Insert an entry into the ``## Worklog`` section of ticket markdown.

    Pure string transform — finds the ``## Worklog`` heading, inserts the entry
    at the end of that section (before the next ``## `` heading or EOF), and
    returns the new content.  Creates the section if it doesn't exist.
    """
    return insert_markdown_section_entry(content, "Worklog", entry)


def effective_resolution(ticket: Ticket) -> str | None:
    """Return the active resolution, from explicit metadata."""
    if ticket.status != "closed":
        return None
    return ticket.resolution


def effective_close_reason(ticket: Ticket) -> str | None:
    """Return the active reason, from explicit metadata."""
    if ticket.status != "closed":
        return None
    if ticket.close_reason and ticket.close_reason.strip():
        return ticket.close_reason.strip()
    return None


def validate_terminal_evidence(ticket: Ticket) -> list[str]:
    """Return validation errors for a ticket's active terminal evidence."""
    if ticket.status != "closed":
        return [f"status is {ticket.status}, expected closed"]

    resolution = effective_resolution(ticket)
    if resolution not in TICKET_RESOLUTIONS:
        return [f"unknown resolution '{resolution}'"]

    errors = []
    if resolution != "completed" and effective_close_reason(ticket) is None:
        errors.append(f"resolution {resolution} requires close_reason")

    if resolution == "duplicate":
        if not ticket.duplicate_of:
            errors.append("resolution duplicate requires duplicate-of")
        if ticket.superseded_by:
            errors.append("resolution duplicate cannot also set superseded-by")
    elif resolution == "superseded":
        if not ticket.superseded_by:
            errors.append("resolution superseded requires superseded-by")
        if ticket.duplicate_of:
            errors.append("resolution superseded cannot also set duplicate-of")
    elif ticket.duplicate_of or ticket.superseded_by:
        errors.append(f"resolution {resolution} cannot use duplicate-of or superseded-by")

    return errors


def append_worklog_entry(
    path: Path,
    message: str,
    timestamp: datetime | None = None,
    timestamp_text: str | None = None,
    author: str | None = None,
) -> str:
    """Append to the ticket's ``## Worklog`` section (created if missing).

    Thin I/O wrapper around :func:`insert_worklog_entry`.
    """
    if not path.exists():
        raise FileNotFoundError(f"Ticket file not found: {path}")

    if timestamp is None:
        timestamp = datetime.now(UTC)

    if timestamp_text is None:
        local_ts = timestamp.astimezone()
        timestamp_text = f"[{local_ts.strftime('%Y-%m-%d %H:%M')}]"

    # Indent continuation lines so multiline entries render as grouped bullets
    lines = message.split("\n")
    first = lines[0]
    rest = [f"  {line}" for line in lines[1:]]
    formatted = "\n".join([first, *rest])
    author_tag = f" [{author}]" if author else ""
    entry = f"- {timestamp_text}{author_tag} — {formatted}"

    with flock(ticket_lock_path(path)):
        content = path.read_text(encoding="utf-8")
        new_content = insert_worklog_entry(content, entry)
        atomic_write_ticket_content(path, new_content)
    return entry


# ---------------------------------------------------------------------------
# Pure filtering functions (no I/O, no CLI deps)
# ---------------------------------------------------------------------------


def filter_tickets_by_status(
    tickets: list[Ticket],
    status: str | None,
    include_closed: bool,
) -> list[Ticket]:
    """Filter tickets by explicit status or exclude closed tickets."""
    if status is not None:
        return [ticket for ticket in tickets if ticket.status == status]
    if not include_closed:
        return [ticket for ticket in tickets if ticket.status != "closed"]
    return tickets


def filter_tickets(
    tickets: list[Ticket],
    *,
    assignee: str | None = None,
    tag: str | None = None,
    priority: int | None = None,
) -> list[Ticket]:
    """Filter tickets by assignee, tag, and/or priority."""
    result = tickets
    if assignee:
        result = [t for t in result if t.assignee == assignee]
    if tag:
        result = [t for t in result if tag in t.tags]
    if priority is not None:
        result = [t for t in result if t.priority == priority]
    return result


def filter_tickets_by_deps(
    tickets: list[Ticket],
    status_by_id: dict[str, str],
    *,
    ready: bool = False,
    blocked: bool = False,
) -> list[Ticket]:
    """Filter tickets by dependency status (ready or blocked).

    - ready: tickets with no open deps and status is open (startable, not already started)
    - blocked: tickets with at least one open dep
    """
    if not ready and not blocked:
        return tickets
    result = []
    for t in tickets:
        if t.status == "closed":
            continue
        has_open_dep = any(status_by_id.get(d, "unknown") != "closed" for d in t.deps)
        if (ready and not has_open_dep and t.status == "open") or (blocked and has_open_dep):
            result.append(t)
    return result


def collect_tickets_by_location(
    base: Path,
    *,
    include_archive: bool = False,
) -> list[tuple[str, Ticket]]:
    """Return every readable ticket with its location, preserving duplicate IDs."""
    pairs = []
    for location, path in ticket_paths(base, include_archive=include_archive):
        try:
            ticket = read_ticket(path)
        except (FileNotFoundError, ValueError):
            continue  # doctor reports malformed files
        pairs.append((location, ticket))
    return sorted(pairs, key=lambda pair: (pair[1].priority, pair[1].created))
