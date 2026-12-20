import json
import os
import subprocess
import tomllib
from pathlib import Path
from unittest.mock import patch

import pytest
from click import unstyle
from legacy import ensure_branch_layout
from typer.testing import CliRunner

import kingdom.cli.display as display_mod
from kingdom.cli import app
from kingdom.cli.config import AgentRuntimeCheck
from kingdom.cli.helpers import verbose_echo, write_skill_bundle
from kingdom.cli.upgrade import InstalledCLI
from kingdom.state import ensure_base_layout

runner = CliRunner()


@pytest.fixture(autouse=True)
def mock_doctor_model_check(tmp_path, monkeypatch):
    isolated_project = tmp_path / "project"
    ensure_base_layout(isolated_project)
    monkeypatch.chdir(isolated_project)
    runtime = AgentRuntimeCheck(status="available", version="provider-cli 1.0")
    with (
        patch("kingdom.cli.check_agent_model", return_value=("unchecked", None)),
        patch("kingdom.cli.check_agent_runtime", return_value=runtime),
    ):
        yield


# ---------------------------------------------------------------------------
# Smoke tests — verify kingdom.cli.__init__ wiring
# ---------------------------------------------------------------------------


class TestCliWiring:
    """Verify sub-apps are mounted on the top-level Typer app."""

    def test_subcommands_registered(self) -> None:
        """All expected sub-apps are reachable from the top-level app."""
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        for cmd in ("council", "config", "plugin", "ticket", "update"):
            assert cmd in result.output, f"{cmd} not in --help output"

        assert "│ design " not in result.output
        assert "│ hook " not in result.output
        for hidden_command in ("hook", "tk"):
            hidden_result = runner.invoke(app, [hidden_command, "--help"])
            assert hidden_result.exit_code == 0

    def test_retained_power_tools_are_reachable(self) -> None:
        for command in (
            ["council", "--help"],
            ["council", "chat", "--help"],
            ["tk", "pull", "--help"],
        ):
            result = runner.invoke(app, command)
            assert result.exit_code == 0, result.output

    def test_root_help_teaches_ticket_loop_and_concurrent_contexts(self) -> None:
        result = runner.invoke(app, ["--help"])
        output = unstyle(result.output)
        normalized = " ".join(output.split())

        assert result.exit_code == 0
        assert "kd tk create" in normalized
        assert "kd tk start" in normalized
        assert "kd status" in normalized
        for command in ("start", "design", "lord", "peasant"):
            assert runner.invoke(app, [command, "--help"]).exit_code != 0

    def test_version_option_matches_package_metadata(self) -> None:
        manifest = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())

        result = runner.invoke(app, ["--version"])

        assert result.exit_code == 0, result.output
        assert result.output.strip() == f"kd {manifest['project']['version']}"


def test_doctor_all_installed(tmp_path: Path) -> None:
    """Test doctor command when all CLIs are installed."""
    with (
        patch("kingdom.cli.check_config", return_value=(True, None)),
        patch("kingdom.cli.Path.home", return_value=tmp_path),
    ):
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0
        assert "✓" in result.output
        assert "claude" in result.output
        assert "codex" in result.output
        assert "version: provider-cli 1.0" in result.output


def test_doctor_missing_cli() -> None:
    """Test doctor command when a CLI is missing."""

    def mock_check(agent):
        if agent.backend == "codex":
            return AgentRuntimeCheck(status="missing", error="Command not found", recovery=agent.install_hint)
        return AgentRuntimeCheck(status="available", version="provider-cli 1.0")

    with (
        patch("kingdom.cli.check_agent_runtime", side_effect=mock_check),
        patch("kingdom.cli.check_config", return_value=(True, None)),
    ):
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 1
        assert "✗" in result.output
        assert "Issues found:" in result.output
        assert "npm install -g @openai/codex" in result.output


