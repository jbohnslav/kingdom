"""Tests for ticket lifecycle commands."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from kingdom.cli.ticket import ticket_app
from kingdom.state import (
    archive_root,
    backlog_root,
    branch_root,
    read_execution_ticket_context,
    resolve_execution_context,
)
from kingdom.ticket import Ticket, find_ticket, read_ticket, write_ticket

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


class TestTicketCreate:
    def test_create_echoes_id_and_title(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "My new ticket"])

        assert result.exit_code == 0, result.output
        output = result.output.strip()
        assert output.startswith("Created ")
        assert "My new ticket" in output

    def test_create_backlog_echoes_id_and_title(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "Backlog ticket", "--backlog"])

        assert result.exit_code == 0, result.output
        output = result.output.strip()
        assert output.startswith("Created ")
        assert "(backlog)" in output
        assert "Backlog ticket" in output

    def test_create_non_backlog_omits_backlog_label(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "Branch ticket"])

        assert result.exit_code == 0, result.output
        output = result.output.strip()
        assert output.startswith("Created ")
        assert "(backlog)" not in output

    def test_create_accepts_description_and_type_flags(self, cli_project: Path) -> None:
        result = runner.invoke(
            ticket_app,
            ["create", "Typed ticket", "-d", "Body from flag", "--type", "bug"],
        )

        assert result.exit_code == 0, result.output
        # Extract ticket ID from "Created <id>: <title>"
        ticket_id = result.output.strip().split(":")[0].replace("Created ", "")
        found = find_ticket(cli_project, ticket_id)
        assert found is not None
        created_ticket = found.ticket
        assert created_ticket.body == "Body from flag\n\n## Acceptance Criteria\n\n- [ ]"
        assert created_ticket.type == "bug"

    def test_create_accepts_title_and_body_flags(self, cli_project: Path) -> None:
        result = runner.invoke(
            ticket_app,
            ["create", "--title", "Flag title", "--body", "Body from body flag"],
        )

        assert result.exit_code == 0, result.output
        ticket_id = result.output.strip().split(":")[0].replace("Created ", "")
        found = find_ticket(cli_project, ticket_id)
        assert found is not None
        created_ticket = found.ticket
        assert created_ticket.title == "Flag title"
        assert created_ticket.body == "Body from body flag\n\n## Acceptance Criteria\n\n- [ ]"

    def test_create_accepts_short_title_and_body_flags(self, cli_project: Path) -> None:
        result = runner.invoke(
            ticket_app,
            ["create", "-t", "Short flag title", "-b", "Body from short flag"],
        )

        assert result.exit_code == 0, result.output
        ticket_id = result.output.strip().split(":")[0].replace("Created ", "")
        found = find_ticket(cli_project, ticket_id)
        assert found is not None
        created_ticket = found.ticket
        assert created_ticket.title == "Short flag title"
        assert created_ticket.body == "Body from short flag\n\n## Acceptance Criteria\n\n- [ ]"

    def test_create_accepts_long_type_flag(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "Typed ticket", "--type", "feature"])

        assert result.exit_code == 0, result.output
        ticket_id = result.output.strip().split(":")[0].replace("Created ", "")
        found = find_ticket(cli_project, ticket_id)
        assert found is not None
        created_ticket = found.ticket
        assert created_ticket.type == "feature"

    @pytest.mark.parametrize("title_flag", ["-t", "--title"])
    def test_create_rejects_duplicate_title_sources(self, cli_project: Path, title_flag: str) -> None:
        result = runner.invoke(ticket_app, ["create", "Positional title", title_flag, "Flag title"])

        assert result.exit_code == 1
        assert "either positionally or with --title" in result.output

    def test_create_rejects_duplicate_body_sources(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "Body conflict", "-d", "Description", "-b", "Body"])

        assert result.exit_code == 1
        assert "either --description or --body" in result.output

    def test_create_out_of_range_priority_rejects(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "Bad priority", "-p", "5"])
        assert result.exit_code == 1
        assert "out of range" in result.output.lower() or "invalid priority" in result.output.lower()

    def test_create_with_p_prefix_priority(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "P-prefix test", "-p", "p1"])
        assert result.exit_code == 0

        output = result.output.strip()
        ticket_id = output.split(":")[0].replace("Created ", "")
        found = find_ticket(cli_project, ticket_id)
        assert found is not None
        created_ticket = found.ticket
        assert created_ticket.priority == 1

    def test_create_no_trailing_whitespace(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "Whitespace check"])

        assert result.exit_code == 0
        ticket_id = result.output.strip().split(":")[0].replace("Created ", "")
        found = find_ticket(cli_project, ticket_id)
        assert found is not None
        ticket_path = found.path
        content = ticket_path.read_text()
        for i, line in enumerate(content.splitlines(), 1):
            assert line == line.rstrip(), f"Line {i} has trailing whitespace: {line!r}"

    def test_create_prints_file_path(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "Path ticket"])

        assert result.exit_code == 0, result.output
        lines = result.output.strip().splitlines()
        assert len(lines) == 2
        # First line is the "Created <id>: <title>" message
        assert lines[0].startswith("Created ")
        # Second line is the file path
        assert lines[1].endswith(".md")
        assert Path(lines[1]).exists()

    def test_create_backlog_prints_file_path(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "Backlog path ticket", "--backlog"])

        assert result.exit_code == 0, result.output
        lines = result.output.strip().splitlines()
        assert len(lines) == 2
        assert lines[1].endswith(".md")
        assert Path(lines[1]).parent == cli_project / ".kd/tickets"
        assert Path(lines[1]).exists()


class TestTicketCreateOptions:
    """Tests for new create options: --parent, --tags."""

    def test_create_with_parent(self, cli_project: Path) -> None:
        tickets_dir = cli_project / ".kd/tickets"
        write_ticket(
            Ticket(id="aaaa", status="open", title="Parent", body="", created=datetime.now(UTC)),
            tickets_dir / "aaaa.md",
        )
        result = runner.invoke(ticket_app, ["create", "Child ticket", "--parent", "aaaa"])
        assert result.exit_code == 0

        # Find the created ticket
        created_files = [f for f in tickets_dir.glob("*.md") if f.stem != "aaaa"]
        assert len(created_files) == 1
        child = read_ticket(created_files[0])
        assert child.parent == "aaaa"

    def test_create_with_tags(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["create", "Tagged ticket", "--tags", "frontend,polish"])
        assert result.exit_code == 0

        tickets_dir = cli_project / ".kd/tickets"
        created_files = list(tickets_dir.glob("*.md"))
        assert len(created_files) == 1
        ticket = read_ticket(created_files[0])
        assert "frontend" in ticket.tags
        assert "polish" in ticket.tags

    def test_create_with_ac_flags(self, cli_project: Path) -> None:
        result = runner.invoke(
            ticket_app,
            ["create", "AC ticket", "--ac", "Tests pass", "--ac", "No regressions"],
        )
        assert result.exit_code == 0, result.output

        tickets_dir = cli_project / ".kd/tickets"
        created_files = list(tickets_dir.glob("*.md"))
        assert len(created_files) == 1
        ticket = read_ticket(created_files[0])
        assert "- [ ] Tests pass" in ticket.body
        assert "- [ ] No regressions" in ticket.body
        assert "## Acceptance Criteria" in ticket.body

    def test_create_with_description_and_ac(self, cli_project: Path) -> None:
        result = runner.invoke(
            ticket_app,
            [
                "create",
                "Full ticket",
                "-d",
                "Timeout handler bug",
                "--ac",
                "Tests pass",
                "--ac",
                "No regressions",
            ],
        )
        assert result.exit_code == 0, result.output

        tickets_dir = cli_project / ".kd/tickets"
        created_files = list(tickets_dir.glob("*.md"))
        assert len(created_files) == 1
        ticket = read_ticket(created_files[0])
        assert ticket.body == (
            "Timeout handler bug\n\n## Acceptance Criteria\n\n- [ ] Tests pass\n- [ ] No regressions"
        )

    def test_create_description_without_ac_still_has_ac_section(self, cli_project: Path) -> None:
        """When -d is provided without --ac, the AC section should still be present."""
        result = runner.invoke(
            ticket_app,
            ["create", "Desc only", "-d", "Some description"],
        )
        assert result.exit_code == 0, result.output

        tickets_dir = cli_project / ".kd/tickets"
        created_files = list(tickets_dir.glob("*.md"))
        assert len(created_files) == 1
        ticket = read_ticket(created_files[0])
        assert "## Acceptance Criteria" in ticket.body
        assert "- [ ]" in ticket.body
        assert ticket.body.startswith("Some description")


class TestTicketStatus:
    def test_status_sets_blocked(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "stat")

        result = runner.invoke(ticket_app, ["status", "stat", "blocked"])

        assert result.exit_code == 0, result.output
        assert "open → blocked" in result.output
        ticket = read_ticket(branch_dir / "stat.md")
        assert ticket.status == "blocked"

    def test_status_rejects_unknown_value(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "rt")

        runner.invoke(ticket_app, ["status", "rt", "in_review"])
        result = runner.invoke(ticket_app, ["status", "rt", "waiting"])

        assert result.exit_code != 0
        assert "waiting" in result.output and "closed" not in result.output
        assert read_ticket(branch_dir / "rt.md").status == "in_review"

    def test_blocked_ticket_keeps_session_focus(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "unassign")

        with patch.dict(os.environ, {"KD_CONTEXT": "status-unassign"}, clear=True):
            assert runner.invoke(ticket_app, ["start", "unassign"]).exit_code == 0
            context = resolve_execution_context()
            assert context is not None

            result = runner.invoke(ticket_app, ["status", "unassign", "blocked"])
            binding = read_execution_ticket_context(cli_project, context)

        assert result.exit_code == 0, result.output
        assert read_ticket(path).assignee is None
        assert binding["ticket_id"] == "unassign"


class TestTicketCloseIdempotent:
    def test_close_already_archived_ticket_is_noop(self, cli_project: Path) -> None:
        """Closing an already-closed archived ticket should not double-move."""
        # Create a closed ticket directly in archive
        archive_dir = archive_root(cli_project) / "backlog" / "tickets"
        archive_dir.mkdir(parents=True, exist_ok=True)
        ticket = Ticket(
            id="idem",
            status="closed",
            resolution="completed",
            title="Already archived",
            body="Body",
            created=datetime.now(UTC),
        )
        archived_path = archive_dir / "idem.md"
        write_ticket(ticket, archived_path)

        result = runner.invoke(ticket_app, ["close", "idem"])

        assert result.exit_code == 0, result.output
        # Should still be in archive, not moved elsewhere
        assert archived_path.exists()
        # Should NOT be in backlog
        assert not (backlog_root(cli_project) / "tickets" / "idem.md").exists()

    def test_close_rejects_changing_an_existing_resolution(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="final",
            status="closed",
            title="Already completed",
            body="Body",
            created=datetime.now(UTC),
            closed_at=datetime(2026, 8, 1, tzinfo=UTC),
            resolution="completed",
        )
        path = branch_dir / "final.md"
        write_ticket(ticket, path)

        result = runner.invoke(
            ticket_app,
            ["close", "final", "--resolution", "wont-do", "--reason", "Changed our mind"],
        )

        assert result.exit_code == 1
        assert "already closed with resolution completed" in result.output
        assert "reopen final" in result.output
        unchanged = read_ticket(path)
        assert unchanged.resolution == "completed"
        assert unchanged.closed_at == ticket.closed_at

    def test_close_rejects_new_reason_on_closed_ticket(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="rerun",
            status="closed",
            title="Already completed",
            body="Body",
            created=datetime.now(UTC),
            closed_at=datetime(2026, 8, 1, tzinfo=UTC),
            resolution="completed",
        )
        path = branch_dir / "rerun.md"
        write_ticket(ticket, path)

        result = runner.invoke(ticket_app, ["close", "rerun", "--reason", "New evidence"])

        assert result.exit_code == 1
        assert "already closed" in result.output
        assert "reopen rerun" in result.output
        unchanged = read_ticket(path)
        assert unchanged.body == "Body"
        assert unchanged.closed_at == ticket.closed_at

    def test_closed_ticket_requires_explicit_resolution(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="ldup",
            status="closed",
            title="Legacy duplicate",
            body="Body",
            created=datetime.now(UTC),
            closed_at=datetime(2026, 8, 1, tzinfo=UTC),
            duplicate_of="original",
        )
        path = branch_dir / "ldup.md"
        write_ticket(ticket, path)

        result = runner.invoke(ticket_app, ["close", "ldup"])

        assert result.exit_code == 1, result.output
        assert "missing a resolution" in result.output
        unchanged = read_ticket(path)
        assert unchanged.resolution is None
        assert unchanged.duplicate_of == "original"
        assert unchanged.closed_at == ticket.closed_at

    def test_closed_duplicate_validates_identical_duplicate_target(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "original")
        ticket = Ticket(
            id="ldup",
            status="closed",
            title="Legacy duplicate",
            body="Body",
            created=datetime.now(UTC),
            closed_at=datetime(2026, 8, 1, tzinfo=UTC),
            duplicate_of="original",
            resolution="duplicate",
            close_reason="Duplicate of original",
        )
        path = branch_dir / "ldup.md"
        write_ticket(ticket, path)

        result = runner.invoke(ticket_app, ["close", "ldup", "--duplicate-of", "original"])

        assert result.exit_code == 0, result.output
        assert "already closed (duplicate)" in result.output
        assert read_ticket(path).closed_at == ticket.closed_at

    def test_closed_ticket_does_not_bypass_duplicate_target_validation(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="ldup",
            status="closed",
            title="Legacy duplicate",
            body="Body",
            created=datetime.now(UTC),
            closed_at=datetime(2026, 8, 1, tzinfo=UTC),
            duplicate_of="original",
        )
        path = branch_dir / "ldup.md"
        write_ticket(ticket, path)

        result = runner.invoke(ticket_app, ["close", "ldup", "--duplicate-of", "nonexistent"])

        assert result.exit_code == 1
        assert "Duplicate target not found" in result.output
        assert read_ticket(path).closed_at == ticket.closed_at

    def test_closed_duplicate_rejects_different_existing_target(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "original")
        create_ticket_in(branch_dir, "other")
        ticket = Ticket(
            id="ldup",
            status="closed",
            resolution="duplicate",
            title="Legacy duplicate",
            body="Body",
            created=datetime.now(UTC),
            closed_at=datetime(2026, 8, 1, tzinfo=UTC),
            duplicate_of="original",
        )
        path = branch_dir / "ldup.md"
        write_ticket(ticket, path)

        result = runner.invoke(ticket_app, ["close", "ldup", "--duplicate-of", "other"])

        assert result.exit_code == 1
        assert "already closed" in result.output
        assert "reopen ldup" in result.output
        unchanged = read_ticket(path)
        assert unchanged.duplicate_of == "original"
        assert unchanged.closed_at == ticket.closed_at


class TestTicketCloseReason:
    def test_close_with_reason_appends_worklog(self, cli_project: Path) -> None:
        """Closing with --reason should add a worklog entry."""
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "reas")

        result = runner.invoke(ticket_app, ["close", "reas", "-m", "No longer needed"])

        assert result.exit_code == 0, result.output
        assert "closed" in result.output
        content = path.read_text()
        assert "## Worklog" in content
        assert "Closed: No longer needed" in content

    def test_close_with_long_reason_flag(self, cli_project: Path) -> None:
        """--reason should also work (long form of -m)."""
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "rsnl")

        result = runner.invoke(ticket_app, ["close", "rsnl", "--reason", "Duplicate of xyz"])

        assert result.exit_code == 0, result.output
        content = path.read_text()
        assert "Closed: Duplicate of xyz" in content

    def test_close_without_reason_no_worklog(self, cli_project: Path) -> None:
        """Closing without --reason should not add a worklog entry."""
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "nors")

        result = runner.invoke(ticket_app, ["close", "nors"])

        assert result.exit_code == 0, result.output
        content = path.read_text()
        assert "## Worklog" not in content


class TestTicketCloseResolution:
    def test_close_defaults_to_completed(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "done")

        result = runner.invoke(ticket_app, ["close", "done"])

        assert result.exit_code == 0, result.output
        ticket = read_ticket(path)
        assert ticket.resolution == "completed"
        assert ticket.closed_at is not None

    def test_close_accepts_each_non_completed_resolution(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"

        for resolution in ("wont-do", "invalid"):
            ticket_id = f"{resolution[:4]}"
            path = create_ticket_in(branch_dir, ticket_id)

            result = runner.invoke(
                ticket_app,
                ["close", ticket_id, "--resolution", resolution, "--reason", f"Marked {resolution}"],
            )

            assert result.exit_code == 0, result.output
            assert read_ticket(path).resolution == resolution

    def test_reference_resolutions_require_reference_without_mutation(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"

        for resolution, option in (("duplicate", "--duplicate-of"), ("superseded", "--superseded-by")):
            ticket_id = f"missing-{resolution}"
            path = create_ticket_in(branch_dir, ticket_id)
            with patch.dict(os.environ, {"KD_CONTEXT": f"missing-{resolution}"}, clear=True):
                assert runner.invoke(ticket_app, ["start", ticket_id]).exit_code == 0
                context = resolve_execution_context()
                assert context is not None
                original = path.read_text(encoding="utf-8")

                result = runner.invoke(
                    ticket_app,
                    ["close", ticket_id, "--resolution", resolution, "--reason", f"Marked {resolution}"],
                )
                binding = read_execution_ticket_context(cli_project, context)

            assert result.exit_code == 1
            assert f"requires {option}" in result.output
            assert path.read_text(encoding="utf-8") == original
            assert binding is not None
            assert binding["ticket_id"] == ticket_id

    def test_non_completed_resolution_requires_reason_without_mutation(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "nore")

        with patch.dict(os.environ, {"KD_CONTEXT": "resolution-validation"}, clear=True):
            assert runner.invoke(ticket_app, ["start", "nore"]).exit_code == 0
            context = resolve_execution_context()
            assert context is not None

            result = runner.invoke(ticket_app, ["close", "nore", "--resolution", "wont-do", "-m", "   "])

            binding = read_execution_ticket_context(cli_project, context)

        assert result.exit_code == 1
        assert "requires a non-empty --reason" in result.output
        assert "nore --resolution wont-do --reason" in result.output
        ticket = read_ticket(path)
        assert ticket.status == "in_progress"
        assert ticket.resolution is None
        assert ticket.closed_at is None
        assert binding is not None
        assert binding["ticket_id"] == "nore"

    def test_invalid_resolution_lists_valid_choices(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "badr")

        result = runner.invoke(ticket_app, ["close", "badr", "--resolution", "abandoned", "-m", "No"])

        assert result.exit_code == 2
        assert "completed" in result.output
        assert "wont-do" in result.output
        assert "duplicate" in result.output
        assert "superseded" in result.output
        assert "invalid" in result.output
        assert read_ticket(path).status == "open"

    def test_close_records_context_and_uses_one_timestamp_for_binding_cleanup(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "attr")

        with patch.dict(os.environ, {"KD_CONTEXT": "resolution-attribution"}, clear=True):
            assert runner.invoke(ticket_app, ["start", "attr"]).exit_code == 0
            context = resolve_execution_context()
            assert context is not None

            result = runner.invoke(ticket_app, ["close", "attr"])

            binding = read_execution_ticket_context(cli_project, context)

        assert result.exit_code == 0, result.output
        ticket = read_ticket(path)
        assert ticket.closed_context == context.context_id
        assert ticket.closed_at is not None
        assert binding is None

        context_path = next((cli_project / ".kd" / "runtime" / "contexts").glob("*.json"))
        context_data = json.loads(context_path.read_text())
        assert context_data["unbound_at"] == ticket.closed_at.isoformat()


class TestTicketLifecycleHistory:
    def test_close_records_structured_reason_and_lifecycle_event(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "hist")

        with patch.dict(os.environ, {"KD_CONTEXT": "lifecycle-close"}, clear=True):
            result = runner.invoke(
                ticket_app,
                ["close", "hist", "--resolution", "wont-do", "--reason", "Out of scope: later"],
            )

        assert result.exit_code == 0, result.output
        ticket = read_ticket(path)
        assert ticket.close_reason == "Out of scope: later"
        assert "## Lifecycle" in ticket.body
        assert "closed (wont-do)" in ticket.body
        assert "Out of scope: later" in ticket.body
        assert ticket.closed_context in ticket.body
        content = path.read_text()
        assert "close_reason:" in content
        assert "## Worklog" in content
        assert "Closed: Out of scope: later" in content

    def test_close_reopen_close_history_is_append_only(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "cycle")
        create_ticket_in(branch_dir, "next")

        with patch.dict(os.environ, {"KD_CONTEXT": "lifecycle-cycle"}, clear=True):
            first_close = runner.invoke(
                ticket_app,
                ["close", "cycle", "--resolution", "wont-do", "--reason", "First decision"],
            )
            reopen = runner.invoke(ticket_app, ["reopen", "cycle"])
            second_close = runner.invoke(ticket_app, ["close", "cycle", "--superseded-by", "next"])

        assert first_close.exit_code == 0, first_close.output
        assert reopen.exit_code == 0, reopen.output
        assert second_close.exit_code == 0, second_close.output
        ticket = read_ticket(path)
        assert ticket.resolution == "superseded"
        assert ticket.close_reason == "Superseded by next"
        assert ticket.superseded_by == "next"
        assert ticket.body.count("— closed (") == 2
        assert ticket.body.count("— reopened") == 1
        first_position = ticket.body.index("First decision")
        reopen_position = ticket.body.index("— reopened")
        second_position = ticket.body.index("Superseded by next", reopen_position)
        assert first_position < reopen_position < second_position

    def test_reopen_clears_active_closure_and_preserves_legacy_history(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="open",
            status="closed",
            title="Reopen me",
            body=(
                "Legacy details\n\n## Worklog\n\n- old close note\n\n"
                "## Lifecycle\n\n- 2026-01-01T00:00:00Z — closed (duplicate): Same work"
            ),
            created=datetime(2026, 1, 1, tzinfo=UTC),
            closed_at=datetime(2026, 1, 2, tzinfo=UTC),
            resolution="duplicate",
            close_reason="Same work",
            closed_context="codex:old",
            duplicate_of="original",
        )
        path = branch_dir / "open.md"
        write_ticket(ticket, path)

        with patch.dict(os.environ, {"KD_CONTEXT": "lifecycle-reopen"}, clear=True):
            result = runner.invoke(ticket_app, ["reopen", "open"])

        assert result.exit_code == 0, result.output
        reopened = read_ticket(path)
        assert reopened.status == "open"
        assert reopened.closed_at is None
        assert reopened.resolution is None
        assert reopened.close_reason is None
        assert reopened.closed_context is None
        assert reopened.duplicate_of is None
        assert reopened.superseded_by is None
        assert "Legacy details" in reopened.body
        assert "- old close note" in reopened.body
        assert "closed (duplicate): Same work" in reopened.body
        assert "— reopened (previous: duplicate)" in reopened.body

    def test_reopen_preserves_legacy_assignee(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket = Ticket(
            id="reopen-owner",
            status="closed",
            title="Reopen stale owner",
            created=datetime(2026, 1, 1, tzinfo=UTC),
            closed_at=datetime(2026, 1, 2, tzinfo=UTC),
            resolution="completed",
            assignee="codex:stale-owner",
        )
        path = branch_dir / "reopen-owner.md"
        write_ticket(ticket, path)

        result = runner.invoke(ticket_app, ["reopen", "reopen-owner"])

        assert result.exit_code == 0, result.output
        assert read_ticket(path).assignee == "codex:stale-owner"

    def test_close_and_reopen_reject_malformed_context_without_mutation(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        close_path = create_ticket_in(branch_dir, "bad-close")
        reopen_path = branch_dir / "bad-reopen.md"
        write_ticket(
            Ticket(
                id="bad-reopen",
                status="closed",
                title="Closed ticket",
                created=datetime(2026, 1, 1, tzinfo=UTC),
                closed_at=datetime(2026, 1, 2, tzinfo=UTC),
                resolution="completed",
            ),
            reopen_path,
        )
        original_close = close_path.read_text(encoding="utf-8")
        original_reopen = reopen_path.read_text(encoding="utf-8")

        with patch.dict(os.environ, {"KD_CONTEXT": "malformed\ncontext"}, clear=True):
            close_result = runner.invoke(ticket_app, ["close", "bad-close"])
            reopen_result = runner.invoke(ticket_app, ["reopen", "bad-reopen"])

        for result in (close_result, reopen_result):
            assert result.exit_code == 1
            assert "KD_CONTEXT must be a single-line identifier" in result.output
            assert "Traceback" not in result.output
        assert close_path.read_text(encoding="utf-8") == original_close
        assert reopen_path.read_text(encoding="utf-8") == original_reopen

    def test_superseded_by_rejects_missing_target_without_mutation(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "old")

        result = runner.invoke(ticket_app, ["close", "old", "--superseded-by", "missing"])

        assert result.exit_code == 1
        assert "Superseding ticket not found" in result.output
        ticket = read_ticket(path)
        assert ticket.status == "open"
        assert ticket.resolution is None
        assert ticket.superseded_by is None


class TestTicketContextLifecycle:
    def test_start_without_execution_context_warns_and_starts(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket_path = create_ticket_in(branch_dir, "noctx")

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("os.ttyname", side_effect=OSError),
        ):
            result = runner.invoke(ticket_app, ["start", "noctx"])

        assert result.exit_code == 0
        assert "Set KD_CONTEXT" in result.output
        assert read_ticket(ticket_path).status == "in_progress"

    def test_close_clears_execution_context_binding(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "ctxc")

        with patch.dict(os.environ, {"KD_CONTEXT": "close-session"}, clear=True):
            assert runner.invoke(ticket_app, ["start", "ctxc"]).exit_code == 0
            context = resolve_execution_context()
            assert context is not None
            assert read_execution_ticket_context(cli_project, context) is not None

            result = runner.invoke(ticket_app, ["close", "ctxc"])

            assert result.exit_code == 0, result.output
            assert read_execution_ticket_context(cli_project, context) is None

            assert runner.invoke(ticket_app, ["reopen", "ctxc"]).exit_code == 0
            current = runner.invoke(ticket_app, ["current"])

            assert current.exit_code == 1
            assert "No current ticket" in current.output

    def test_reopen_clears_terminal_binding_retained_after_interrupted_close(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket_path = create_ticket_in(branch_dir, "term-interrupted")

        with patch.dict(
            os.environ,
            {"KD_CONTEXT": "interrupted-session", "TERM_SESSION_ID": "interrupted-terminal"},
            clear=True,
        ):
            assert runner.invoke(ticket_app, ["start", "term-interrupted"]).exit_code == 0
            ticket = read_ticket(ticket_path)
            ticket.status = "closed"
            ticket.closed_at = datetime.now(UTC)
            ticket.resolution = "completed"
            write_ticket(ticket, ticket_path)

            result = runner.invoke(ticket_app, ["reopen", "term-interrupted"])

            assert result.exit_code == 0, result.output
            assert read_execution_ticket_context(cli_project, resolve_execution_context()) is None

    def test_start_switches_binding_without_changing_assignees(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        first_path = create_ticket_in(branch_dir, "one1")
        second_path = create_ticket_in(branch_dir, "two2")

        with patch.dict(os.environ, {"KD_CONTEXT": "switch-session"}, clear=True):
            assert runner.invoke(ticket_app, ["start", "one1"]).exit_code == 0
            assert runner.invoke(ticket_app, ["start", "two2"]).exit_code == 0
            current = runner.invoke(ticket_app, ["current", "--id"])

        assert current.output.strip() == "two2"
        assert read_ticket(first_path).assignee is None
        assert read_ticket(second_path).assignee is None


class TestTicketCloseDuplicate:
    def test_duplicate_of_sets_field_and_closes(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "dup1")
        create_ticket_in(branch_dir, "orig")

        result = runner.invoke(ticket_app, ["close", "dup1", "--duplicate-of", "orig"])

        assert result.exit_code == 0, result.output
        assert "closed" in result.output
        ticket = read_ticket(branch_dir / "dup1.md")
        assert ticket.status == "closed"
        assert ticket.duplicate_of == "orig"
        assert ticket.resolution == "duplicate"
        assert ticket.close_reason == "Duplicate of orig"
        assert "reference: orig" in ticket.body

    def test_duplicate_of_accepts_matching_explicit_resolution(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "dupe")
        create_ticket_in(branch_dir, "original")

        result = runner.invoke(
            ticket_app,
            ["close", "dupe", "--resolution", "duplicate", "--duplicate-of", "original"],
        )

        assert result.exit_code == 0, result.output
        ticket = read_ticket(branch_dir / "dupe.md")
        assert ticket.resolution == "duplicate"
        assert ticket.duplicate_of == "original"

    def test_duplicate_of_rejects_conflicting_resolution(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "conf")
        create_ticket_in(branch_dir, "original")

        result = runner.invoke(
            ticket_app,
            [
                "close",
                "conf",
                "--resolution",
                "superseded",
                "--duplicate-of",
                "original",
                "--reason",
                "Conflicting options",
            ],
        )

        assert result.exit_code == 1
        assert "--duplicate-of requires --resolution duplicate" in result.output
        assert "omit --resolution" in result.output
        ticket = read_ticket(path)
        assert ticket.status == "open"
        assert ticket.resolution is None
        assert ticket.duplicate_of is None

    def test_duplicate_of_adds_worklog(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "dup2")
        create_ticket_in(branch_dir, "xyz")

        runner.invoke(ticket_app, ["close", "dup2", "--duplicate-of", "xyz"])

        content = path.read_text()
        assert "Closed: Duplicate of xyz" in content

    def test_duplicate_of_with_custom_reason(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "dup3")
        create_ticket_in(branch_dir, "xyz")

        runner.invoke(ticket_app, ["close", "dup3", "--duplicate-of", "xyz", "-m", "Merged into xyz"])

        content = path.read_text()
        assert "Closed: Merged into xyz" in content

    def test_duplicate_of_serialized_in_frontmatter(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "dup4")
        create_ticket_in(branch_dir, "orig")

        runner.invoke(ticket_app, ["close", "dup4", "--duplicate-of", "orig"])

        content = (branch_dir / "dup4.md").read_text()
        assert "duplicate-of: orig" in content


class TestTicketCloseDuplicateValidation:
    def test_duplicate_of_rejects_nonexistent_target(self, cli_project: Path) -> None:
        """--duplicate-of should fail if the target ticket doesn't exist."""
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "dup1")

        result = runner.invoke(ticket_app, ["close", "dup1", "--duplicate-of", "nonexistent"])

        assert result.exit_code == 1
        assert "not found" in result.output.lower() or "nonexistent" in result.output.lower()
        # Ticket should NOT be closed
        ticket = read_ticket(branch_dir / "dup1.md")
        assert ticket.status != "closed"

    def test_duplicate_of_rejects_self_reference(self, cli_project: Path) -> None:
        """--duplicate-of should fail if the target is the same ticket."""
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "self")

        result = runner.invoke(ticket_app, ["close", "self", "--duplicate-of", "self"])

        assert result.exit_code == 1
        assert "itself" in result.output.lower() or "self" in result.output.lower()
        ticket = read_ticket(branch_dir / "self.md")
        assert ticket.status != "closed"

    def test_duplicate_of_stores_canonical_id(self, cli_project: Path) -> None:
        """--duplicate-of should resolve and store the full canonical ticket ID."""
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        create_ticket_in(branch_dir, "dup5")
        create_ticket_in(branch_dir, "target")

        # Use partial ID
        result = runner.invoke(ticket_app, ["close", "dup5", "--duplicate-of", "target"])

        assert result.exit_code == 0, result.output
        ticket = read_ticket(branch_dir / "dup5.md")
        assert ticket.duplicate_of == "target"


