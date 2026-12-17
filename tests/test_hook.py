"""Tests for kd hook run — event handlers and CLI integration."""

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from legacy import ensure_branch_layout
from typer.testing import CliRunner

from kingdom.cli import app
from kingdom.cli.hook import (
    checkpoint_state_file,
    handle_post_compact,
    handle_post_tool_use,
    handle_pre_compact,
    handle_session_end,
    handle_session_start,
    handle_stop,
    handle_subagent_start,
    handle_subagent_stop,
    handle_user_prompt_submit,
    read_turn_state,
    state_file_for,
    write_turn_state,
)
from kingdom.lifecycle import EventKind, Host, HostEvent
from kingdom.state import (
    backlog_root,
    compact_context_id,
    list_execution_contexts,
    read_execution_ticket_context,
    record_execution_ticket_context,
    resolve_execution_context,
)
from kingdom.ticket import Ticket, read_ticket, write_ticket

runner = CliRunner()


class TestSubagentLifecycle:
    def setup_parent(self, tmp_path: Path) -> tuple:
        feature = "feature/native-agents"
        branch = ensure_branch_layout(tmp_path, feature)
        parent = resolve_execution_context(host="codex", session_id="parent-session", cwd=tmp_path)
        assert parent is not None
        ticket = Ticket(
            id="aaaa",
            status="in_progress",
            title="Owner ticket",
            assignee=parent.context_id,
        )
        path = branch / "tickets" / "aaaa.md"
        write_ticket(ticket, path)
        record_execution_ticket_context(tmp_path, parent, ticket.id, location=f"branch:{branch.name}")
        return parent, path

    def test_subagent_inherits_parent_ticket_without_taking_ownership(self, tmp_path: Path) -> None:
        parent, ticket_path = self.setup_parent(tmp_path)

        output = json.loads(
            handle_subagent_start(
                HostEvent(
                    host=Host.CODEX,
                    kind=EventKind.SUBAGENT_START,
                    session_id="parent-session",
                    cwd=tmp_path,
                    agent_id="child-1",
                    parent_agent_id="parent-session",
                    agent_type="explorer",
                )
            )
        )

        child = resolve_execution_context(
            host="codex",
            session_id="child-1",
            role="subagent",
            parent_agent_id=parent.context_id,
            agent_type="explorer",
            cwd=tmp_path,
        )
        assert child is not None
        binding = read_execution_ticket_context(tmp_path, child)
        assert binding is not None
        assert binding["ticket_id"] == "aaaa"
        assert binding["parent_agent_id"] == parent.context_id
        assert binding["agent_type"] == "explorer"
        assert read_ticket(ticket_path).assignee == parent.context_id
        assert "inherit Kingdom ticket aaaa" in output["hookSpecificOutput"]["additionalContext"]

    def test_explicit_child_ticket_ignores_inherited_context(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        parent, _ = self.setup_parent(tmp_path)
        branch = ensure_branch_layout(tmp_path, "feature/native-agents")
        child_path = branch / "tickets" / "bbbb.md"
        write_ticket(Ticket(id="bbbb", status="open", title="Child ticket"), child_path)

        monkeypatch.setenv("KD_CONTEXT", "parent-session")
        handle_subagent_start(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.SUBAGENT_START,
                session_id="parent-session",
                cwd=tmp_path,
                agent_id="child-1",
                parent_agent_id="parent-session",
                agent_type="explorer",
                ticket_hint="bbbb",
            )
        )

        child = resolve_execution_context(
            prefer_session_id=True,
            host="codex",
            session_id="child-1",
            role="subagent",
            parent_agent_id=parent.context_id,
            agent_type="explorer",
            cwd=tmp_path,
        )
        assert child is not None
        ticket = read_ticket(child_path)
        assert ticket.status == "in_progress"
        assert ticket.assignee is None
        assert read_execution_ticket_context(tmp_path, child)["ticket_id"] == "bbbb"

        handle_subagent_stop(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.SUBAGENT_STOP,
                cwd=tmp_path,
                session_id="parent-session",
                agent_id="child-1",
                parent_agent_id="parent-session",
            )
        )
        assert not read_execution_ticket_context(tmp_path, child)["active"]
        binding = read_execution_ticket_context(tmp_path, parent)
        assert binding["active"] and binding["ticket_id"] == "aaaa"

    def test_identical_child_id_cannot_finish_parent(self, tmp_path: Path) -> None:
        parent, _ = self.setup_parent(tmp_path)
        event = HostEvent(
            host=Host.CODEX,
            kind=EventKind.SUBAGENT_STOP,
            session_id="parent-session",
            agent_id="parent-session",
            parent_agent_id="parent-session",
            cwd=tmp_path,
        )
        handle_subagent_stop(event)
        assert read_execution_ticket_context(tmp_path, parent)["active"]

    def test_reused_child_identity_changes_focus_without_assignment(self, tmp_path: Path) -> None:
        parent, _ = self.setup_parent(tmp_path)
        branch = ensure_branch_layout(tmp_path, "feature/native-agents")
        first_path = branch / "tickets" / "bbbb.md"
        second_path = branch / "tickets" / "cccc.md"
        write_ticket(Ticket(id="bbbb", status="open", title="First child ticket"), first_path)
        write_ticket(Ticket(id="cccc", status="open", title="Second child ticket"), second_path)

        handle_subagent_start(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.SUBAGENT_START,
                session_id="parent-session",
                cwd=tmp_path,
                agent_id="child-1",
                parent_agent_id="parent-session",
                agent_type="explorer",
                ticket_hint="bbbb",
            )
        )
        handle_subagent_start(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.SUBAGENT_START,
                session_id="parent-session",
                cwd=tmp_path,
                agent_id="child-1",
                parent_agent_id="parent-session",
                agent_type="explorer",
                ticket_hint="cccc",
            )
        )

        child = resolve_execution_context(
            host="codex",
            session_id="child-1",
            role="subagent",
            parent_agent_id=parent.context_id,
            agent_type="explorer",
            cwd=tmp_path,
        )
        assert child is not None
        assert read_ticket(first_path).assignee is None
        assert read_ticket(second_path).assignee is None
        assert read_execution_ticket_context(tmp_path, child)["ticket_id"] == "cccc"

    def test_subagent_stop_appends_handoff_and_marks_child_complete(self, tmp_path: Path) -> None:
        parent, ticket_path = self.setup_parent(tmp_path)
        handle_subagent_start(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.SUBAGENT_START,
                session_id="parent-session",
                cwd=tmp_path,
                agent_id="child-1",
                parent_agent_id="parent-session",
                agent_type="explorer",
            )
        )

        assert (
            handle_subagent_stop(
                HostEvent(
                    host=Host.CODEX,
                    kind=EventKind.SUBAGENT_STOP,
                    session_id="parent-session",
                    cwd=tmp_path,
                    agent_id="child-1",
                    parent_agent_id="parent-session",
                    agent_type="explorer",
                )
            )
            == ""
        )

        child = resolve_execution_context(
            host="codex",
            session_id="child-1",
            role="subagent",
            parent_agent_id=parent.context_id,
            agent_type="explorer",
            cwd=tmp_path,
        )
        assert child is not None
        content = ticket_path.read_text(encoding="utf-8")
        assert f"[{compact_context_id(child.context_id)}]" in content
        assert "Native subagent explorer completed" in content
        context = next(item for item in list_execution_contexts(tmp_path) if item["context_id"] == child.context_id)
        assert context["active"] is False
        assert read_ticket(ticket_path).status == "in_progress"

    def test_missing_parent_binding_prompts_for_explicit_start_without_guessing(self, tmp_path: Path) -> None:
        ensure_branch_layout(tmp_path, "feature/native-agents")

        output = json.loads(
            handle_subagent_start(
                HostEvent(
                    host=Host.CODEX,
                    kind=EventKind.SUBAGENT_START,
                    session_id="parent-session",
                    cwd=tmp_path,
                    agent_id="child-1",
                    parent_agent_id="parent-session",
                    agent_type="explorer",
                )
            )
        )

        assert "kd tk start <id>" in output["hookSpecificOutput"]["additionalContext"]
        assert list_execution_contexts(tmp_path) == []