def test_check_agent_model_validates_codex_catalog() -> None:
    from kingdom.agent import resolve_agent
    from kingdom.cli.config import check_agent_model
    from kingdom.config import AgentDef

    agent = resolve_agent("worker", AgentDef(backend="codex", model="gpt-5.6-luna", effort="medium"))
    catalog = {
        "models": [
            {
                "slug": "gpt-5.6-luna",
                "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}],
            }
        ]
    }
    result = subprocess.CompletedProcess(["codex", "debug", "models"], 0, stdout=json.dumps(catalog), stderr="")
    with patch("kingdom.cli.config.subprocess.run", return_value=result):
        status, error = check_agent_model(agent)

    assert status == "available"
    assert error is None


def test_check_agent_model_rejects_unsupported_codex_effort() -> None:
    from kingdom.agent import resolve_agent
    from kingdom.cli.config import check_agent_model
    from kingdom.config import AgentDef

    agent = resolve_agent("worker", AgentDef(backend="codex", model="gpt-5.6-luna", effort="ultra"))
    catalog = {
        "models": [
            {
                "slug": "gpt-5.6-luna",
                "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}],
            }
        ]
    }
    result = subprocess.CompletedProcess(["codex", "debug", "models"], 0, stdout=json.dumps(catalog), stderr="")
    with patch("kingdom.cli.config.subprocess.run", return_value=result):
        status, error = check_agent_model(agent)

    assert status == "unavailable"
    assert "does not support effort 'ultra'" in error


def test_doctor_shows_actual_cli_probe_error(tmp_path: Path) -> None:
    def mock_check(agent):
        if agent.backend == "codex":
            return AgentRuntimeCheck(
                status="version_failed",
                error="Version probe timed out",
                recovery="Reinstall Codex CLI, then run `kd doctor`.",
            )
        return AgentRuntimeCheck(status="available", version="provider-cli 1.0")

    with (
        patch("kingdom.cli.check_agent_runtime", side_effect=mock_check),
        patch("kingdom.cli.check_config", return_value=(True, None)),
        patch("kingdom.cli.Path.home", return_value=tmp_path),
    ):
        result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 1
    assert "codex" in result.output
    assert "Version probe timed out" in result.output


def test_doctor_json_output(tmp_path: Path) -> None:
    """Test doctor command with --json flag."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    with (
        patch("kingdom.cli.check_config", return_value=(True, None)),
        patch("kingdom.config.state_root", return_value=kd_dir),
        patch("kingdom.state.state_root", return_value=kd_dir),
        patch("kingdom.cli.Path.home", return_value=tmp_path),
    ):
        result = runner.invoke(app, ["doctor", "--json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["agents"]["claude"]["installed"] is True
        assert data["agents"]["codex"]["installed"] is True
        assert data["agents"]["claude"]["status"] == "available"
        assert data["agents"]["claude"]["version"] == "provider-cli 1.0"
        assert data["agents"]["claude"]["model"] == "inherited"
        assert data["agents"]["claude"]["model_source"] == "provider"
        assert data["agents"]["claude"]["effort"] == "inherited"
        assert data["agents"]["claude"]["effort_source"] == "provider"
        assert data["config"]["valid"] is True


def test_doctor_json_reports_pinned_model_and_effort(tmp_path) -> None:
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    config = {
        "agents": {"claude": {"backend": "claude_code", "model": "opus", "effort": "high"}},
        "council": {"members": ["claude"]},
    }
    (kd_dir / "config.json").write_text(json.dumps(config))

    with (
        patch("kingdom.config.state_root", return_value=kd_dir),
        patch("kingdom.state.state_root", return_value=kd_dir),
        patch("kingdom.cli.Path.home", return_value=tmp_path),
    ):
        result = runner.invoke(app, ["doctor", "--json"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["config"]["source"] == str(kd_dir / "config.json")
    assert data["config"]["council_members"] == [{"name": "claude", "backend": "claude_code"}]
    assert data["agents"]["claude"]["backend"] == "claude_code"
    assert data["agents"]["claude"]["model"] == "opus"
    assert data["agents"]["claude"]["model_source"] == "configured"
    assert data["agents"]["claude"]["effort"] == "high"


def test_doctor_json_with_missing() -> None:
    """Test doctor JSON output with missing CLI."""

    def mock_check(agent):
        if agent.backend == "codex":
            return AgentRuntimeCheck(status="missing", error="Command not found", recovery=agent.install_hint)
        return AgentRuntimeCheck(status="available", version="provider-cli 1.0")

    with (
        patch("kingdom.cli.check_agent_runtime", side_effect=mock_check),
        patch("kingdom.cli.check_config", return_value=(True, None)),
    ):
        result = runner.invoke(app, ["doctor", "--json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["agents"]["codex"]["installed"] is False
        assert data["agents"]["codex"]["error"] == "Command not found"


def test_doctor_invalid_config(tmp_path) -> None:
    """Test doctor reports config errors without crashing."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    (kd_dir / "config.json").write_text('{"council": {"timout": 123}}')

    with (
        patch("kingdom.config.state_root", return_value=kd_dir),
        patch("kingdom.state.state_root", return_value=kd_dir),
        patch("kingdom.cli.Path.home", return_value=tmp_path),
    ):
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 1
        assert "✗" in result.output
        assert "timout" in result.output
        # Should skip CLI checks, not crash
        assert "Skipped" in result.output


