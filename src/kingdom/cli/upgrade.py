"""Install the current Kingdom release and locate its bundled integrations."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import typer

from kingdom.codex_plugin import package_version

from .display import styled_echo


@dataclass(frozen=True)
class InstalledCLI:
    version: str
    package: Path


def release_number(version: str) -> tuple[int, ...]:
    """Kingdom publishes three-part numeric releases."""
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise RuntimeError(f"Unexpected Kingdom version {version!r}.")
    return tuple(map(int, version.split(".")))


def run_update_command(*args: str, timeout: int = 15) -> str:
    """Capture command output and retain uv's resolver diagnostics on failure."""
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise RuntimeError(f"{args[0]} not found. Check your installation and PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{args[0]} timed out after {timeout}s.") from exc
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f"{args[0]} exited {result.returncode}")
    for line in result.stderr.splitlines():
        if line.startswith(("warning:", "hint:")):
            typer.echo(line, err=True)
    return result.stdout.strip()


def cli_version(executable: Path) -> str:
    """Probe the actual tool, even when kd on PATH points to a checkout."""
    output = run_update_command(str(executable), "--version")
    if not output.startswith("kd ") or not output[3:]:
        raise RuntimeError(f"Unexpected version from {executable}: {output!r}")
    return output[3:]


def upgrade_cli() -> InstalledCLI:
    """Ask uv for its newest compatible release, then check the actual executable."""
    bin_dir = Path(run_update_command("uv", "tool", "dir", "--bin"))
    if not bin_dir.is_absolute():
        raise RuntimeError(f"Invalid uv tool directory: {bin_dir}")
    executable = bin_dir / "kd"
    # The previous CLI can fail during Typer registration, even for --version.
    tools = run_update_command("uv", "tool", "list")
    match = re.search(r"^kingdom-cli v(\S+)", tools, re.MULTILINE)
    if not match:
        raise RuntimeError(
            "uv does not manage kingdom-cli. Update kd with the package manager that installed it "
            "to avoid creating a second installation."
        )
    previous = match.group(1)
    minimum = max(previous, package_version(), key=release_number)

    # Let uv retain the tool's Python selection, extra requirements and version constraints.
    typer.echo(f"Checking for updates with uv (kingdom-cli>={minimum})...")
    run_update_command("uv", "tool", "upgrade", f"kingdom-cli>={minimum}", timeout=120)
    current = cli_version(executable)
    if release_number(current) < release_number(minimum):
        raise RuntimeError(
            f"Expected at least {minimum}, but {executable} reports {current}. Check uv's index and version constraints."
        )

    change = f"{current} (unchanged)" if previous == current else f"{previous} → {current}"
    styled_echo(f"CLI: {change}  ({executable})", fg=typer.colors.GREEN)
    if previous == current:
        cutoff = os.environ.get("UV_EXCLUDE_NEWER")
        if cutoff:
            typer.echo(f"uv selected no newer release with UV_EXCLUDE_NEWER={cutoff}.")
        else:
            typer.echo("uv selected no newer release. Check version pins, package cooldowns and index policies.")
    active = shutil.which("kd")
    if not active or Path(active).resolve() != executable.resolve():
        typer.echo(
            f"Warning: PATH selects {active or 'no kd'}. Use {executable} or put {executable.parent} first on PATH.",
            err=True,
        )

    # uv can replace the environment under us. Load data from the new tool, never the running checkout.
    python = executable.resolve().with_name("python")
    source = run_update_command(str(python), "-I", "-c", "import kingdom; print(kingdom.__file__)")
    if not Path(source).is_file():
        raise RuntimeError(f"Cannot locate the installed Kingdom package at {source!r}.")
    return InstalledCLI(current, Path(source).parent)