class TestCursorHookAdapter:
    def setup_binding(self, tmp_path: Path, session_id: str = "cursor-parent") -> tuple:
        feature = "feature/cursor-hooks"
        branch = ensure_branch_layout(tmp_path, feature)
        context = resolve_execution_context(host="cursor", session_id=session_id, cwd=tmp_path)
        assert context is not None
        ticket = Ticket(id="cafe", status="in_progress", title="Cursor ticket", assignee=context.context_id)
        ticket_path = branch / "tickets" / "cafe.md"
        write_ticket(ticket, ticket_path)
        record_execution_ticket_context(tmp_path, context, ticket.id, location=f"branch:{branch.name}")
        return context, ticket_path

    def test_session_start_uses_cursor_output_schema(self, tmp_path: Path) -> None:
        output = json.loads(
            handle_session_start(
                HostEvent(host=Host.CURSOR, kind=EventKind.SESSION_START, session_id="cursor-parent", cwd=tmp_path)
            )
        )

        assert "Kingdom:" in output["additional_context"]
        assert output["env"] == {"KD_CONTEXT": "cursor-parent", "KD_HOST": "cursor"}
        assert "hookSpecificOutput" not in output

    def test_prompt_submit_allows_without_claiming_context_injection(self, tmp_path: Path) -> None:
        output = json.loads(
            handle_user_prompt_submit(
                HostEvent(host=Host.CURSOR, kind=EventKind.PROMPT_SUBMIT, session_id="cursor-parent", cwd=tmp_path)
            )
        )

        assert output == {"continue": True}

    def test_shell_log_command_updates_cursor_turn_state(self, tmp_path: Path) -> None:
        handle_user_prompt_submit(
            HostEvent(host=Host.CURSOR, kind=EventKind.PROMPT_SUBMIT, session_id="cursor-parent", cwd=tmp_path)
        )

        handle_post_tool_use(
            HostEvent(
                host=Host.CURSOR,
                kind=EventKind.POST_TOOL_USE,
                session_id="cursor-parent",
                cwd=tmp_path,
                tool_name="Shell",
                command='uv run kd tk log cafe "checkpoint"',
            )
        )

        state = read_turn_state(state_file_for(str(tmp_path), "cursor-parent", "cursor"))
        assert state is not None
        assert state["did_log"] is True

    def test_pre_compact_uses_cursor_user_message(self, tmp_path: Path) -> None:
        self.setup_binding(tmp_path)

        output = json.loads(
            handle_pre_compact(
                HostEvent(
                    host=Host.CURSOR,
                    kind=EventKind.PRE_COMPACT,
                    session_id="cursor-parent",
                    cwd=tmp_path,
                    trigger="auto",
                )
            )
        )

        assert "ticket cafe" in output["user_message"]
        assert "systemMessage" not in output

    def test_subagent_start_records_stable_child_and_allows_spawn(self, tmp_path: Path) -> None:
        parent, ticket_path = self.setup_binding(tmp_path)

        output = json.loads(
            handle_subagent_start(
                HostEvent(
                    host=Host.CURSOR,
                    kind=EventKind.SUBAGENT_START,
                    session_id="cursor-parent",
                    cwd=tmp_path,
                    agent_id="cursor-child",
                    agent_type="explore",
                    parent_agent_id="cursor-parent",
                )
            )
        )

        child = resolve_execution_context(
            host="cursor",
            session_id="cursor-child",
            role="subagent",
            parent_agent_id=parent.context_id,
            agent_type="explore",
            cwd=tmp_path,
        )
        assert child is not None
        assert read_execution_ticket_context(tmp_path, child)["ticket_id"] == "cafe"
        assert read_ticket(ticket_path).assignee == parent.context_id
        assert output == {"permission": "allow"}

    def test_subagent_stop_without_child_id_preserves_recorded_child(self, tmp_path: Path) -> None:
        self.setup_binding(tmp_path)
        handle_subagent_start(
            HostEvent(
                host=Host.CURSOR,
                kind=EventKind.SUBAGENT_START,
                session_id="cursor-parent",
                cwd=tmp_path,
                agent_id="cursor-child",
                agent_type="explore",
                parent_agent_id="cursor-parent",
            )
        )

        output = handle_subagent_stop(
            HostEvent(
                host=Host.CURSOR,
                kind=EventKind.SUBAGENT_STOP,
                session_id="cursor-parent",
                cwd=tmp_path,
                agent_type="explore",
            )
        )

        contexts = list_execution_contexts(tmp_path)
        child = next(context for context in contexts if context.get("session_id") == "cursor-child")
        assert output == ""
        assert child["active"] is True

    def test_session_end_records_checkpoint_without_claiming_visible_output(self, tmp_path: Path) -> None:
        context, _ = self.setup_binding(tmp_path)

        output = handle_session_end(
            HostEvent(
                host=Host.CURSOR,
                kind=EventKind.SESSION_END,
                session_id="cursor-parent",
                cwd=tmp_path,
                reason="completed",
            )
        )

        checkpoint = json.loads(checkpoint_state_file(tmp_path, "cursor", "cursor-parent").read_text())
        stored = next(item for item in list_execution_contexts(tmp_path) if item["context_id"] == context.context_id)
        assert output == ""
        assert checkpoint["ticket_id"] == "cafe"
        assert checkpoint["phase"] == "session handoff"
        assert stored["active"] is False

        handle_session_start(
            HostEvent(host=Host.CURSOR, kind=EventKind.SESSION_START, session_id="cursor-parent", cwd=tmp_path)
        )

        resumed = next(item for item in list_execution_contexts(tmp_path) if item["context_id"] == context.context_id)
        assert resumed["active"] is True

    def test_cursor_stop_does_not_force_a_followup(self, tmp_path: Path) -> None:
        self.setup_binding(tmp_path)
        handle_user_prompt_submit(
            HostEvent(host=Host.CURSOR, kind=EventKind.PROMPT_SUBMIT, session_id="cursor-parent", cwd=tmp_path)
        )
        handle_post_tool_use(
            HostEvent(
                host=Host.CURSOR,
                kind=EventKind.POST_TOOL_USE,
                session_id="cursor-parent",
                cwd=tmp_path,
                tool_name="Edit",
            )
        )

        output = handle_stop(HostEvent(host=Host.CURSOR, kind=EventKind.STOP, session_id="cursor-parent", cwd=tmp_path))

        assert output == ""