@pytest.mark.parametrize("output_json", [False, True], ids=["human", "json"])
def test_doctor_reports_config_source_resolution_failure(tmp_path: Path, output_json: bool) -> None:
    """Doctor should preserve config recovery guidance instead of tracebacking."""
    ensure_base_layout(tmp_path)
    error = "Cannot resolve repository-owner config. Restore worktree discovery or set KD_BASE."
    args = ["doctor", *(["--json"] if output_json else [])]

    with (
        patch("kingdom.cli.require_project_root", return_value=tmp_path),
        patch("kingdom.config.config_source_path", side_effect=ValueError(error)),
    ):
        result = runner.invoke(app, args)

    assert result.exit_code == 1
    if output_json:
        config = json.loads(result.output)["config"]
        assert config == {
            "source": None,
            "exists": False,
            "valid": False,
            "error": error,
            "council_members": [],
            "review_members": [],
        }
    else:
        assert error in result.output
        assert "Agent CLIs:" in result.output
        assert "Skipped (fix config first)" in result.output


def test_doctor_no_config_shows_defaults(tmp_path) -> None:
    """Test doctor shows 'using defaults' when no config file exists."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()

    with (
        patch("kingdom.config.state_root", return_value=kd_dir),
        patch("kingdom.state.state_root", return_value=kd_dir),
        patch("kingdom.cli.Path.home", return_value=tmp_path),
    ):
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0
        assert "using defaults" in result.output


def test_doctor_resolves_config_source_once(tmp_path: Path) -> None:
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    config_path = kd_dir / "config.json"

    with (
        patch("kingdom.cli.require_project_root", return_value=tmp_path),
        patch("kingdom.config.config_source_path", return_value=config_path) as source_path,
        patch("kingdom.cli.Path.home", return_value=tmp_path),
    ):
        result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0, result.output
    source_path.assert_called_once_with(tmp_path)


def test_doctor_valid_config(tmp_path) -> None:
    """Test doctor shows config valid when config exists and is valid."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    (kd_dir / "config.json").write_text("{}")

    with (
        patch("kingdom.config.state_root", return_value=kd_dir),
        patch("kingdom.state.state_root", return_value=kd_dir),
        patch("kingdom.cli.Path.home", return_value=tmp_path),
    ):
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0
        assert "config.json valid" in result.output
        assert str(kd_dir / "config.json") in result.output
        assert "Council: claude [claude_code], codex [codex]" in result.output


def test_doctor_json_invalid_config(tmp_path) -> None:
    """Test doctor JSON output with invalid config is still valid JSON."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    (kd_dir / "config.json").write_text('{"council": {"members": ["nonexistent"]}}')

    with (
        patch("kingdom.config.state_root", return_value=kd_dir),
        patch("kingdom.state.state_root", return_value=kd_dir),
    ):
        result = runner.invoke(app, ["doctor", "--json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["config"]["valid"] is False
        assert "nonexistent" in data["config"]["error"]
        # CLI checks should be empty (skipped)
        assert data["agents"] == {}


def test_doctor_unknown_backend(tmp_path) -> None:
    """Test doctor catches unknown backend in config."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    (kd_dir / "config.json").write_text('{"agents": {"test": {"backend": "foo"}}}')

    with (
        patch("kingdom.config.state_root", return_value=kd_dir),
        patch("kingdom.state.state_root", return_value=kd_dir),
    ):
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 1
        assert "✗" in result.output
        assert "foo" in result.output