class TestTicketCloseUnblocked:
    def test_close_shows_newly_unblocked_ticket(self, cli_project: Path) -> None:
        """Closing a dep should print the ticket that becomes unblocked."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        # Create blocker ticket (open)
        blocker = Ticket(id="blk1", status="open", title="Blocker", body="", created=datetime.now(UTC))
        write_ticket(blocker, tickets_dir / "blk1.md")

        # Create blocked ticket that depends on blocker
        blocked = Ticket(
            id="dep1",
            status="open",
            title="Waiting on blocker",
            body="",
            deps=["blk1"],
            created=datetime.now(UTC),
        )
        write_ticket(blocked, tickets_dir / "dep1.md")

        result = runner.invoke(ticket_app, ["close", "blk1"])

        assert result.exit_code == 0, result.output
        assert "Unblocked 1 ticket(s):" in result.output
        assert "dep1" in result.output
        assert "Waiting on blocker" in result.output

    def test_close_no_unblocked_when_other_deps_remain(self, cli_project: Path) -> None:
        """If the blocked ticket has other open deps, it should NOT be listed."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        blocker1 = Ticket(id="bk01", status="open", title="Blocker 1", body="", created=datetime.now(UTC))
        blocker2 = Ticket(id="bk02", status="open", title="Blocker 2", body="", created=datetime.now(UTC))
        blocked = Ticket(
            id="dep2",
            status="open",
            title="Needs both",
            body="",
            deps=["bk01", "bk02"],
            created=datetime.now(UTC),
        )
        write_ticket(blocker1, tickets_dir / "bk01.md")
        write_ticket(blocker2, tickets_dir / "bk02.md")
        write_ticket(blocked, tickets_dir / "dep2.md")

        # Close only the first blocker
        result = runner.invoke(ticket_app, ["close", "bk01"])

        assert result.exit_code == 0, result.output
        assert "Unblocked" not in result.output

    def test_close_unblocked_when_all_deps_closed(self, cli_project: Path) -> None:
        """Closing the last open dep should show the ticket as unblocked."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        blocker1 = Ticket(id="bk11", status="closed", title="Already closed", body="", created=datetime.now(UTC))
        blocker2 = Ticket(id="bk12", status="open", title="Last blocker", body="", created=datetime.now(UTC))
        blocked = Ticket(
            id="dep3",
            status="open",
            title="Almost free",
            body="",
            deps=["bk11", "bk12"],
            created=datetime.now(UTC),
        )
        write_ticket(blocker1, tickets_dir / "bk11.md")
        write_ticket(blocker2, tickets_dir / "bk12.md")
        write_ticket(blocked, tickets_dir / "dep3.md")

        # Close the last blocker
        result = runner.invoke(ticket_app, ["close", "bk12"])

        assert result.exit_code == 0, result.output
        assert "Unblocked 1 ticket(s):" in result.output
        assert "dep3" in result.output
        assert "Almost free" in result.output

    def test_close_no_message_when_no_deps(self, cli_project: Path) -> None:
        """Closing a ticket nobody depends on should not print unblocked message."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        standalone = Ticket(id="solo", status="open", title="Standalone", body="", created=datetime.now(UTC))
        write_ticket(standalone, tickets_dir / "solo.md")

        result = runner.invoke(ticket_app, ["close", "solo"])

        assert result.exit_code == 0, result.output
        assert "Unblocked" not in result.output

    def test_close_multiple_unblocked(self, cli_project: Path) -> None:
        """Closing one blocker can unblock multiple tickets."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        blocker = Ticket(id="bk21", status="open", title="Big blocker", body="", created=datetime.now(UTC))
        dep_a = Ticket(
            id="da01",
            status="open",
            title="Task A",
            body="",
            deps=["bk21"],
            created=datetime.now(UTC),
        )
        dep_b = Ticket(
            id="db01",
            status="open",
            title="Task B",
            body="",
            deps=["bk21"],
            created=datetime.now(UTC),
        )
        write_ticket(blocker, tickets_dir / "bk21.md")
        write_ticket(dep_a, tickets_dir / "da01.md")
        write_ticket(dep_b, tickets_dir / "db01.md")

        result = runner.invoke(ticket_app, ["close", "bk21"])

        assert result.exit_code == 0, result.output
        assert "Unblocked 2 ticket(s):" in result.output
        assert "da01" in result.output
        assert "db01" in result.output

    def test_close_does_not_show_already_closed_dependents(self, cli_project: Path) -> None:
        """Already-closed tickets that depend on the blocker should not appear as unblocked."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"

        blocker = Ticket(id="bk31", status="open", title="Blocker", body="", created=datetime.now(UTC))
        already_closed = Ticket(
            id="ac01",
            status="closed",
            title="Already done",
            body="",
            deps=["bk31"],
            created=datetime.now(UTC),
        )
        write_ticket(blocker, tickets_dir / "bk31.md")
        write_ticket(already_closed, tickets_dir / "ac01.md")

        result = runner.invoke(ticket_app, ["close", "bk31"])

        assert result.exit_code == 0, result.output
        assert "Unblocked" not in result.output