class TestTicketCheckpoints:
    def setup_binding(self, tmp_path: Path, ticket_id: str = "aaaa") -> Path:
        feature = "feature/checkpoint"
        branch = ensure_branch_layout(tmp_path, feature)
        context = resolve_execution_context(host="codex", session_id="session-1", cwd=tmp_path)
        assert context is not None
        path = branch / "tickets" / f"{ticket_id}.md"
        write_ticket(Ticket(id=ticket_id, status="in_progress", title="Checkpoint", assignee=context.context_id), path)
        record_execution_ticket_context(tmp_path, context, ticket_id, location=f"branch:{branch.name}")
        return path

    def test_pre_compact_requests_structured_exact_ticket_checkpoint(self, tmp_path: Path) -> None:
        self.setup_binding(tmp_path)
        other = ensure_branch_layout(tmp_path, "feature/checkpoint") / "tickets" / "bbbb.md"
        write_ticket(Ticket(id="bbbb", status="in_progress", title="Unrelated recent ticket"), other)

        output = json.loads(
            handle_pre_compact(
                HostEvent(
                    host=Host.CODEX, kind=EventKind.PRE_COMPACT, session_id="session-1", cwd=tmp_path, trigger="auto"
                )
            )
        )

        message = output["systemMessage"]
        assert "ticket aaaa" in message
        assert "bbbb" not in message
        assert "decisions" in message
        assert "verification" in message
        assert "blockers" in message
        assert "next steps" in message

    def test_repeated_checkpoint_is_idempotent_until_ticket_update(self, tmp_path: Path) -> None:
        ticket_path = self.setup_binding(tmp_path)
        event = HostEvent(
            host=Host.CODEX, kind=EventKind.PRE_COMPACT, session_id="session-1", cwd=tmp_path, trigger="auto"
        )

        assert handle_pre_compact(event)
        assert handle_pre_compact(event) == ""

        handle_post_tool_use(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.POST_TOOL_USE,
                session_id="session-1",
                cwd=tmp_path,
                tool_name="Edit",
                file_paths=(str(ticket_path),),
            )
        )
        assert not checkpoint_state_file(tmp_path, "codex", "session-1").exists()
        assert handle_pre_compact(event)

    def test_checkpoint_requires_log_command_for_exact_ticket(self, tmp_path: Path) -> None:
        self.setup_binding(tmp_path)
        handle_pre_compact(
            HostEvent(host=Host.CODEX, kind=EventKind.PRE_COMPACT, session_id="session-1", cwd=tmp_path, trigger="auto")
        )
        checkpoint_path = checkpoint_state_file(tmp_path, "codex", "session-1")

        handle_post_tool_use(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.POST_TOOL_USE,
                session_id="session-1",
                cwd=tmp_path,
                tool_name="Bash",
                command='uv run kd tk log bbbb "note: aaaa also affected"',
            )
        )

        assert checkpoint_path.exists()

        handle_post_tool_use(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.POST_TOOL_USE,
                session_id="session-1",
                cwd=tmp_path,
                tool_name="Bash",
                command="echo kd tk log aaaa",
            )
        )

        assert checkpoint_path.exists()

        handle_post_tool_use(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.POST_TOOL_USE,
                session_id="session-1",
                cwd=tmp_path,
                tool_name="Bash",
                command="# kd tk log aaaa",
            )
        )

        assert checkpoint_path.exists()

        handle_post_tool_use(
            HostEvent(
                host=Host.CODEX,
                kind=EventKind.POST_TOOL_USE,
                session_id="session-1",
                cwd=tmp_path,
                tool_name="Bash",
                command='uv run kd tk log aaaa "checkpoint complete"',
            )
        )

        assert not checkpoint_path.exists()

    def test_post_compact_and_compact_resume_repeat_pending_request(self, tmp_path: Path) -> None:
        self.setup_binding(tmp_path)
        handle_pre_compact(
            HostEvent(host=Host.CODEX, kind=EventKind.PRE_COMPACT, session_id="session-1", cwd=tmp_path, trigger="auto")
        )

        post = json.loads(
            handle_post_compact(
                HostEvent(
                    host=Host.CODEX, kind=EventKind.POST_COMPACT, session_id="session-1", cwd=tmp_path, trigger="auto"
                )
            )
        )
        resumed = json.loads(
            handle_session_start(
                HostEvent(
                    host=Host.CODEX,
                    kind=EventKind.SESSION_START,
                    session_id="session-1",
                    cwd=tmp_path,
                    source="compact",
                )
            )
        )

        assert "ticket aaaa" in post["systemMessage"]
        assert "ticket aaaa" in resumed["hookSpecificOutput"]["additionalContext"]

    def test_session_end_requests_same_handoff_without_blocking(self, tmp_path: Path) -> None:
        self.setup_binding(tmp_path)
        context = resolve_execution_context(host="codex", session_id="session-1", cwd=tmp_path)
        assert context is not None
        sibling = resolve_execution_context(host="codex", session_id="session-2", cwd=tmp_path)
        assert sibling is not None
        record_execution_ticket_context(tmp_path, sibling, "aaaa", location="branch:feature-checkpoint")

        output = json.loads(
            handle_session_end(
                HostEvent(
                    host=Host.CODEX, kind=EventKind.SESSION_END, session_id="session-1", cwd=tmp_path, reason="other"
                )
            )
        )

        assert "ticket aaaa" in output["systemMessage"]
        assert "continue" not in output
        assert checkpoint_state_file(tmp_path, "codex", "session-1").exists()
        contexts = {item["context_id"]: item for item in list_execution_contexts(tmp_path)}
        assert contexts[context.context_id]["active"] is False
        assert contexts[sibling.context_id]["active"] is True

    def test_session_end_uses_event_identity_over_ambient_context(self, tmp_path: Path) -> None:
        self.setup_binding(tmp_path)
        context = resolve_execution_context(host="codex", session_id="session-1", cwd=tmp_path)
        assert context is not None
        sibling = resolve_execution_context(host="codex", session_id="session-2", cwd=tmp_path)
        assert sibling is not None
        record_execution_ticket_context(tmp_path, sibling, "aaaa", location="branch:feature-checkpoint")

        with patch.dict(os.environ, {"KD_CONTEXT": "session-2", "KD_HOST": "codex"}):
            handle_session_end(
                HostEvent(
                    host=Host.CODEX, kind=EventKind.SESSION_END, session_id="session-1", cwd=tmp_path, reason="other"
                )
            )

        contexts = {item["context_id"]: item for item in list_execution_contexts(tmp_path)}
        assert contexts[context.context_id]["active"] is False
        assert contexts[sibling.context_id]["active"] is True

    def test_session_resume_reactivates_exact_owned_context(self, tmp_path: Path) -> None:
        self.setup_binding(tmp_path)
        context = resolve_execution_context(host="codex", session_id="session-1", cwd=tmp_path)
        assert context is not None
        handle_session_end(
            HostEvent(host=Host.CODEX, kind=EventKind.SESSION_END, session_id="session-1", cwd=tmp_path, reason="other")
        )

        handle_session_start(
            HostEvent(
                host=Host.CODEX, kind=EventKind.SESSION_START, session_id="session-1", cwd=tmp_path, source="resume"
            )
        )

        stored = next(item for item in list_execution_contexts(tmp_path) if item["context_id"] == context.context_id)
        assert stored["active"] is True
        assert "completed_at" not in stored

    def test_session_end_finishes_context_without_eligible_checkpoint(self, tmp_path: Path) -> None:
        ticket_path = self.setup_binding(tmp_path)
        ticket = read_ticket(ticket_path)
        ticket.status = "closed"
        write_ticket(ticket, ticket_path)
        context = resolve_execution_context(host="codex", session_id="session-1", cwd=tmp_path)
        assert context is not None

        assert (
            handle_session_end(
                HostEvent(
                    host=Host.CODEX, kind=EventKind.SESSION_END, session_id="session-1", cwd=tmp_path, reason="other"
                )
            )
            == ""
        )

        assert not checkpoint_state_file(tmp_path, "codex", "session-1").exists()
        stored = next(item for item in list_execution_contexts(tmp_path) if item["context_id"] == context.context_id)
        assert stored["active"] is False

    def test_missing_exact_binding_fails_open_without_branch_guess(self, tmp_path: Path) -> None:
        ensure_branch_layout(tmp_path, "feature/checkpoint")

        assert (
            handle_pre_compact(
                HostEvent(
                    host=Host.CODEX, kind=EventKind.PRE_COMPACT, session_id="session-1", cwd=tmp_path, trigger="auto"
                )
            )
            == ""
        )