# -- kd config show ---


def test_config_show_defaults(tmp_path) -> None:
    """Test kd config show prints all-default config with source annotations."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    # No config.json — everything should be "default"
    with patch("kingdom.config.state_root", return_value=kd_dir):
        result = runner.invoke(app, ["config", "show"])
        assert result.exit_code == 0
        lines = [ln for ln in result.output.splitlines() if ln.strip()]
        assert len(lines) > 0
        for line in lines:
            assert "default" in line
        # Spot-check a few known defaults
        assert "peasant" not in result.output
        assert any("council.timeout" in ln and "600" in ln for ln in lines)


def test_config_show_resolves_config_source_once(tmp_path: Path) -> None:
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    config_path = kd_dir / "config.json"

    with (
        patch("kingdom.cli.config.require_project_root", return_value=tmp_path),
        patch("kingdom.config.config_source_path", return_value=config_path) as source_path,
    ):
        result = runner.invoke(app, ["config", "show"])

    assert result.exit_code == 0, result.output
    source_path.assert_called_once_with(tmp_path)


def test_config_show_with_overrides(tmp_path) -> None:
    """Test kd config show reflects user overrides."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    config = {"council": {"timeout": 300}, "peasant": {"agent": "codex"}}
    (kd_dir / "config.json").write_text(json.dumps(config))

    with (
        patch("kingdom.config.state_root", return_value=kd_dir),
    ):
        result = runner.invoke(app, ["config", "show"])
        assert result.exit_code == 0
        assert f"Config source: {kd_dir / 'config.json'}" in result.output
        assert "council.timeout" in result.output
        assert "300" in result.output
        assert "config" in result.output  # source annotation for overridden value


def test_config_show_indicates_sources(tmp_path) -> None:
    """Test kd config show annotates each value with its source."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    config = {"council": {"timeout": 300}}
    (kd_dir / "config.json").write_text(json.dumps(config))

    with patch("kingdom.config.state_root", return_value=kd_dir):
        result = runner.invoke(app, ["config", "show"])
        assert result.exit_code == 0
        # Overridden value shows "config" source
        for line in result.output.splitlines():
            if "council.timeout" in line:
                assert "300" in line
                assert "config" in line
                break
        else:
            raise AssertionError("council.timeout not found in output")
        # Default value shows "default" source
        for line in result.output.splitlines():
            if "council.ask.mode" in line:
                assert "broadcast" in line
                assert "default" in line
                break
        else:
            raise AssertionError("council.ask.mode not found in output")


def test_config_show_marks_effort_as_config(tmp_path) -> None:
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    config = {"agents": {"codex": {"backend": "codex", "effort": "high"}}}
    (kd_dir / "config.json").write_text(json.dumps(config))

    with patch("kingdom.config.state_root", return_value=kd_dir):
        result = runner.invoke(app, ["config", "show"])

    assert result.exit_code == 0
    effort_line = next(line for line in result.output.splitlines() if "agents.codex.effort" in line)
    assert "high" in effort_line
    assert "(config)" in effort_line


def test_config_show_dotted_agent_name(tmp_path) -> None:
    """Agent names containing dots should show correct source annotation."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    config = {"agents": {"gpt.4o": {"backend": "codex", "model": "gpt-4o"}}}
    (kd_dir / "config.json").write_text(json.dumps(config))

    with patch("kingdom.config.state_root", return_value=kd_dir):
        result = runner.invoke(app, ["config", "show"])
        assert result.exit_code == 0
        for line in result.output.splitlines():
            if "gpt.4o" in line and "backend" in line:
                assert "config" in line, f"Expected (config) source but got: {line}"
                break
        else:
            raise AssertionError("agents.gpt.4o.backend not found in output")


