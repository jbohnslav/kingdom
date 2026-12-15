"""Tests for kingdom.state module - branch name normalization and path functions."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest

from kingdom.state import (
    archive_root,
    backlog_root,
    branch_root,
    branches_root,
    ensure_base_layout,
    execution_context_path,
    find_project_root,
    flock,
    list_execution_contexts,
    normalize_branch_name,
    prune_stale_execution_contexts,
    read_execution_ticket_context,
    record_execution_ticket_context,
    resolve_execution_context,
    state_root,
)


class TestNormalizeBranchName:
    """Tests for normalize_branch_name function."""

    def test_slash_to_dash(self) -> None:
        """Slashes are converted to dashes."""
        assert normalize_branch_name("feature/oauth-refresh") == "feature-oauth-refresh"

    def test_lowercase(self) -> None:
        """Uppercase letters are converted to lowercase."""
        assert normalize_branch_name("JRB/Fix-Bug") == "jrb-fix-bug"

    def test_no_double_dashes(self) -> None:
        """Multiple consecutive dashes are collapsed to single dash."""
        assert normalize_branch_name("my--branch") == "my-branch"

    def test_multiple_slashes(self) -> None:
        """Multiple slashes result in single dashes."""
        assert normalize_branch_name("a/b/c") == "a-b-c"

    def test_slash_and_double_dash_combo(self) -> None:
        """Combined slashes and double dashes are handled."""
        assert normalize_branch_name("feat//test--name") == "feat-test-name"

    def test_trailing_slash(self) -> None:
        """Trailing slashes don't result in trailing dashes."""
        assert normalize_branch_name("branch/") == "branch"

    def test_leading_slash(self) -> None:
        """Leading slashes don't result in leading dashes."""
        assert normalize_branch_name("/branch") == "branch"

    def test_non_ascii_removed(self) -> None:
        """Non-ASCII characters are removed."""
        assert normalize_branch_name("café-feature") == "cafe-feature"

    def test_unicode_normalization(self) -> None:
        """Unicode characters are normalized to ASCII equivalents."""
        assert normalize_branch_name("résumé") == "resume"

    def test_special_characters_to_dash(self) -> None:
        """Special characters are converted to dashes."""
        assert normalize_branch_name("feature_name") == "feature-name"
        assert normalize_branch_name("feature.name") == "feature-name"
        assert normalize_branch_name("feature@name") == "feature-name"

    def test_numbers_preserved(self) -> None:
        """Numbers are preserved in branch names."""
        assert normalize_branch_name("feature-123") == "feature-123"
        assert normalize_branch_name("v2/release") == "v2-release"

    def test_simple_name_unchanged(self) -> None:
        """Simple lowercase alphanumeric names are unchanged."""
        assert normalize_branch_name("main") == "main"
        assert normalize_branch_name("develop") == "develop"

    def test_empty_after_normalization(self) -> None:
        """Edge case: name that becomes empty after normalization raises ValueError."""
        import pytest

        with pytest.raises(ValueError, match="normalizes to empty"):
            normalize_branch_name("///")
        with pytest.raises(ValueError, match="normalizes to empty"):
            normalize_branch_name("---")

    def test_mixed_case_with_numbers(self) -> None:
        """Mixed case with numbers."""
        assert normalize_branch_name("Feature123/BugFix456") == "feature123-bugfix456"


class TestBranchesRoot:
    """Tests for branches_root function."""

    def test_returns_correct_path(self, tmp_path: Path) -> None:
        """branches_root returns .kd/branches/ path."""
        result = branches_root(tmp_path)
        assert result == tmp_path / ".kd" / "branches"

    def test_relative_to_state_root(self, tmp_path: Path) -> None:
        """branches_root is a child of state_root."""
        result = branches_root(tmp_path)
        assert result.parent == state_root(tmp_path)


class TestBranchRoot:
    """Tests for branch_root function."""

    def test_normalizes_branch_name(self, tmp_path: Path) -> None:
        """branch_root normalizes the branch name."""
        result = branch_root(tmp_path, "feature/oauth-refresh")
        assert result == tmp_path / ".kd" / "branches" / "feature-oauth-refresh"

    def test_with_uppercase(self, tmp_path: Path) -> None:
        """branch_root handles uppercase branch names."""
        result = branch_root(tmp_path, "JRB/Fix-Bug")
        assert result == tmp_path / ".kd" / "branches" / "jrb-fix-bug"

    def test_simple_branch(self, tmp_path: Path) -> None:
        """branch_root works with simple branch names."""
        result = branch_root(tmp_path, "main")
        assert result == tmp_path / ".kd" / "branches" / "main"


