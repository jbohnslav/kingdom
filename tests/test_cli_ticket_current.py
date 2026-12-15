"""Tests for the `kd tk current` command."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from legacy import ensure_branch_layout, set_current_run
from typer.testing import CliRunner

from kingdom.cli.ticket import ticket_app
from kingdom.state import branch_root
from kingdom.ticket import Ticket, write_ticket

runner = CliRunner()

BRANCH = "feature/ticket-test"


def setup_project(base: Path) -> None:
    ensure_branch_layout(base, BRANCH)
    set_current_run(base, BRANCH)


class TestTicketCurrent:
    def test_current_shows_resolved_dependency_gate(self) -> None:
        with runner.isolated_filesystem():
            base = Path.cwd()
            setup_project(base)
            tickets_dir = branch_root(base, BRANCH) / "tickets"
            write_ticket(
                Ticket(id="done", status="closed", title="Done", created=datetime.now(UTC)),
                tickets_dir / "done.md",
            )
            write_ticket(
                Ticket(
                    id="next",
                    status="open",
                    title="Ready next",
                    deps=["done"],
                    created=datetime.now(UTC),
                ),
                tickets_dir / "next.md",
            )

            with patch.dict(os.environ, {"KD_CONTEXT": "dependency-reader"}, clear=True):
                assert runner.invoke(ticket_app, ["start", "next"]).exit_code == 0
                result = runner.invoke(ticket_app, ["current"])

            assert result.exit_code == 0, result.output
            assert "done closed" in result.output
            assert "dependency gate:" in result.output
            assert "clear — not blocked; all dependencies are closed." in result.output

    def test_current_is_isolated_between_execution_contexts(self) -> None:
        with runner.isolated_filesystem():
            base = Path.cwd()
            setup_project(base)
            tickets_dir = branch_root(base, BRANCH) / "tickets"
            write_ticket(
                Ticket(id="one1", status="open", title="First", body="", created=datetime.now(UTC)),
                tickets_dir / "one1.md",
            )
            write_ticket(
                Ticket(id="two2", status="open", title="Second", body="", created=datetime.now(UTC)),
                tickets_dir / "two2.md",
            )

            with patch.dict(os.environ, {"KD_CONTEXT": "session-one"}, clear=True):
                assert runner.invoke(ticket_app, ["start", "one1"]).exit_code == 0
            with patch.dict(os.environ, {"KD_CONTEXT": "session-two"}, clear=True):
                assert runner.invoke(ticket_app, ["start", "two2"]).exit_code == 0

            with patch.dict(os.environ, {"KD_CONTEXT": "session-one"}, clear=True):
                first = runner.invoke(ticket_app, ["current", "--id"])
            with patch.dict(os.environ, {"KD_CONTEXT": "session-two"}, clear=True):
                second = runner.invoke(ticket_app, ["current", "--id"])

            assert first.output.strip() == "one1"
            assert second.output.strip() == "two2"

    def test_current_does_not_guess_for_unbound_context(self) -> None:
        with runner.isolated_filesystem():
            base = Path.cwd()
            setup_project(base)
            tickets_dir = branch_root(base, BRANCH) / "tickets"
            write_ticket(
                Ticket(
                    id="busy",
                    status="in_progress",
                    title="Someone else's",
                    body="",
                    assignee="codex:someone-else",
                    created=datetime.now(UTC),
                ),
                tickets_dir / "busy.md",
            )

            with patch.dict(os.environ, {"KD_CONTEXT": "unbound"}, clear=True):
                result = runner.invoke(ticket_app, ["current"])

            assert result.exit_code == 1
            assert "No current ticket for this session" in result.output