# ---------------------------------------------------------------------------
# SessionStart handler
# ---------------------------------------------------------------------------


class TestSessionStart:
    def test_emits_brief_as_additional_context(self) -> None:
        output = handle_session_start(
            HostEvent(host=Host.CLAUDE, kind=EventKind.SESSION_START, session_id="sess-1", cwd=Path("/workspace"))
        )
        parsed = json.loads(output)
        hso = parsed["hookSpecificOutput"]
        assert hso["hookEventName"] == "SessionStart"
        assert "Kingdom:" in hso["additionalContext"]
        assert "owning ticket" in hso["additionalContext"]
        assert "Markdown" in hso["additionalContext"]
        assert "kd tk move" not in hso["additionalContext"]

    def test_emits_on_resume(self) -> None:
        output = handle_session_start(
            HostEvent(
                host=Host.CLAUDE,
                kind=EventKind.SESSION_START,
                session_id="sess-1",
                cwd=Path("/workspace"),
                source="resume",
            )
        )
        parsed = json.loads(output)
        assert "Kingdom:" in parsed["hookSpecificOutput"]["additionalContext"]


# ---------------------------------------------------------------------------
# UserPromptSubmit handler
# ---------------------------------------------------------------------------


class TestUserPromptSubmit:
    def test_emits_reminder_as_additional_context(self, tmp_path: Path) -> None:
        output = handle_user_prompt_submit(
            HostEvent(host=Host.CLAUDE, kind=EventKind.PROMPT_SUBMIT, session_id="sess-1", cwd=tmp_path)
        )
        parsed = json.loads(output)
        hso = parsed["hookSpecificOutput"]
        assert hso["hookEventName"] == "UserPromptSubmit"
        assert "Kingdom:" in hso["additionalContext"]
        assert "owning ticket" in hso["additionalContext"]
        assert "Markdown body" in hso["additionalContext"]
        assert "kd tk move" not in hso["additionalContext"]

    def test_creates_state_file(self, tmp_path: Path) -> None:
        handle_user_prompt_submit(
            HostEvent(host=Host.CLAUDE, kind=EventKind.PROMPT_SUBMIT, session_id="sess-1", cwd=tmp_path)
        )
        sf = state_file_for(str(tmp_path), "sess-1")
        state = json.loads(sf.read_text())
        assert state == {"had_work": False, "did_log": False, "stop_reminded": False}

    def test_resets_state(self, tmp_path: Path) -> None:
        handle_user_prompt_submit(
            HostEvent(host=Host.CLAUDE, kind=EventKind.PROMPT_SUBMIT, session_id="sess-1", cwd=tmp_path)
        )
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE, kind=EventKind.POST_TOOL_USE, session_id="sess-1", cwd=tmp_path, tool_name="Edit"
            )
        )
        sf = state_file_for(str(tmp_path), "sess-1")
        assert json.loads(sf.read_text())["had_work"] is True
        # New submit resets.
        handle_user_prompt_submit(
            HostEvent(host=Host.CLAUDE, kind=EventKind.PROMPT_SUBMIT, session_id="sess-1", cwd=tmp_path)
        )
        assert json.loads(sf.read_text()) == {"had_work": False, "did_log": False, "stop_reminded": False}


