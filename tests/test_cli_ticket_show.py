"""Tests for kd tk show command."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from typer.testing import CliRunner

from kingdom.cli.ticket import ticket_app
from kingdom.state import branch_root
from kingdom.ticket import Ticket, write_ticket

runner = CliRunner()

BRANCH = "feature/ticket-test"


def create_ticket_in(directory: Path, ticket_id: str = "t001") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    ticket = Ticket(
        id=ticket_id,
        status="open",
        title="Test ticket",
        body="Body text",
        created=datetime.now(UTC),
    )
    path = directory / f"{ticket_id}.md"
    write_ticket(ticket, path)
    return path


class TestTicketShow:
    def test_show_outputs_raw_markdown_by_default(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket_path = create_ticket_in(tickets_dir, "sh01")

        result = runner.invoke(ticket_app, ["show", "sh01"])

        assert result.exit_code == 0, result.output
        assert result.output.startswith(ticket_path.read_text(encoding="utf-8").strip())
        assert result.output.rstrip().endswith(f"File: {ticket_path.resolve()}")
        assert "╭" not in result.output
        assert "│" not in result.output

    def test_show_raw_markdown_includes_frontmatter(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="ab12",
            status="open",
            title="Fix the bug",
            body="Details here",
            priority=1,
            type="bug",
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "ab12.md")

        result = runner.invoke(ticket_app, ["show", "ab12"])

        assert result.exit_code == 0
        assert result.output.startswith("---")
        assert 'id: "ab12"' in result.output
        assert "status: open" in result.output
        assert "priority: 1" in result.output
        assert "type: bug" in result.output
        assert "# Fix the bug" in result.output
        assert "Details here" in result.output

    def test_show_raw_markdown_ends_with_ticket_path(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket_path = create_ticket_in(tickets_dir, "path")

        result = runner.invoke(ticket_app, ["show", "path"])

        assert result.exit_code == 0
        assert result.output.rstrip().endswith(f"File: {ticket_path.resolve()}")

    def test_show_raw_marks_closed_dependencies_nonblocking(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="done", status="closed", title="Finished dependency", created=datetime.now(UTC)),
            tickets_dir / "done.md",
        )
        write_ticket(
            Ticket(id="next", status="open", title="Ready work", deps=["done"], created=datetime.now(UTC)),
            tickets_dir / "next.md",
        )

        result = runner.invoke(ticket_app, ["show", "next"])

        assert result.exit_code == 0, result.output
        assert "done (closed)" in result.output
        assert "Dependency gate: clear — not blocked; all dependencies are closed." in result.output

    def test_show_raw_identifies_only_unclosed_blockers(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="done", status="closed", title="Finished dependency", created=datetime.now(UTC)),
            tickets_dir / "done.md",
        )
        write_ticket(
            Ticket(id="open", status="open", title="Open dependency", created=datetime.now(UTC)),
            tickets_dir / "open.md",
        )
        write_ticket(
            Ticket(
                id="next",
                status="open",
                title="Blocked work",
                deps=["done", "open"],
                created=datetime.now(UTC),
            ),
            tickets_dir / "next.md",
        )

        result = runner.invoke(ticket_app, ["show", "next"])

        assert result.exit_code == 0, result.output
        assert "done (closed)" in result.output
        assert "open (open)" in result.output
        assert "Dependency gate: blocked by open (open)." in result.output

    def test_show_rich_structured_header(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="ab12",
            status="open",
            title="Fix the bug",
            body="Details here",
            priority=1,
            type="bug",
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "ab12.md")

        result = runner.invoke(ticket_app, ["show", "ab12", "--rich"])

        assert result.exit_code == 0
        assert "ab12" in result.output
        assert "open" in result.output
        assert "P1" in result.output
        assert "bug" in result.output
        assert "Fix the bug" in result.output
        # Should NOT contain raw YAML delimiters
        assert "---" not in result.output

    def test_show_rich_includes_structured_closure(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="done",
            status="closed",
            title="Closed with evidence",
            body="## Lifecycle\n\n- close event",
            created=datetime(2026, 1, 1, tzinfo=UTC),
            closed_at=datetime(2026, 1, 2, tzinfo=UTC),
            resolution="superseded",
            close_reason="Replaced by the new flow",
            superseded_by="next",
        )
        write_ticket(ticket, tickets_dir / "done.md")

        result = runner.invoke(ticket_app, ["show", "done", "--rich"])

        assert result.exit_code == 0, result.output
        assert "resolution" in result.output
        assert "superseded" in result.output
        assert "close reason" in result.output
        assert "Replaced by the new flow" in result.output
        assert "superseded by" in result.output
        assert "next" in result.output

    def test_show_json_includes_structured_closure(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="done",
            status="closed",
            title="Closed with evidence",
            body="## Lifecycle\n\n- close event",
            created=datetime(2026, 1, 1, tzinfo=UTC),
            closed_at=datetime(2026, 1, 2, tzinfo=UTC),
            resolution="duplicate",
            close_reason="Same as original",
            duplicate_of="original",
        )
        write_ticket(ticket, tickets_dir / "done.md")

        result = runner.invoke(ticket_app, ["show", "done", "--json"])

        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["resolution"] == "duplicate"
        assert data["close_reason"] == "Same as original"
        assert data["duplicate_of"] == "original"
        assert data["closed_at"] == "2026-01-02T00:00:00+00:00"
        assert data["body"] == "## Lifecycle\n\n- close event"

    def test_show_treats_stale_resolution_as_inactive_without_rewriting_markdown(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = tickets_dir / "stale.md"
        write_ticket(
            Ticket(
                id="stale",
                status="open",
                title="Still open",
                resolution="wont-do",
                close_reason="Stale reason",
                created=datetime.now(UTC),
            ),
            path,
        )

        json_result = runner.invoke(ticket_app, ["show", "stale", "--json"])
        rich_result = runner.invoke(ticket_app, ["show", "stale", "--rich"])
        raw_result = runner.invoke(ticket_app, ["show", "stale"])

        assert json_result.exit_code == 0, json_result.output
        assert json.loads(json_result.output)["resolution"] is None
        assert "resolution" not in rich_result.output
        assert "resolution: wont-do" in raw_result.output
        assert path.read_text() in raw_result.output

    def test_show_no_raw_frontmatter(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="cd34",
            status="in_progress",
            title="Add feature",
            body="## AC\n\n- [ ] Done",
            deps=["ab12"],
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "cd34.md")

        result = runner.invoke(ticket_app, ["show", "cd34", "--rich"])

        assert result.exit_code == 0
        assert "deps" in result.output  # structured deps display
        assert "ab12" in result.output

    def test_show_dep_status_inline(self, cli_project: Path) -> None:
        """Dep statuses should appear inline, e.g. 'deps  ab12 closed'."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        # Create the dep ticket (closed)
        dep_ticket = Ticket(
            id="ab12",
            status="closed",
            title="Dep ticket",
            body="",
            created=datetime.now(UTC),
        )
        write_ticket(dep_ticket, tickets_dir / "ab12.md")

        # Create a ticket that depends on ab12
        ticket = Ticket(
            id="cd34",
            status="open",
            title="Has dep",
            body="",
            deps=["ab12"],
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "cd34.md")

        result = runner.invoke(ticket_app, ["show", "cd34", "--rich"])

        assert result.exit_code == 0
        assert "deps" in result.output
        assert "ab12" in result.output
        assert "closed" in result.output
        assert "dependency gate" in result.output
        assert "clear" in result.output

    def test_show_dep_status_unknown_when_not_found(self, cli_project: Path) -> None:
        """When a dep ticket doesn't exist, status should show as 'unknown'."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        ticket = Ticket(
            id="ef56",
            status="open",
            title="Has missing dep",
            body="",
            deps=["zzzz"],
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "ef56.md")

        result = runner.invoke(ticket_app, ["show", "ef56", "--rich"])

        assert result.exit_code == 0
        assert "deps" in result.output
        assert "zzzz" in result.output
        assert "unknown" in result.output
        assert "dependency gate" in result.output
        assert "blocked by zzzz (unknown)" in result.output

    def test_show_dep_status_multiple_deps(self, cli_project: Path) -> None:
        """Multiple deps should each show their status."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        dep1 = Ticket(id="aa11", status="closed", title="Dep 1", body="", created=datetime.now(UTC))
        dep2 = Ticket(id="bb22", status="open", title="Dep 2", body="", created=datetime.now(UTC))
        write_ticket(dep1, tickets_dir / "aa11.md")
        write_ticket(dep2, tickets_dir / "bb22.md")

        ticket = Ticket(
            id="cc33",
            status="in_progress",
            title="Has two deps",
            body="",
            deps=["aa11", "bb22"],
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "cc33.md")

        result = runner.invoke(ticket_app, ["show", "cc33", "--rich"])

        assert result.exit_code == 0
        assert "aa11" in result.output
        assert "closed" in result.output
        assert "bb22" in result.output
        assert "open" in result.output

    def test_show_json_dep_status(self, cli_project: Path) -> None:
        """JSON output should include dep status as objects with id and status."""
        import json

        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        dep_ticket = Ticket(
            id="ab12",
            status="closed",
            title="Dep ticket",
            body="",
            created=datetime.now(UTC),
        )
        write_ticket(dep_ticket, tickets_dir / "ab12.md")

        ticket = Ticket(
            id="cd34",
            status="open",
            title="Has dep",
            body="",
            deps=["ab12"],
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "cd34.md")

        result = runner.invoke(ticket_app, ["show", "cd34", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert len(data["deps"]) == 1
        assert data["deps"][0]["id"] == "ab12"
        assert data["deps"][0]["status"] == "closed"
        assert data["dependency_gate"] == {"blocked": False, "blockers": []}

    def test_show_json_names_only_unclosed_dependencies_as_blockers(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="done", status="closed", title="Done", created=datetime.now(UTC)),
            tickets_dir / "done.md",
        )
        write_ticket(
            Ticket(id="open", status="open", title="Open", created=datetime.now(UTC)),
            tickets_dir / "open.md",
        )
        write_ticket(
            Ticket(
                id="next",
                status="open",
                title="Mixed deps",
                deps=["done", "open", "missing"],
                created=datetime.now(UTC),
            ),
            tickets_dir / "next.md",
        )

        result = runner.invoke(ticket_app, ["show", "next", "--json"])

        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["dependency_gate"] == {
            "blocked": True,
            "blockers": [
                {"id": "open", "status": "open"},
                {"id": "missing", "status": "unknown"},
            ],
        }

    def test_show_panel_layout_contains_metadata_grid(self, cli_project: Path) -> None:
        """Panel should contain a grid with status, priority, type, and created rows."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="ff99",
            status="open",
            title="Panel test",
            body="Some body text",
            priority=1,
            type="bug",
            created=datetime(2026, 1, 15, tzinfo=UTC),
        )
        write_ticket(ticket, tickets_dir / "ff99.md")

        result = runner.invoke(ticket_app, ["show", "ff99", "--rich"])

        assert result.exit_code == 0
        output = result.output
        # Panel border character
        assert "\u2500" in output or "\u256d" in output or "\u2502" in output
        # Metadata fields present as grid rows
        assert "status" in output
        assert "open" in output
        assert "priority" in output
        assert "P1" in output
        assert "type" in output
        assert "bug" in output
        assert "created" in output
        assert "2026-01-15" in output
        # Title in panel header
        assert "ff99" in output
        assert "Panel test" in output
        # Body content
        assert "Some body text" in output

    def test_show_panel_ignores_legacy_assignee(self, cli_project: Path) -> None:
        """Historical assignees are only metadata."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="ee88",
            status="in_progress",
            title="Assigned ticket",
            body="",
            assignee="hand",
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "ee88.md")

        result = runner.invoke(ticket_app, ["show", "ee88", "--rich"])

        assert result.exit_code == 0
        assert "assignee" not in result.output
        assert "assignee: hand" in runner.invoke(ticket_app, ["show", "ee88"]).output

    def test_show_panel_hides_assignee_when_absent(self, cli_project: Path) -> None:
        """Assignee row should not appear when ticket has no assignee."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="dd77",
            status="open",
            title="Unassigned ticket",
            body="",
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "dd77.md")

        result = runner.invoke(ticket_app, ["show", "dd77", "--rich"])

        assert result.exit_code == 0
        assert "assignee" not in result.output

    def test_show_panel_shows_links(self, cli_project: Path) -> None:
        """Links row should appear when ticket has links."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="cc66",
            status="open",
            title="Linked ticket",
            body="",
            links=["https://example.com/issue/1"],
            created=datetime.now(UTC),
        )
        write_ticket(ticket, tickets_dir / "cc66.md")

        result = runner.invoke(ticket_app, ["show", "cc66", "--rich"])

        assert result.exit_code == 0
        assert "links" in result.output
        assert "https://example.com/issue/1" in result.output

    def test_show_panel_subtitle_has_file_path(self, cli_project: Path) -> None:
        """Panel subtitle should show the relative file path."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(tickets_dir, "bb55")

        result = runner.invoke(ticket_app, ["show", "bb55", "--rich"])

        assert result.exit_code == 0
        assert "bb55.md" in result.output
        assert ".kd/" in result.output


class TestTicketShowRelationships:
    """Tests for show enriched view with Blockers/Blocking/Children/Linked."""

    def test_show_displays_blocking(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="aaaa", status="open", title="Blocker", body="", created=datetime.now(UTC)),
            tickets_dir / "aaaa.md",
        )
        write_ticket(
            Ticket(id="bbbb", status="open", title="Blocked", body="", deps=["aaaa"], created=datetime.now(UTC)),
            tickets_dir / "bbbb.md",
        )
        result = runner.invoke(ticket_app, ["show", "aaaa", "--rich"])
        assert result.exit_code == 0
        assert "Blocking" in result.output
        assert "bbbb" in result.output

    def test_show_displays_children(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="aaaa", status="open", title="Parent", body="", created=datetime.now(UTC)),
            tickets_dir / "aaaa.md",
        )
        write_ticket(
            Ticket(
                id="bbbb",
                status="open",
                title="Child",
                body="",
                parent="aaaa",
                created=datetime.now(UTC),
            ),
            tickets_dir / "bbbb.md",
        )
        result = runner.invoke(ticket_app, ["show", "aaaa", "--rich"])
        assert result.exit_code == 0
        assert "Children" in result.output
        assert "bbbb" in result.output


def test_show_all_reads_selected_and_historical_dependencies_once(cli_project: Path) -> None:
    from unittest.mock import patch

    from kingdom.ticket import read_ticket

    root = cli_project / ".kd"
    for tid, status in [
        ("first", "open"),
        ("second", "in_progress"),
        ("idea-123", "backlog"),
        ("finished-123", "closed"),
    ]:
        write_ticket(Ticket(id=tid, status=status, title=tid, deps=["past"]), root / f"tickets/{tid}.md")
    write_ticket(Ticket(id="past", status="closed", title="Archived"), root / "archive/backlog/tickets/past.md")
    for mode in ([], ["--json"], ["--rich"]):
        with patch("kingdom.ticket.read_ticket", wraps=read_ticket) as read:
            result = runner.invoke(ticket_app, ["show", "--all", *mode])
            assert result.exit_code == 0, result.output
            assert read.call_count == 5
        assert "first" in result.output and "second" in result.output
        assert "idea-123" not in result.output and "finished-123" not in result.output
        assert "past" in result.output and "closed" in result.output