def test_config_show_invalid_config(tmp_path) -> None:
    """Test kd config show shows clean error on invalid config."""
    kd_dir = tmp_path / ".kd"
    kd_dir.mkdir()
    (kd_dir / "config.json").write_text('{"council": {"timout": 123}}')

    with patch("kingdom.config.state_root", return_value=kd_dir):
        result = runner.invoke(app, ["config", "show"])
        assert result.exit_code == 1
        assert "invalid config" in result.output
        assert "timout" in result.output


class TestNoColor:
    @pytest.mark.parametrize("no_color,expected_fg", [(True, None), (False, "green")])
    def test_styled_echo_respects_color_policy(self, no_color, expected_fg) -> None:
        with patch.object(display_mod, "NO_COLOR", no_color), patch.object(display_mod.typer, "secho") as secho:
            display_mod.styled_echo("Ready", fg="green", err=True)
        secho.assert_called_once_with("Ready", fg=expected_fg, err=True)

    def test_no_color_flag_detects_env(self) -> None:
        """NO_COLOR module flag should reflect environment."""
        import importlib

        with patch.dict("os.environ", {"NO_COLOR": "1"}):
            importlib.reload(display_mod)
            assert display_mod.NO_COLOR is True

        with patch.dict("os.environ", {"TERM": "dumb"}, clear=False):
            # Remove NO_COLOR if present
            import os

            env = os.environ.copy()
            env.pop("NO_COLOR", None)
            env["TERM"] = "dumb"
            with patch.dict("os.environ", env, clear=True):
                importlib.reload(display_mod)
                assert display_mod.NO_COLOR is True

        # Restore normal state
        importlib.reload(display_mod)


class TestVerboseFlag:
    """Test --verbose / -v global flag."""

    def test_verbose_flag_parsed(self) -> None:
        """--verbose stores flag in Typer context and shows debug output on config show."""
        result = runner.invoke(app, ["-v", "config", "show"])
        assert result.exit_code == 0
        assert "base:" in result.output
        assert "config path:" in result.output

    def test_no_verbose_is_silent(self) -> None:
        """Without --verbose, no debug output appears."""
        result = runner.invoke(app, ["config", "show"])
        assert result.exit_code == 0
        assert "base:" not in result.output
        assert "config path:" not in result.output

    def test_verbose_echo_silent_outside_context(self) -> None:
        """verbose_echo is a no-op when called outside a Typer context."""
        # Should not crash — just silently does nothing
        verbose_echo("should not crash")


class TestProjectRootDiscovery:
    """CLI commands use find_project_root to locate .kd/."""

    def test_tk_list_from_subdirectory(self, tmp_path: Path) -> None:
        """kd tk list from a subdirectory finds .kd/ at repo root."""
        ensure_base_layout(tmp_path)
        ensure_branch_layout(tmp_path, "test-branch")
        subdir = tmp_path / "src" / "deep"
        subdir.mkdir(parents=True)
        with patch("kingdom.state.Path.cwd", return_value=subdir):
            result = runner.invoke(app, ["tk", "list"])
        assert result.exit_code == 0

    def test_kd_base_env_overrides_discovery(self, tmp_path: Path) -> None:
        """KD_BASE env var overrides all other discovery."""
        override = tmp_path / "override"
        override.mkdir()
        ensure_base_layout(override)
        ensure_branch_layout(override, "env-branch")
        with patch.dict(os.environ, {"KD_BASE": str(override)}):
            result = runner.invoke(app, ["tk", "list"])
        assert result.exit_code == 0

    def test_kd_base_invalid_path_shows_error(self, tmp_path: Path) -> None:
        """KD_BASE set to invalid path produces explicit error with the bad path."""
        bad = tmp_path / "bad-path"
        bad.mkdir()
        with patch.dict(os.environ, {"KD_BASE": str(bad)}):
            result = runner.invoke(app, ["tk", "list"])
        assert result.exit_code == 1
        assert "KD_BASE=" in result.output
        assert "bad-path" in result.output
        assert ".kd/" in result.output

    def test_no_kd_anywhere_shows_clear_error(self) -> None:
        """Missing .kd/ everywhere produces clear error message."""
        with runner.isolated_filesystem():
            result = runner.invoke(app, ["tk", "list"])
        assert result.exit_code == 1
        assert "kd tk create" in result.output