# ---------------------------------------------------------------------------
# PostToolUse handler
# ---------------------------------------------------------------------------


class TestPostToolUse:
    def setup_session(self, tmp_path: Path, session_id: str = "sess-1") -> None:
        handle_user_prompt_submit(
            HostEvent(host=Host.CLAUDE, kind=EventKind.PROMPT_SUBMIT, session_id=session_id, cwd=tmp_path)
        )

    def read_state(self, tmp_path: Path, session_id: str = "sess-1") -> dict:
        sf = state_file_for(str(tmp_path), session_id)
        return json.loads(sf.read_text())

    def test_edit_sets_had_work(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE, kind=EventKind.POST_TOOL_USE, session_id="sess-1", cwd=tmp_path, tool_name="Edit"
            )
        )
        assert self.read_state(tmp_path)["had_work"] is True

    def test_write_sets_had_work(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE, kind=EventKind.POST_TOOL_USE, session_id="sess-1", cwd=tmp_path, tool_name="Write"
            )
        )
        assert self.read_state(tmp_path)["had_work"] is True

    def test_web_search_sets_had_work(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE, kind=EventKind.POST_TOOL_USE, session_id="sess-1", cwd=tmp_path, tool_name="WebSearch"
            )
        )
        assert self.read_state(tmp_path)["had_work"] is True

    def test_web_fetch_sets_had_work(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE, kind=EventKind.POST_TOOL_USE, session_id="sess-1", cwd=tmp_path, tool_name="WebFetch"
            )
        )
        assert self.read_state(tmp_path)["had_work"] is True

    def test_read_does_not_set_had_work(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE, kind=EventKind.POST_TOOL_USE, session_id="sess-1", cwd=tmp_path, tool_name="Read"
            )
        )
        assert self.read_state(tmp_path)["had_work"] is False

    def test_bash_does_not_set_had_work(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE,
                kind=EventKind.POST_TOOL_USE,
                session_id="sess-1",
                cwd=tmp_path,
                tool_name="Bash",
                command="ls -la",
            )
        )
        assert self.read_state(tmp_path)["had_work"] is False

    def test_kd_tk_log_sets_did_log(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE,
                kind=EventKind.POST_TOOL_USE,
                session_id="sess-1",
                cwd=tmp_path,
                tool_name="Bash",
                command='kd tk log d4fc "did stuff"',
            )
        )
        assert self.read_state(tmp_path)["did_log"] is True

    def test_kd_ticket_log_sets_did_log(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE,
                kind=EventKind.POST_TOOL_USE,
                session_id="sess-1",
                cwd=tmp_path,
                tool_name="Bash",
                command='kd ticket log d4fc "did stuff"',
            )
        )
        assert self.read_state(tmp_path)["did_log"] is True

    def test_unrelated_bash_does_not_set_did_log(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE,
                kind=EventKind.POST_TOOL_USE,
                session_id="sess-1",
                cwd=tmp_path,
                tool_name="Bash",
                command="pytest",
            )
        )
        assert self.read_state(tmp_path)["did_log"] is False

    def test_no_state_file_fails_open(self, tmp_path: Path) -> None:
        output = handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE, kind=EventKind.POST_TOOL_USE, session_id="sess-1", cwd=tmp_path, tool_name="Edit"
            )
        )
        assert output == ""


# ---------------------------------------------------------------------------
# Stop handler
# ---------------------------------------------------------------------------