class TestBacklogRoot:
    """Tests for backlog_root function."""

    def test_returns_correct_path(self, tmp_path: Path) -> None:
        """backlog_root returns .kd/backlog/ path."""
        result = backlog_root(tmp_path)
        assert result == tmp_path / ".kd" / "backlog"

    def test_relative_to_state_root(self, tmp_path: Path) -> None:
        """backlog_root is a child of state_root."""
        result = backlog_root(tmp_path)
        assert result.parent == state_root(tmp_path)


class TestArchiveRoot:
    """Tests for archive_root function."""

    def test_returns_correct_path(self, tmp_path: Path) -> None:
        """archive_root returns .kd/archive/ path."""
        result = archive_root(tmp_path)
        assert result == tmp_path / ".kd" / "archive"

    def test_relative_to_state_root(self, tmp_path: Path) -> None:
        """archive_root is a child of state_root."""
        result = archive_root(tmp_path)
        assert result.parent == state_root(tmp_path)


class TestExecutionContext:
    def test_explicit_context_takes_precedence(self) -> None:
        env = {
            "KD_CONTEXT": "explicit-session",
            "CODEX_THREAD_ID": "codex-thread",
            "TERM_SESSION_ID": "terminal-session",
        }
        with patch.dict(os.environ, env, clear=True):
            context = resolve_execution_context(host="codex", session_id="hook-session")

        assert context is not None
        assert context.host == "codex"
        assert context.session_id == "explicit-session"
        assert context.source == "KD_CONTEXT"
        assert context.context_id.startswith("codex:")

    def test_hook_session_takes_precedence_over_codex_and_terminal(self) -> None:
        env = {"CODEX_THREAD_ID": "codex-thread", "TERM_SESSION_ID": "terminal-session"}
        with patch.dict(os.environ, env, clear=True):
            context = resolve_execution_context(host="claude", session_id="hook-session")

        assert context is not None
        assert context.host == "claude"
        assert context.session_id == "hook-session"
        assert context.source == "hook"

    def test_codex_thread_precedes_terminal_fallback(self) -> None:
        env = {"CODEX_THREAD_ID": "codex-thread", "TERM_SESSION_ID": "terminal-session"}
        with patch.dict(os.environ, env, clear=True):
            context = resolve_execution_context()

        assert context is not None
        assert context.host == "codex"
        assert context.session_id == "codex-thread"
        assert context.source == "CODEX_THREAD_ID"

    def test_terminal_identity_is_the_final_fallback(self) -> None:
        with patch.dict(os.environ, {"TMUX_PANE": "%7"}, clear=True):
            context = resolve_execution_context()

        assert context is not None
        assert context.host == "terminal"
        assert context.session_id == "TMUX_PANE:%7"
        assert context.source == "TMUX_PANE"

    def test_missing_identity_returns_none(self) -> None:
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("os.ttyname", side_effect=OSError),
        ):
            assert resolve_execution_context() is None

    def test_rejects_prompt_like_explicit_context(self) -> None:
        with (
            patch.dict(os.environ, {"KD_CONTEXT": "first line\nsecond line"}, clear=True),
            pytest.raises(ValueError, match="single-line identifier"),
        ):
            resolve_execution_context()

    def test_records_atomic_human_readable_ticket_binding(self, tmp_path: Path) -> None:
        ensure_base_layout(tmp_path)
        now = datetime(2026, 8, 2, 15, 30, tzinfo=UTC)
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "thread-123"}, clear=True):
            context = resolve_execution_context(cwd=tmp_path, now=now)

        assert context is not None
        record_execution_ticket_context(
            tmp_path,
            context,
            "abcd",
            feature="feature/context",
            location="branch:feature-context",
        )

        path = execution_context_path(tmp_path, context)
        assert path.name.startswith("codex-")
        assert not list(path.parent.glob("*.tmp"))
        assert read_execution_ticket_context(tmp_path, context) == {
            "active": True,
            "agent_type": None,
            "context_id": context.context_id,
            "cwd": str(tmp_path),
            "feature": "feature-context",
            "host": "codex",
            "last_seen": "2026-08-02T15:30:00+00:00",
            "location": "branch:feature-context",
            "parent_agent_id": None,
            "role": "agent",
            "schema_version": 1,
            "session_id": "thread-123",
            "source": "CODEX_THREAD_ID",
            "ticket_id": "abcd",
        }

    def test_context_bindings_are_isolated(self, tmp_path: Path) -> None:
        ensure_base_layout(tmp_path)
        with patch.dict(os.environ, {"KD_CONTEXT": "first"}, clear=True):
            first = resolve_execution_context(host="codex", cwd=tmp_path)
        with patch.dict(os.environ, {"KD_CONTEXT": "second"}, clear=True):
            second = resolve_execution_context(host="codex", cwd=tmp_path)

        assert first is not None
        assert second is not None
        record_execution_ticket_context(tmp_path, first, "aaaa", feature="feature/context")
        record_execution_ticket_context(tmp_path, second, "bbbb", feature="feature/context")

        assert read_execution_ticket_context(tmp_path, first)["ticket_id"] == "aaaa"
        assert read_execution_ticket_context(tmp_path, second)["ticket_id"] == "bbbb"

    def test_record_waits_for_the_context_mutation_lock(self, tmp_path: Path) -> None:
        ensure_base_layout(tmp_path)
        with patch.dict(os.environ, {"KD_CONTEXT": "shared"}, clear=True):
            context = resolve_execution_context(host="codex", cwd=tmp_path)
        assert context is not None
        path = execution_context_path(tmp_path, context)
        lock_path = path.parent / f".{path.name}.lock"
        started = Event()
        finished = Event()

        def record() -> None:
            started.set()
            record_execution_ticket_context(tmp_path, context, "new-ticket", feature="feature/context")
            finished.set()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with flock(lock_path):
                future = pool.submit(record)
                assert started.wait(timeout=2)
                assert not finished.wait(timeout=0.2)
            future.result(timeout=2)

        assert read_execution_ticket_context(tmp_path, context)["ticket_id"] == "new-ticket"

    def test_prune_rechecks_a_stale_context_after_acquiring_its_lock(self, tmp_path: Path) -> None:
        stale_time = datetime(2026, 1, 1, tzinfo=UTC)
        fresh_time = datetime(2026, 1, 3, tzinfo=UTC)
        with patch.dict(os.environ, {"KD_CONTEXT": "refreshed-context"}, clear=True):
            stale_context = resolve_execution_context(host="codex", cwd=tmp_path, now=stale_time)
            fresh_context = resolve_execution_context(host="codex", cwd=tmp_path, now=fresh_time)
        assert stale_context is not None
        assert fresh_context is not None
        record_execution_ticket_context(tmp_path, stale_context, "shared", feature="feature/context")
        stale_snapshot = list_execution_contexts(
            tmp_path,
            feature="feature/context",
            stale_after=timedelta(hours=1),
            now=fresh_time,
        )

        def snapshot_then_refresh(*args, **kwargs):
            record_execution_ticket_context(tmp_path, fresh_context, "shared", feature="feature/context")
            return stale_snapshot

        with patch("kingdom.state.list_execution_contexts", side_effect=snapshot_then_refresh):
            removed = prune_stale_execution_contexts(
                tmp_path,
                feature="feature/context",
                stale_after=timedelta(hours=1),
                now=fresh_time,
            )

        assert removed == []
        assert read_execution_ticket_context(tmp_path, fresh_context)["last_seen"] == fresh_time.isoformat()