# ---------------------------------------------------------------------------
# kd update
# ---------------------------------------------------------------------------


class TestUpdate:
    """Tests for the kd update command."""

    @pytest.mark.parametrize("has_edits", [True, False])
    def test_upgrade_check_runs_once_even_if_clean(self, has_edits: bool) -> None:
        from kingdom.doctor import DoctorIssue

        issues = [DoctorIssue("worktree.ticket_only", "Missing ticket", "Back up the file")] if has_edits else []
        with (
            patch("kingdom.cli.upgrade_cli", return_value=InstalledCLI("2.0.0", Path.cwd())),
            patch("kingdom.cli.install_skill", return_value="refreshed"),
            patch("kingdom.cli.codex_plugin_install_detected", return_value=False),
            patch("kingdom.cli.worktree_ticket_issues", return_value=issues) as scan,
        ):
            first = runner.invoke(app, ["update"])
            again = runner.invoke(app, ["update"])
            status = runner.invoke(app, ["status"])
        assert first.exit_code == again.exit_code == status.exit_code == 0
        assert ("kd doctor" in first.stderr) == has_edits
        assert "kd doctor" not in again.stderr + status.stderr
        scan.assert_called_once()

        assert "already checked" in again.stdout
        assert "existing files stay in place" in first.stdout
        if not has_edits:
            assert "No differing or missing" in first.stdout

    @pytest.mark.parametrize("tools", ["", "other-tool v1.0.0\n- kd"])
    def test_update_without_uv_install_leaves_environment_alone(self, tmp_path: Path, tools: str) -> None:
        with (
            patch("kingdom.cli.upgrade.run_update_command", side_effect=[str(tmp_path), tools]) as run,
            patch("kingdom.cli.install_skill") as skills,
            patch("kingdom.cli.install_codex_plugin") as plugin,
        ):
            result = runner.invoke(app, ["update"])
        assert result.exit_code == 1
        assert "uv does not manage kingdom-cli" in result.stderr
        assert "package manager that installed it" in result.stderr
        assert [call.args for call in run.call_args_list] == [("uv", "tool", "dir", "--bin"), ("uv", "tool", "list")]
        skills.assert_not_called()
        plugin.assert_not_called()

    @pytest.mark.parametrize("previous", ["1.1.0", "2.0.0"])
    def test_verified_update_uses_new_bundle(self, tmp_path: Path, previous: str, monkeypatch) -> None:
        tool = tmp_path / "kd"
        tool.touch()
        package = tmp_path / "kingdom"
        (package / "skill/references").mkdir(parents=True)
        (package / "__init__.py").touch()
        (package / "skill/SKILL.md").write_text("new skill")
        (package / "skill/references/tickets.md").write_text("new reference")
        home = tmp_path / "home"
        monkeypatch.setenv("KD_SKILL_HOME", str(home))
        if previous == "2.0.0":
            monkeypatch.setenv("UV_EXCLUDE_NEWER", "7 days")
        target = home / ".claude/skills/kingdom"
        write_skill_bundle(target, {"SKILL.md": b"old", "references/peasants.md": b"retired"})
        with (
            patch("kingdom.cli.upgrade.package_version", return_value="2.0.0"),
            patch("kingdom.cli.upgrade.shutil.which", return_value=str(tmp_path / "other/kd")),
            patch("kingdom.cli.codex_plugin_install_detected", return_value=False),
            patch(
                "kingdom.cli.upgrade.run_update_command",
                side_effect=[
                    str(tmp_path),
                    f"kingdom-cli v{previous}\n- kd",
                    "",
                    "kd 2.0.0",
                    str(package / "__init__.py"),
                ],
            ) as run,
        ):
            result = runner.invoke(app, ["update"])
        assert result.exit_code == 0, result.output
        # Reinstalling the tool discards --with and --python from uv's saved settings.
        run.assert_any_call("uv", "tool", "upgrade", "kingdom-cli>=2.0.0", timeout=120)
        assert run.call_args_list[3].args == (str(tool), "--version")
        expected = "1.1.0 → 2.0.0" if previous == "1.1.0" else "2.0.0 (unchanged)"
        assert expected in result.stdout and "PATH selects" in result.stderr
        if previous == "2.0.0":
            assert "uv selected no newer release with UV_EXCLUDE_NEWER=7 days" in result.stdout
        assert "updated SKILL.md" in result.stdout
        assert "added references/tickets.md" in result.stdout
        assert "removed references/peasants.md" in result.stdout
        assert (target / "SKILL.md").read_text() == "new skill"
        assert not (target / "references/peasants.md").exists()

    def test_successful_uv_exit_with_old_cli_is_a_failure(self, tmp_path: Path) -> None:
        (tmp_path / "kd").touch()
        with (
            patch("kingdom.cli.upgrade.package_version", return_value="2.0.0"),
            patch(
                "kingdom.cli.upgrade.run_update_command",
                side_effect=[str(tmp_path), "kingdom-cli v1.1.0\n- kd", "Nothing to upgrade", "kd 1.1.0"],
            ),
            patch("kingdom.cli.install_skill") as install,
        ):
            result = runner.invoke(app, ["update"])
        assert result.exit_code == 1
        assert "Expected at least 2.0.0" in result.stderr and "reports 1.1.0" in result.stderr
        install.assert_not_called()

    @pytest.mark.parametrize(
        ("failure", "message"),
        [
            (FileNotFoundError(), "uv not found"),
            (subprocess.TimeoutExpired("uv", 15), "timed out"),
            (subprocess.CompletedProcess([], 1, "", "error: package not found"), "package not found"),
        ],
    )
    def test_update_failure(self, failure, message: str) -> None:
        with (
            patch("kingdom.cli.upgrade.subprocess.run", side_effect=[failure]),
            patch("kingdom.cli.install_skill") as install,
        ):
            result = runner.invoke(app, ["update"])
        assert result.exit_code == 1
        assert message in result.stderr
        install.assert_not_called()

    def test_failed_resolution_preserves_uv_diagnostic(self, tmp_path: Path) -> None:
        with (
            patch(
                "kingdom.cli.upgrade.subprocess.run",
                side_effect=[
                    subprocess.CompletedProcess([], 0, str(tmp_path), ""),
                    subprocess.CompletedProcess([], 0, "kingdom-cli v2.0.0", ""),
                    subprocess.CompletedProcess([], 1, "", "No solution found: filtered by exclude-newer"),
                ],
            ),
            patch("kingdom.cli.install_skill") as install,
        ):
            result = runner.invoke(app, ["update"])
        assert result.exit_code == 1 and "filtered by exclude-newer" in result.stderr
        install.assert_not_called()

    def test_skill_conflict_keeps_local_copy(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("KD_SKILL_HOME", str(tmp_path))
        target = tmp_path / ".claude/skills/kingdom"
        write_skill_bundle(target, {"SKILL.md": b"original"})
        (target / "SKILL.md").write_text("customized")
        with (
            patch(
                "kingdom.cli.upgrade_cli", return_value=InstalledCLI("2.0.0", Path(__file__).parents[1] / "src/kingdom")
            ),
            patch("kingdom.cli.codex_plugin_install_detected", return_value=False),
        ):
            result = runner.invoke(app, ["update"])
        assert result.exit_code == 1 and "local changes preserved in SKILL.md" in result.stdout
        assert (target / "SKILL.md").read_text() == "customized"

    def test_update_appears_in_help(self) -> None:
        """kd update is visible in --help output."""
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "update" in result.output


def test_switch_command_is_removed() -> None:
    help_result = runner.invoke(app, ["--help"])
    switch_result = runner.invoke(app, ["switch"])

    assert help_result.exit_code == 0
    assert "│ switch " not in help_result.output
    assert switch_result.exit_code == 2
    assert "No such command 'switch'" in switch_result.output