class TestTicketClosed:
    """Tests for kd tk list --closed and kd tk close."""

    def test_lists_closed_tickets(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="aaaa", status="closed", title="Done ticket", body="", created=datetime.now(UTC)),
            tickets_dir / "aaaa.md",
        )
        result = runner.invoke(ticket_app, ["list", "--closed"])
        assert result.exit_code == 0
        assert "aaaa" in result.output

    def test_closed_flag_includes_closed_with_open(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="aaaa", status="closed", title="Done", body="", created=datetime.now(UTC)),
            tickets_dir / "aaaa.md",
        )
        write_ticket(
            Ticket(id="bbbb", status="open", title="Open", body="", created=datetime.now(UTC)),
            tickets_dir / "bbbb.md",
        )
        result = runner.invoke(ticket_app, ["list", "--closed"])
        assert result.exit_code == 0
        assert "aaaa" in result.output
        assert "bbbb" in result.output

    def test_close_sets_closed_at(self, cli_project: Path) -> None:
        """kd tk close should set the closed_at timestamp."""
        from datetime import timedelta

        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="aaaa", status="open", title="To close", body="", created=datetime.now(UTC)),
            tickets_dir / "aaaa.md",
        )

        before = datetime.now(UTC)
        runner.invoke(ticket_app, ["close", "aaaa"])
        after = datetime.now(UTC)

        ticket = read_ticket(tickets_dir / "aaaa.md")
        assert ticket.closed_at is not None
        # Serialization truncates to seconds, so allow 1s tolerance
        assert before - timedelta(seconds=1) <= ticket.closed_at <= after + timedelta(seconds=1)

    def test_status_closed_filter(self, cli_project: Path) -> None:
        """kd tk list --status closed shows only closed tickets."""
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="aaaa", status="closed", title="Done", body="", created=datetime.now(UTC)),
            tickets_dir / "aaaa.md",
        )
        write_ticket(
            Ticket(id="bbbb", status="open", title="Open", body="", created=datetime.now(UTC)),
            tickets_dir / "bbbb.md",
        )
        result = runner.invoke(ticket_app, ["list", "--status", "closed"])
        assert result.exit_code == 0
        assert "aaaa" in result.output
        assert "bbbb" not in result.output


