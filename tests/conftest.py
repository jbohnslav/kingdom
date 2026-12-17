"""Shared fixtures and opt-in Textual integration configuration."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from legacy import ensure_branch_layout
from typer.testing import CliRunner

from kingdom.state import ensure_base_layout


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-textual-integration",
        action="store_true",
        default=False,
        help="Run Textual integration tests (slow, uses app.run_test() + Pilot)",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-textual-integration"):
        return
    skip = pytest.mark.skip(reason="needs --run-textual-integration flag to run")
    for item in items:
        if "textual_integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def clear_kd_base(monkeypatch):
    """Prevent KD_BASE from the developer's environment leaking into tests."""
    monkeypatch.delenv("KD_BASE", raising=False)


# ---------------------------------------------------------------------------
# Shared project fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def branch_name(request: pytest.FixtureRequest) -> str:
    """Read BRANCH constant from the test module, defaulting to a generic name."""
    return getattr(request.module, "BRANCH", "feature/test-branch")


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """Create a minimal project without a legacy workspace."""
    ensure_base_layout(tmp_path)
    return tmp_path


@pytest.fixture()
def cli_runner() -> CliRunner:
    """Shared CliRunner instance for CLI tests."""
    return CliRunner()


@pytest.fixture()
def cli_project(branch_name: str) -> Generator[Path, None, None]:
    """Create an isolated filesystem project for CLI tests."""
    runner = CliRunner()
    with runner.isolated_filesystem():
        base = Path.cwd()
        ensure_branch_layout(base, branch_name)
        yield base
