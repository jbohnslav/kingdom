"""Read-only project overview built from Markdown metadata and optional sessions."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from kingdom.state import DEFAULT_CONTEXT_STALE_AFTER, compact_context_id, list_execution_contexts
from kingdom.ticket import ACTIVE_STATUSES, Ticket, collect_tickets_by_location, ticket_statuses


def project_for(ticket: Ticket, unique: dict[str, Ticket]) -> Ticket:
    """Follow unambiguous parents to the nearest epic or top-level task."""
    current = ticket
    seen = set()
    while current.type != "epic" and current.parent in unique:
        if current.id in seen:
            return ticket
        seen.add(current.id)
        current = unique[current.parent]
    return current


def project_overview(base: Path, stale_after: timedelta = DEFAULT_CONTEXT_STALE_AFTER) -> dict:
    """Group active work by epic. A session may disappear without changing the project."""
    pairs = collect_tickets_by_location(base, include_archive=True)
    statuses = ticket_statuses(t for _, t in pairs)
    unique = {t.id: t for _, t in pairs if statuses[t.id] != "ambiguous"}
    projects = set()
    children = defaultdict(list)
    rows = {}
    by_location = {}
    for location, ticket in pairs:
        path = ticket.source_path
        if path is None:
            continue
        project = project_for(ticket, unique)
        if project is not ticket:
            children[project.source_path].append(path)
        active = ticket.status in ACTIVE_STATUSES
        if active:
            projects.add(project.source_path)
        row = {
            "id": ticket.id,
            "title": ticket.title,
            "status": ticket.status,
            "type": ticket.type,
            "parent": ticket.parent,
            "epic": project.id if project.type == "epic" else None,
            "project": project.id,
            "path": str(path),
            "location": location,
            "ambiguous": statuses[ticket.id] == "ambiguous",
            "ambiguous_parent": statuses.get(ticket.parent) == "ambiguous",
            "blocked_by": [dep for dep in ticket.deps if statuses.get(dep) != "closed"],
            "last_touched": datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
            "active": active,
        }
        rows[path] = row
        by_location[location, ticket.id] = row

    groups = []
    visible = set(projects)
    for path in projects:
        group = rows[path].copy()
        members = [rows[p] for p in children[path]]
        visible.update(children[path])
        group.update(
            children=[m["id"] for m in members],
            closed=sum(m["status"] == "closed" for m in members),
            total=len(members),
            last_touched=max(r["last_touched"] for r in [group, *members]),
        )
        groups.append(group)
    groups.sort(key=lambda g: (g["last_touched"], g["path"]), reverse=True)

    contexts = []
    for context in list_execution_contexts(base, stale_after=stale_after):
        tid, location = context.get("ticket_id"), context.get("location")
        if not context["active"] or not isinstance(tid, str):
            continue
        if isinstance(location, str) and location:
            row = by_location.get((location, tid))
        else:
            row = rows.get(unique[tid].source_path) if tid in unique else None
        if row and row["active"]:
            contexts.append(
                dict(
                    context,
                    location=row["location"],
                    ticket_title=row["title"],
                    ticket_status=row["status"],
                    epic=row["epic"],
                )
            )
    return {"projects": groups, "tickets": [row for path, row in rows.items() if path in visible], "contexts": contexts}


def file_age(timestamp: str) -> str:
    seconds = max(0, int((datetime.now(UTC) - datetime.fromisoformat(timestamp)).total_seconds()))
    for unit, label in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= unit:
            return f"{seconds // unit}{label} ago"
    return "just now"


def render_overview(data: dict) -> str:
    """Render the same overview for the CLI and Council chat."""
    count = len(data["projects"])
    if not count:
        return "No active projects. Use `kd tk ls` to see open work."
    lines = [f"{count} active project{'s' if count != 1 else ''}"]
    agents = defaultdict(list)
    for ctx in data["contexts"]:
        label = compact_context_id(ctx["context_id"])
        if ctx.get("source") == "KD_CONTEXT" and ctx.get("session_id"):
            label = f"{ctx['host']}:{ctx['session_id']}"
        if ctx["role"] != "agent":
            label += f" ({ctx['role']})"
        if ctx["stale"]:
            label += " (stale)"
        agents[ctx["location"], ctx["ticket_id"]].append(label)

    def line(row: dict) -> str:
        fields = [f"{row['id']}  {row['title']}", row["status"].replace("_", " ")]
        if row["ambiguous"]:
            fields.append(row["location"])
        if row["ambiguous_parent"]:
            fields.append(f"ambiguous parent {row['parent']}")
        if row.get("total"):
            fields.append(f"{row['closed']}/{row['total']} closed")
        if row["blocked_by"]:
            fields.append("blocked by " + ", ".join(row["blocked_by"]))
        fields.append(file_age(row["last_touched"]))
        fields.extend(agents[row["location"], row["id"]])
        return " · ".join(fields)

    children = defaultdict(list)
    for ticket in data["tickets"]:
        if ticket["active"] and ticket["project"] != ticket["id"]:
            children[ticket["project"]].append(ticket)
    for project in data["projects"]:
        lines.extend(["", line(project)])
        lines.extend("  " + line(child) for child in children[project["id"]])
    return "\n".join(lines)
