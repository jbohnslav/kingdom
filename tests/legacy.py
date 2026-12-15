"""Fixtures for repositories created before project-wide tickets."""

from pathlib import Path

from kingdom.state import branch_root, ensure_base_layout, state_root


def ensure_branch_layout(base: Path, branch: str) -> Path:
    ensure_base_layout(base)
    root = branch_root(base, branch)
    for name in ("tickets", "sessions", "logs"):
        (root / name).mkdir(parents=True, exist_ok=True)
    if not (root / "state.json").exists():
        (root / "state.json").write_text("{}")
    return root


def set_current_run(base: Path, feature: str) -> None:
    state_root(base).mkdir(exist_ok=True)
    (state_root(base) / "current").write_text(feature + "\n")