class TestTicketDelete:
    def test_delete_removes_file(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "del1")

        result = runner.invoke(ticket_app, ["delete", "del1", "--force"])

        assert result.exit_code == 0, result.output
        assert "Deleted" in result.output
        assert "del1" in result.output
        assert not path.exists()

    def test_delete_prevents_a_stale_snapshot_from_resurrecting_the_ticket(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "stale-delete")
        stale_ticket = read_ticket(path)

        result = runner.invoke(ticket_app, ["delete", "stale-delete", "--force"])
        stale_ticket.status = "closed"

        assert result.exit_code == 0, result.output
        with pytest.raises(FileNotFoundError, match="moved or deleted"):
            write_ticket(stale_ticket, path)
        assert not path.exists()

    def test_delete_not_found(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["delete", "nope", "--force"])

        assert result.exit_code == 1
        assert "not found" in result.output.lower()

    def test_delete_cancelled(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "del2")

        result = runner.invoke(ticket_app, ["delete", "del2"], input="n\n")

        assert result.exit_code == 0
        assert "Cancelled" in result.output
        assert path.exists()

    def test_delete_confirmed(self, cli_project: Path) -> None:
        branch_dir = branch_root(cli_project, BRANCH) / "tickets"
        path = create_ticket_in(branch_dir, "del3")

        result = runner.invoke(ticket_app, ["delete", "del3"], input="y\n")

        assert result.exit_code == 0, result.output
        assert "Deleted" in result.output
        assert not path.exists()