class TestStopHandler:
    def create_ticket(
        self,
        tmp_path: Path,
        feature: str,
        ticket_id: str,
        *,
        status: str = "in_progress",
        assignee: str | None = None,
        session_id: str = "sess-1",
    ) -> None:
        branch_dir = ensure_branch_layout(tmp_path, feature)
        if assignee is None:
            context = resolve_execution_context(host="claude", session_id=session_id, cwd=tmp_path)
            assert context is not None
            assignee = context.context_id
        write_ticket(
            Ticket(id=ticket_id, status=status, title=f"Ticket {ticket_id}", body="", assignee=assignee),
            branch_dir / "tickets" / f"{ticket_id}.md",
        )

    def setup_session(self, tmp_path: Path, session_id: str = "sess-1") -> None:
        handle_user_prompt_submit(
            HostEvent(host=Host.CLAUDE, kind=EventKind.PROMPT_SUBMIT, session_id=session_id, cwd=tmp_path)
        )

    def do_work(self, tmp_path: Path, session_id: str = "sess-1") -> None:
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE, kind=EventKind.POST_TOOL_USE, session_id=session_id, cwd=tmp_path, tool_name="Edit"
            )
        )

    def edit_path(self, tmp_path: Path, path: Path, session_id: str = "sess-1") -> None:
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE,
                kind=EventKind.POST_TOOL_USE,
                session_id=session_id,
                cwd=tmp_path,
                tool_name="Edit",
                file_paths=(str(path),),
            )
        )

    def do_log(self, tmp_path: Path, session_id: str = "sess-1") -> None:
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE,
                kind=EventKind.POST_TOOL_USE,
                session_id=session_id,
                cwd=tmp_path,
                tool_name="Bash",
                command='kd tk log d4fc "summary"',
            )
        )

    def bind_ticket(
        self,
        base: Path,
        ticket_id: str,
        *,
        feature: str = "branch-a",
        session_id: str = "sess-1",
        location: str | None = None,
        cwd: Path | None = None,
    ) -> None:
        context = resolve_execution_context(host="claude", session_id=session_id, cwd=cwd or base)
        assert context is not None
        record_execution_ticket_context(base, context, ticket_id, location=location or f"branch:{feature}")

    def create_bound_ticket(self, tmp_path: Path, ticket_id: str, session_id: str = "sess-1") -> None:
        context = resolve_execution_context(host="claude", session_id=session_id, cwd=tmp_path)
        assert context is not None
        self.create_ticket(tmp_path, "branch-a", ticket_id, assignee=context.context_id)
        self.bind_ticket(tmp_path, ticket_id, session_id=session_id)

    @pytest.mark.parametrize("host", [Host.CLAUDE, Host.CODEX])
    def test_stop_reminder_never_blocks_or_requests_continuation(self, tmp_path: Path, host: Host) -> None:
        handle_user_prompt_submit(HostEvent(host=host, kind=EventKind.PROMPT_SUBMIT, session_id="sess-1", cwd=tmp_path))
        handle_post_tool_use(
            HostEvent(host=host, kind=EventKind.POST_TOOL_USE, session_id="sess-1", cwd=tmp_path, tool_name="Edit")
        )
        with patch("kingdom.cli.hook.find_stop_ticket_id", return_value="0042"):
            output = handle_stop(HostEvent(host=host, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        result = json.loads(output)
        assert set(result) == {"systemMessage"}
        assert "0042" in result["systemMessage"]
        assert "kd tk log" not in result["systemMessage"]

    def test_reminds_when_had_work_no_ticket_update(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        self.create_bound_ticket(tmp_path, "0042")
        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        result = json.loads(output)
        assert set(result) == {"systemMessage"}
        assert "ticket 0042" in result["systemMessage"]

    def test_ticket_markdown_only_edit_does_not_block(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.create_bound_ticket(tmp_path, "7e15")
        ticket_path = tmp_path / ".kd" / "branches" / "branch-a" / "tickets" / "7e15.md"
        self.edit_path(tmp_path, ticket_path)

        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))

        assert output == ""

    def test_ticket_markdown_edit_counts_as_log(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.create_bound_ticket(tmp_path, "7e15")
        ticket_path = tmp_path / ".kd" / "branches" / "branch-a" / "tickets" / "7e15.md"
        code_path = tmp_path / "src" / "kingdom" / "cli" / "hook.py"
        self.edit_path(tmp_path, code_path)
        self.edit_path(tmp_path, ticket_path)

        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))

        assert output == ""

    def test_uses_exact_session_ticket(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        self.create_bound_ticket(tmp_path, "9999", session_id="other-session")
        self.create_ticket(tmp_path, "branch-a", "7e15")
        self.bind_ticket(tmp_path, "7e15", feature="branch-a")

        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))

        result = json.loads(output)
        assert "ticket 7e15" in result["systemMessage"]

    def test_reads_execution_ticket_context_from_kd_base(self, tmp_path: Path) -> None:
        kingdom_base = tmp_path / "main"
        worktree = tmp_path / "worktree"
        kingdom_base.mkdir()
        worktree.mkdir()

        self.create_ticket(kingdom_base, "branch-a", "7e15")
        env = {
            "CLAUDE_PROJECT_DIR": str(worktree),
            "KD_BASE": str(kingdom_base),
        }
        with patch.dict(os.environ, env):
            self.setup_session(worktree)
            self.do_work(worktree)
            self.bind_ticket(kingdom_base, "7e15", feature="branch-a", cwd=worktree)

        with patch.dict(os.environ, env):
            output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=worktree))

        result = json.loads(output)
        assert "ticket 7e15" in result["systemMessage"]

    def test_resolves_started_backlog_ticket_context(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        backlog_tickets = backlog_root(tmp_path) / "tickets"
        backlog_tickets.mkdir(parents=True)
        context = resolve_execution_context(host="claude", session_id="sess-1", cwd=tmp_path)
        assert context is not None
        write_ticket(
            Ticket(id="7e15", status="in_progress", title="Backlog ticket", assignee=context.context_id),
            backlog_tickets / "7e15.md",
        )
        ensure_branch_layout(tmp_path, "branch-a")
        self.bind_ticket(tmp_path, "7e15", feature="branch-a", location="backlog")

        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))

        result = json.loads(output)
        assert "ticket 7e15" in result["systemMessage"]

    def test_resolves_started_archived_branch_ticket_context(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        archived_tickets = tmp_path / ".kd" / "archive" / "old-feature" / "tickets"
        archived_tickets.mkdir(parents=True)
        context = resolve_execution_context(host="claude", session_id="sess-1", cwd=tmp_path)
        assert context is not None
        write_ticket(
            Ticket(id="7e15", status="in_progress", title="Archived branch ticket", assignee=context.context_id),
            archived_tickets / "7e15.md",
        )
        ensure_branch_layout(tmp_path, "branch-a")
        self.bind_ticket(tmp_path, "7e15", feature="branch-a", location="archive:old-feature")

        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))

        result = json.loads(output)
        assert "ticket 7e15" in result["systemMessage"]

    def test_ignores_closed_execution_ticket_context(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        self.create_ticket(tmp_path, "branch-a", "7e15", status="closed")
        self.bind_ticket(tmp_path, "7e15", feature="branch-a")

        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        assert output == ""

    def test_legacy_assignee_does_not_hide_execution_ticket_context(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        self.create_ticket(tmp_path, "branch-a", "7e15", assignee="peasant-7e15")
        self.bind_ticket(tmp_path, "7e15", feature="branch-a")

        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        assert "ticket 7e15" in output

    def test_keeps_execution_ticket_context_from_other_feature(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        self.create_ticket(tmp_path, "branch-a", "7e15")
        ensure_branch_layout(tmp_path, "branch-b")
        self.bind_ticket(tmp_path, "7e15", feature="branch-a")

        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        assert "ticket 7e15" in output

    def test_execution_ticket_context_is_isolated(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path, session_id="sess-a")
        self.setup_session(tmp_path, session_id="sess-b")
        self.do_work(tmp_path, session_id="sess-a")
        self.do_work(tmp_path, session_id="sess-b")
        self.create_ticket(tmp_path, "branch-a", "aaaa", session_id="sess-a")
        self.create_ticket(tmp_path, "branch-b", "bbbb", session_id="sess-b")
        self.bind_ticket(tmp_path, "aaaa", feature="branch-a", session_id="sess-a")
        self.bind_ticket(tmp_path, "bbbb", feature="branch-b", session_id="sess-b")

        output_a = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-a", cwd=tmp_path))
        output_b = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-b", cwd=tmp_path))

        assert "ticket aaaa" in json.loads(output_a)["systemMessage"]
        assert "ticket bbbb" in json.loads(output_b)["systemMessage"]

    def test_allows_when_did_log(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.create_bound_ticket(tmp_path, "7e15")
        self.do_work(tmp_path)
        self.do_log(tmp_path)
        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        assert output == ""

    def test_allows_when_no_work(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.create_bound_ticket(tmp_path, "7e15")
        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        assert output == ""

    def test_allows_when_stop_hook_active(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.create_bound_ticket(tmp_path, "7e15")
        self.do_work(tmp_path)
        output = handle_stop(
            HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path, stop_hook_active=True)
        )
        assert output == ""

    def test_no_state_file_fails_open(self, tmp_path: Path) -> None:
        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        assert output == ""

    def test_no_active_ticket_passes_through(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        assert output == ""

    def test_active_ticket_reminder_uses_real_id(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        self.create_bound_ticket(tmp_path, "a1b2")
        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        result = json.loads(output)
        assert set(result) == {"systemMessage"}
        assert "ticket a1b2" in result["systemMessage"]
        assert "<" not in result["systemMessage"]

    def test_mid_turn_ticket_accept_reminds_at_stop(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)
        self.create_bound_ticket(tmp_path, "0240")
        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        result = json.loads(output)
        assert set(result) == {"systemMessage"}
        assert "ticket 0240" in result["systemMessage"]

    def test_second_stop_same_turn_does_not_loop(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path)
        self.do_work(tmp_path)

        self.create_bound_ticket(tmp_path, "0042")
        first_output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))
        second_output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-1", cwd=tmp_path))

        assert set(json.loads(first_output)) == {"systemMessage"}
        assert second_output == ""

    # --- Multi-agent isolation ---

    def test_separate_sessions_no_cross_blocking(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path, session_id="sess-a")
        self.setup_session(tmp_path, session_id="sess-b")
        self.do_work(tmp_path, session_id="sess-a")
        # Session B should receive no reminder.
        output_b = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-b", cwd=tmp_path))
        assert output_b == ""
        # Session A should receive an advisory reminder.
        self.create_bound_ticket(tmp_path, "0099", session_id="sess-a")
        output_a = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="sess-a", cwd=tmp_path))
        result = json.loads(output_a)
        assert set(result) == {"systemMessage"}

    def test_sessions_have_independent_state(self, tmp_path: Path) -> None:
        self.setup_session(tmp_path, session_id="sess-a")
        self.setup_session(tmp_path, session_id="sess-b")
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE, kind=EventKind.POST_TOOL_USE, session_id="sess-a", cwd=tmp_path, tool_name="Write"
            )
        )
        handle_post_tool_use(
            HostEvent(
                host=Host.CLAUDE,
                kind=EventKind.POST_TOOL_USE,
                session_id="sess-b",
                cwd=tmp_path,
                tool_name="Bash",
                command='kd tk log x "y"',
            )
        )
        sf_a = state_file_for(str(tmp_path), "sess-a")
        sf_b = state_file_for(str(tmp_path), "sess-b")
        assert json.loads(sf_a.read_text()) == {"had_work": True, "did_log": False, "stop_reminded": False}
        assert json.loads(sf_b.read_text()) == {"had_work": False, "did_log": True, "stop_reminded": False}

    def test_same_session_identifier_is_isolated_between_hosts(self, tmp_path: Path) -> None:
        for host in (Host.CLAUDE, Host.CODEX, Host.CURSOR):
            event = HostEvent(host=host, kind=EventKind.PROMPT_SUBMIT, session_id="shared-session", cwd=tmp_path)
            handle_user_prompt_submit(event)

        turn_states = list((tmp_path / ".kd" / "runtime").glob("turn-*.json"))
        assert len(turn_states) == 3

    def test_stale_state_does_not_block_new_session(self, tmp_path: Path) -> None:
        runtime = tmp_path / ".kd" / "runtime"
        runtime.mkdir(parents=True)
        stale = runtime / "turn-old-session.json"
        stale.write_text(json.dumps({"had_work": True, "did_log": False}))
        self.setup_session(tmp_path, session_id="new-session")
        output = handle_stop(HostEvent(host=Host.CLAUDE, kind=EventKind.STOP, session_id="new-session", cwd=tmp_path))
        assert output == ""


# ---------------------------------------------------------------------------
# CLI integration — kd hook run
# ---------------------------------------------------------------------------


class TestHookRunCLI:
    """Test the kd hook run command via CLI runner."""

    def test_claude_session_start_persists_host_context_over_parent_codex(self, tmp_path: Path) -> None:
        env_file = tmp_path / "claude-session.env"
        env_file.touch()
        environment = {
            "CLAUDE_ENV_FILE": str(env_file),
            "CLAUDE_PROJECT_DIR": str(tmp_path),
            "CODEX_THREAD_ID": "parent-codex-thread",
        }

        with patch.dict(os.environ, environment, clear=True):
            result = runner.invoke(
                app,
                ["hook", "run"],
                input=json.dumps(
                    {
                        "hook_event_name": "SessionStart",
                        "session_id": "claude-session",
                        "cwd": str(tmp_path),
                    }
                ),
            )

        assert result.exit_code == 0
        assert env_file.read_text().splitlines() == [
            "export KD_CONTEXT=claude-session",
            "export KD_HOST=claude",
        ]

    def test_claude_environment_write_failure_warns_and_fails_open(self, tmp_path: Path) -> None:
        missing_parent = tmp_path / "missing" / "claude-session.env"
        with patch.dict(os.environ, {"CLAUDE_ENV_FILE": str(missing_parent)}, clear=True):
            result = runner.invoke(
                app,
                ["hook", "run", "--host", "claude"],
                input=json.dumps(
                    {
                        "hook_event_name": "SessionStart",
                        "session_id": "claude-session",
                        "cwd": str(tmp_path),
                    }
                ),
            )

        assert result.exit_code == 0
        output = json.loads(result.output)
        assert "could not persist the Claude session identity" in output["hookSpecificOutput"]["additionalContext"]

    def test_session_start_via_cli(self) -> None:
        result = runner.invoke(
            app,
            ["hook", "run", "--host", "claude"],
            input='{"hook_event_name":"SessionStart","session_id":"s1","cwd":"/workspace"}',
        )
        assert result.exit_code == 0
        parsed = json.loads(result.output.strip())
        assert "Kingdom:" in parsed["hookSpecificOutput"]["additionalContext"]

    def test_user_prompt_submit_via_cli(self, tmp_path: Path) -> None:
        result = runner.invoke(
            app,
            ["hook", "run", "--host", "claude"],
            input=json.dumps(
                {
                    "hook_event_name": "UserPromptSubmit",
                    "session_id": "s1",
                    "cwd": str(tmp_path),
                }
            ),
        )
        assert result.exit_code == 0
        parsed = json.loads(result.output.strip())
        assert "Kingdom:" in parsed["hookSpecificOutput"]["additionalContext"]

    def test_user_prompt_uses_claude_project_directory(self, tmp_path: Path) -> None:
        with patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(tmp_path)}):
            result = runner.invoke(
                app,
                ["hook", "run", "--host", "claude"],
                input=json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "sess-1"}),
            )
        assert result.exit_code == 0, result.output
        state = json.loads(state_file_for(str(tmp_path), "sess-1").read_text())
        assert state == {"had_work": False, "did_log": False, "stop_reminded": False}

    def test_unknown_event_silent(self) -> None:
        result = runner.invoke(app, ["hook", "run"], input='{"hook_event_name": "Notification"}')
        assert result.exit_code == 0
        assert result.output.strip() == ""

    def test_empty_input_silent(self) -> None:
        result = runner.invoke(app, ["hook", "run"], input="{}")
        assert result.exit_code == 0
        assert result.output.strip() == ""

    def test_bypass_skips_all(self) -> None:
        with patch.dict(os.environ, {"KD_HOOK_BYPASS": "1"}):
            result = runner.invoke(app, ["hook", "run"], input='{"hook_event_name": "SessionStart"}')
        assert result.exit_code == 0
        assert result.output.strip() == ""

    def test_bad_json_fails_open(self) -> None:
        result = runner.invoke(app, ["hook", "run"], input="not json at all")
        assert result.exit_code == 0
        assert result.output.strip() == ""

    def test_stop_no_state_via_cli(self, tmp_path: Path) -> None:
        with patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(tmp_path)}):
            result = runner.invoke(
                app,
                ["hook", "run"],
                input='{"hook_event_name": "Stop", "session_id": "s1", "stop_hook_active": false}',
            )
        assert result.exit_code == 0
        assert result.output.strip() == ""

    def test_supported_observational_lifecycle_events_are_silent(self, tmp_path: Path) -> None:
        for event_name in ("SessionEnd", "PreCompact", "PostCompact", "SubagentStop"):
            payload: dict[str, object] = {
                "hook_event_name": event_name,
                "session_id": "s1",
                "cwd": str(tmp_path),
            }
            if event_name.startswith("Subagent"):
                payload["subagent_id"] = "child-1"

            result = runner.invoke(app, ["hook", "run", "--host", "claude"], input=json.dumps(payload))
            assert result.exit_code == 0
            assert result.output.strip() == ""

    def test_subagent_start_explains_missing_parent_binding(self, tmp_path: Path) -> None:
        result = runner.invoke(
            app,
            ["hook", "run", "--host", "claude"],
            input=json.dumps(
                {
                    "hook_event_name": "SubagentStart",
                    "session_id": "s1",
                    "subagent_id": "child-1",
                    "cwd": str(tmp_path),
                }
            ),
        )

        assert result.exit_code == 0
        assert "kd tk start" in json.loads(result.output)["hookSpecificOutput"]["additionalContext"]


# ---------------------------------------------------------------------------
# Turn-state helpers
# ---------------------------------------------------------------------------


class TestTurnStateHelpers:
    def test_read_turn_state_missing(self, tmp_path: Path) -> None:
        assert read_turn_state(tmp_path / "nope.json") is None

    def test_read_turn_state_valid(self, tmp_path: Path) -> None:
        f = tmp_path / "state.json"
        f.write_text('{"had_work": true, "did_log": false}')
        assert read_turn_state(f) == {"had_work": True, "did_log": False}

    def test_read_turn_state_corrupt(self, tmp_path: Path) -> None:
        f = tmp_path / "state.json"
        f.write_text("not json")
        assert read_turn_state(f) is None

    def test_write_turn_state(self, tmp_path: Path) -> None:
        f = tmp_path / "state.json"
        write_turn_state(f, {"had_work": False, "did_log": True})
        assert json.loads(f.read_text()) == {"had_work": False, "did_log": True}