class TestFindProjectRoot:
    """Tests for find_project_root discovery logic."""

    def test_cwd_with_kd_dir(self, tmp_path: Path) -> None:
        """Finds .kd/ in cwd (fast path)."""
        (tmp_path / ".kd").mkdir()
        with patch("kingdom.state.Path.cwd", return_value=tmp_path):
            assert find_project_root() == tmp_path

    def test_walks_parent_directories(self, tmp_path: Path) -> None:
        """Finds .kd/ by walking parent directories."""
        (tmp_path / ".kd").mkdir()
        subdir = tmp_path / "src" / "kingdom"
        subdir.mkdir(parents=True)
        with patch("kingdom.state.Path.cwd", return_value=subdir):
            assert find_project_root() == tmp_path

    def test_kd_base_env_overrides(self, tmp_path: Path) -> None:
        """KD_BASE env var takes priority over cwd."""
        kd_base_dir = tmp_path / "override"
        kd_base_dir.mkdir()
        (kd_base_dir / ".kd").mkdir()
        # cwd also has .kd/ but KD_BASE should win
        cwd_dir = tmp_path / "cwd"
        cwd_dir.mkdir()
        (cwd_dir / ".kd").mkdir()
        with (
            patch.dict("os.environ", {"KD_BASE": str(kd_base_dir)}),
            patch("kingdom.state.Path.cwd", return_value=cwd_dir),
        ):
            assert find_project_root() == kd_base_dir

    def test_kd_base_invalid_path_raises(self, tmp_path: Path) -> None:
        """KD_BASE pointing to a dir without .kd/ raises with the bad path."""
        bad_path = tmp_path / "no-kd-here"
        bad_path.mkdir()
        with (
            patch.dict("os.environ", {"KD_BASE": str(bad_path)}),
            pytest.raises(ValueError, match=str(bad_path)),
        ):
            find_project_root()

    def test_no_kd_anywhere_raises(self, tmp_path: Path) -> None:
        """Missing .kd/ everywhere raises with clear message."""
        empty = tmp_path / "empty"
        empty.mkdir()
        with (
            patch.dict("os.environ", {}, clear=True),
            patch("kingdom.state.Path.cwd", return_value=empty),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value.returncode = 1
            mock_run.return_value.stdout = ""
            with pytest.raises(ValueError, match="kd tk create"):
                find_project_root()