class TestRemovedCompatibilityCommands:
    def test_add_note_is_unregistered(self) -> None:
        result = runner.invoke(ticket_app, ["add-note", "--help"])

        assert result.exit_code == 2
        assert "No such command 'add-note'." in result.output


class TestTicketFind:
    def test_find_branch_ticket_prints_absolute_path(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        ticket_path = create_ticket_in(tickets_dir, "find")

        result = runner.invoke(ticket_app, ["find", "find"])

        assert result.exit_code == 0, result.output
        assert result.output.strip() == str(ticket_path.resolve())

    def test_find_backlog_ticket_prints_absolute_path(self, cli_project: Path) -> None:
        backlog_dir = backlog_root(cli_project) / "tickets"
        ticket_path = create_ticket_in(backlog_dir, "back")

        result = runner.invoke(ticket_app, ["find", "back"])

        assert result.exit_code == 0, result.output
        assert result.output.strip() == str(ticket_path.resolve())

    def test_find_archived_closed_ticket_prints_absolute_path(self, cli_project: Path) -> None:
        archive_dir = archive_root(cli_project) / "backlog" / "tickets"
        ticket_path = create_ticket_in(archive_dir, "done")
        ticket = read_ticket(ticket_path)
        ticket.status = "closed"
        write_ticket(ticket, ticket_path)

        result = runner.invoke(ticket_app, ["find", "done"])

        assert result.exit_code == 0, result.output
        assert result.output.strip() == str(ticket_path.resolve())

    def test_find_not_found_errors(self, cli_project: Path) -> None:
        result = runner.invoke(ticket_app, ["find", "nope"])

        assert result.exit_code == 1
        assert "Ticket not found" in result.output
        assert "nope" in result.output


class TestTicketParent:
    def test_set_parent(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="epic1", status="open", title="Epic", body="", created=datetime.now(UTC)),
            tickets_dir / "epic1.md",
        )
        write_ticket(
            Ticket(id="child1", status="open", title="Child", body="", created=datetime.now(UTC)),
            tickets_dir / "child1.md",
        )

        result = runner.invoke(ticket_app, ["parent", "child1", "epic1"])
        assert result.exit_code == 0
        assert "parent set to epic1" in result.output

        child = read_ticket(tickets_dir / "child1.md")
        assert child.parent == "epic1"

    def test_clear_parent(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="child2", status="open", title="Child", body="", parent="epic1", created=datetime.now(UTC)),
            tickets_dir / "child2.md",
        )

        result = runner.invoke(ticket_app, ["parent", "child2", "--clear"])
        assert result.exit_code == 0
        assert "parent cleared (was epic1)" in result.output

        child = read_ticket(tickets_dir / "child2.md")
        assert child.parent is None

    def test_reparent(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="epic-a", status="open", title="Epic A", body="", created=datetime.now(UTC)),
            tickets_dir / "epic-a.md",
        )
        write_ticket(
            Ticket(id="epic-b", status="open", title="Epic B", body="", created=datetime.now(UTC)),
            tickets_dir / "epic-b.md",
        )
        write_ticket(
            Ticket(id="child3", status="open", title="Child", body="", parent="epic-a", created=datetime.now(UTC)),
            tickets_dir / "child3.md",
        )

        result = runner.invoke(ticket_app, ["parent", "child3", "epic-b"])
        assert result.exit_code == 0
        assert "epic-a" in result.output
        assert "epic-b" in result.output

        child = read_ticket(tickets_dir / "child3.md")
        assert child.parent == "epic-b"

    def test_no_args_errors(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="child4", status="open", title="Child", body="", created=datetime.now(UTC)),
            tickets_dir / "child4.md",
        )

        result = runner.invoke(ticket_app, ["parent", "child4"])
        assert result.exit_code == 1

    def test_self_parent_errors(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="self1", status="open", title="Self", body="", created=datetime.now(UTC)),
            tickets_dir / "self1.md",
        )

        result = runner.invoke(ticket_app, ["parent", "self1", "self1"])
        assert result.exit_code == 1
        assert "cannot be its own parent" in result.output

    def test_set_and_clear_conflict_errors(self, cli_project: Path) -> None:
        tickets_dir = branch_root(cli_project, BRANCH) / "tickets"
        write_ticket(
            Ticket(id="child5", status="open", title="Child", body="", created=datetime.now(UTC)),
            tickets_dir / "child5.md",
        )

        result = runner.invoke(ticket_app, ["parent", "child5", "epic1", "--clear"])
        assert result.exit_code == 1
