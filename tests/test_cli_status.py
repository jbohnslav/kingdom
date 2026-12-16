"""Status reads durable work and separately overlays session activity."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from kingdom.cli import app
from kingdom.state import (
    ensure_base_layout,
    record_execution_ticket_context,
    resolve_execution_context,
)
from kingdom.ticket import Ticket, write_ticket


def test_overview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    ensure_base_layout(tmp_path)
    root = tmp_path / ".kd"
    epic = Ticket(id="0000123", title="Index", type="epic", status="open")
    child = Ticket(id="aaaa", title="Rewrite", status="in_review", parent=epic.id, deps=["bbbb"])
    done = Ticket(id="old1", title="First", status="closed", parent=epic.id)
    write_ticket(epic, root / "tickets/0000123.md")
    write_ticket(done, root / "archive/backlog/tickets/old1.md")
    path = root / "branches/feature/tickets/aaaa.md"
    write_ticket(child, path)
    before = datetime.now(UTC) - timedelta(days=3)
    os.utime(path, (before.timestamp(), before.timestamp()))
    context = resolve_execution_context(host="codex", session_id="before", prefer_session_id=True, now=before)
    assert context
    record_execution_ticket_context(tmp_path, context, child.id, location="branch:feature")
    runner = CliRunner()
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 0, result.output
    for text in ("Index", "Rewrite", "1/2 closed", "3d ago", "stale", "blocked by bbbb"):
        assert text in result.output
    initial = json.loads(runner.invoke(app, ["status", "--json"]).output)
    assert initial["contexts"][0]["epic"] == epic.id
    assert initial["contexts"][0]["ticket_title"] == child.title
    assert initial["contexts"][0]["stale"]
    path.write_text(path.read_text() + "\n## A new heading\n\ns3://example/foo")
    os.utime(path, (before.timestamp(), before.timestamp()))
    assert json.loads(runner.invoke(app, ["status", "--json"]).output) == initial
    pruned = json.loads(runner.invoke(app, ["status", "--json", "--prune-stale"]).output)
    assert not pruned["contexts"]
    assert pruned["projects"] == initial["projects"]


def test_empty_project_has_no_readiness_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ensure_base_layout(tmp_path)
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert "kd tk ls" in runner.invoke(app, ["status"]).output
    assert runner.invoke(app, ["status", "--check"]).exit_code == 2
