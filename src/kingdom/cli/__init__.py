"""Command-line interface for Kingdom.

Usage example:
    kd --help
"""

from __future__ import annotations

import json
import subprocess
from datetime import timedelta
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel

from kingdom.codex_plugin import codex_plugin_install_detected, install_codex_plugin, package_version
from kingdom.doctor import (
    execution_context_issues,
    host_install_issues,
    resolution_issues,
    ticket_issues,
    worktree_ticket_issues,
)
from kingdom.state import (
    ProjectRootNotFoundError,
    flock,
    project_checkout,
    prune_stale_execution_contexts,
    runtime_root,
    state_root,
    write_json,
)

from .config import (
    check_agent_model,
    check_agent_runtime,
    check_config,
    config_app,
    get_doctor_checks,
)
from .council import council_app
from .display import print_error, styled_echo
from .helpers import install_skill, require_project_root
from .hook import hook_app
from .plugin import activate_codex_plugin, plugin_app
from .ticket import ticket_app

# ---------------------------------------------------------------------------
# Main app
# ---------------------------------------------------------------------------

app = typer.Typer(
    name="kd",
    help="Ticket-first development with durable Markdown worklogs and per-agent execution contexts.",
    epilog='Start with kd tk create "Title". Use kd tk start <id> to show what you are working on. Run kd status for active projects or kd tk ls for selected work.',
    add_completion=False,
)


def development_checkout(cwd: Path) -> Path | None:
    """Find the Kingdom source checkout containing cwd, if any."""
    cwd = cwd.resolve()
    for root in (cwd, *cwd.parents):
        manifest = root / "pyproject.toml"
        cli_source = root / "src" / "kingdom" / "cli" / "__init__.py"
        if manifest.is_file() and cli_source.is_file():
            return root
    return None


def development_source_warning(cwd: Path, loaded_module: Path) -> str | None:
    """Explain when kd is not running from the Kingdom checkout containing cwd."""
    checkout = development_checkout(cwd)
    if checkout is None:
        return None

    expected_source = (checkout / "src" / "kingdom").resolve()
    if loaded_module.resolve().is_relative_to(expected_source):
        return None

    return "Warning: kd is not running from this Kingdom checkout. Use `uv run kd ...` to exercise working-tree code."


def version_callback(value: bool) -> None:
    """Print the installed Kingdom CLI version and exit."""
    if value:
        typer.echo(f"kd {package_version()}")
        raise typer.Exit()


@app.callback()
def app_callback(
    ctx: typer.Context,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Print debug output.")] = False,
    show_version: Annotated[
        bool,
        typer.Option("--version", callback=version_callback, is_eager=True, help="Show the Kingdom CLI version."),
    ] = False,
) -> None:
    warning = development_source_warning(Path.cwd(), Path(__file__))
    if warning:
        typer.echo(warning, err=True)
    ctx.ensure_object(dict)["verbose"] = verbose


# ---------------------------------------------------------------------------
# Sub-app mounting
# ---------------------------------------------------------------------------

app.add_typer(council_app, name="council")
app.add_typer(config_app, name="config")
app.add_typer(hook_app, name="hook", hidden=True)
app.add_typer(plugin_app, name="plugin")
app.add_typer(ticket_app, name="ticket")
app.add_typer(ticket_app, name="tk", hidden=True)  # Alias for muscle memory


# ---------------------------------------------------------------------------
# Top-level commands
# ---------------------------------------------------------------------------


def check_worktree_upgrade(base: Path) -> None:
    """Run the 2.0 check once across Hands, even if there is nothing to report."""
    # A 1.x repository may have tickets only in linked trees. Don't create .kd on a read.
    git_dir = base / ".git"
    if not git_dir.exists() and (base / "HEAD").is_file() and (base / "objects").is_dir():
        git_dir = base  # Bare repository with linked worktrees.
    if not state_root(base).is_dir() and not (git_dir / "worktrees").is_dir():
        return
    cache = git_dir / "kingdom" if git_dir.is_dir() else runtime_root(base)
    marker = cache / "worktree-upgrade-2.json"
    if marker.exists():
        return
    try:
        with flock(marker.with_suffix(".json.lock")):
            if marker.exists():
                return
            issues = worktree_ticket_issues(base)
            if issues:
                if any(issue.code == "worktree.scan_failed" for issue in issues):
                    message = "Kingdom could not check all linked worktrees for ticket edits."
                else:
                    files = "file" if len(issues) == 1 else "files"
                    message = f"Review {len(issues)} ticket {files} in linked worktrees for edits missing from the main checkout."
                styled_echo(
                    f"Warning: {message} Run `kd doctor` before removing worktrees. Git can delete ignored files silently.",
                    fg=typer.colors.YELLOW,
                    err=True,
                )
            write_json(marker, {"checked": True})
    except OSError as exc:
        typer.echo(f"Warning: Could not record the worktree check ({exc}). Run `kd doctor` before removal.", err=True)


@app.command(help="Show active projects, progress and concurrent agent sessions across the repository.")
def status(
    output_json: Annotated[bool, typer.Option("--json", help="Output as JSON.")] = False,
    stale_hours: Annotated[float, typer.Option("--stale-hours", min=0.01, help="Mark older sessions as stale.")] = 24.0,
    prune_stale: Annotated[bool, typer.Option("--prune-stale", help="Remove stale session records.")] = False,
) -> None:
    from kingdom.overview import project_overview, render_overview

    base = require_project_root(allow_uninitialized=True)
    if not output_json:
        # The process upgrading from 1.x still runs the old CLI, possibly outside this repository.
        check_worktree_upgrade(base)
    if not state_root(base).is_dir():
        print_error('No .kd/ directory found in the main checkout. Run kd tk create "Title" first.')
        raise typer.Exit(code=1)
    stale_after = timedelta(hours=stale_hours)
    pruned = prune_stale_execution_contexts(base, stale_after=stale_after) if prune_stale else []
    data = project_overview(base, stale_after)
    if output_json:
        typer.echo(json.dumps(dict(data, pruned_contexts=pruned), indent=2))
    else:
        if prune_stale:
            typer.echo(f"Pruned {len(pruned)} stale sessions.")
        typer.echo(render_overview(data))


@app.command(help="Upgrade the CLI and refresh installed agent integrations.")
def update() -> None:
    """Upgrade the CLI, refresh skills, and update an existing Codex plugin."""
    console = Console()

    # Step 1: uv tool upgrade kingdom-cli
    typer.echo("Upgrading kingdom-cli...")
    try:
        result = subprocess.run(
            ["uv", "tool", "upgrade", "kingdom-cli"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        upgrade_ok = result.returncode == 0
        upgrade_output = result.stdout.strip() or result.stderr.strip()
    except FileNotFoundError:
        upgrade_ok = False
        upgrade_output = "uv not found — install it first (https://docs.astral.sh/uv/)"
    except subprocess.TimeoutExpired:
        upgrade_ok = False
        upgrade_output = "uv tool upgrade timed out"

    if upgrade_ok:
        styled_echo(f"  ✓ {upgrade_output or 'already up to date'}", fg=typer.colors.GREEN)
        try:
            base = project_checkout()
        except ProjectRootNotFoundError:
            pass  # Global tool upgrades also work outside a Kingdom project.
        except ValueError as exc:
            typer.echo(f"Warning: {exc} Run `kd doctor` before removing worktrees.", err=True)
        else:
            check_worktree_upgrade(base)
    else:
        styled_echo(f"  ✗ {upgrade_output}", fg=typer.colors.RED)

    # Step 2: refresh skill files
    typer.echo("Refreshing skill files...")
    skill_status = install_skill()
    if skill_status == "refreshed":
        styled_echo("  ✓ Skill files refreshed", fg=typer.colors.GREEN)
    elif skill_status == "skipped":
        styled_echo("  ○ Skipped (dev symlink)", fg=typer.colors.YELLOW)
    else:
        styled_echo("  ✗ Skill refresh failed (see warning above)", fg=typer.colors.RED)

    # Step 3: refresh Codex plugin only when the user already configured it.
    plugin_status = "not configured"
    plugin_ok = True
    if codex_plugin_install_detected(Path.home()):
        typer.echo("Refreshing Codex plugin...")
        try:
            plugin_result = install_codex_plugin(Path.home())
            plugin_ok, plugin_message = activate_codex_plugin(plugin_result.marketplace_name)
        except (OSError, RuntimeError, ValueError) as exc:
            plugin_ok = False
            plugin_message = str(exc)
        if plugin_ok:
            plugin_status = plugin_result.status
            styled_echo(f"  ✓ Codex plugin {plugin_status}", fg=typer.colors.GREEN)
        else:
            plugin_status = "failed"
            styled_echo(f"  ✗ {plugin_message}", fg=typer.colors.RED)

    # Summary
    typer.echo()
    upgrade_summary = "upgraded" if upgrade_ok else "failed"
    console.print(
        Panel(
            f"CLI: {upgrade_summary}  |  Skills: {skill_status}  |  Codex plugin: {plugin_status}",
            title="[bold]kd update[/bold]",
            border_style="green" if upgrade_ok else "yellow",
        )
    )

    if not upgrade_ok or skill_status == "failed" or not plugin_ok:
        raise typer.Exit(code=1)


@app.command(help="Check config, agent CLIs, repository state, and host integrations.")
def doctor(
    output_json: Annotated[bool, typer.Option("--json", help="Output as JSON.")] = False,
) -> None:
    """Validate config, runtime state, ticket closures, and host installs."""
    from kingdom.config import config_source_path, load_config

    base = require_project_root(allow_uninitialized=True)
    has_issues = False

    # 1. Config validation
    config_path: Path | None = None
    config_ok = False
    config_error: str | None = None
    council_members: list[dict[str, str]] = []
    review_members: list[dict[str, str]] = []
    try:
        config_path = config_source_path(base)
        config_ok, config_error = check_config(base, config_path=config_path)
        if config_ok:
            cfg = load_config(base, config_path=config_path)
            council_members = [{"name": name, "backend": cfg.agents[name].backend} for name in cfg.council.members]
            review_members = [
                {"name": name, "backend": cfg.agents[name].backend} for name in cfg.council.review_members
            ]
    except ValueError as exc:
        config_error = str(exc)

    if not config_ok:
        has_issues = True

    if output_json:
        config_result = {
            "source": str(config_path) if config_path else None,
            "exists": config_path.exists() if config_path else False,
            "valid": config_ok,
            "error": config_error,
            "council_members": council_members,
            "review_members": review_members,
        }
    else:
        typer.echo("\nConfig:")
        if config_path is None:
            styled_echo(f"  ✗ config source unavailable: {config_error}", fg=typer.colors.RED)
        elif not config_path.exists():
            styled_echo(f"  ○ {config_path} not found (using defaults)", fg=typer.colors.YELLOW)
        elif config_ok:
            styled_echo(f"  ✓ config.json valid: {config_path}", fg=typer.colors.GREEN)
        else:
            styled_echo(f"  ✗ config.json invalid: {config_path}: {config_error}", fg=typer.colors.RED)
        if config_ok:
            council_summary = ", ".join(f"{member['name']} [{member['backend']}]" for member in council_members)
            review_summary = ", ".join(f"{member['name']} [{member['backend']}]" for member in review_members)
            typer.echo(f"  Council: {council_summary}")
            typer.echo(f"  Review council: {review_summary}")

    # 2. Agent CLI checks (skip if config is invalid — can't resolve agents)
    cli_results: dict[str, dict[str, bool | str | None]] = {}
    cli_issues: list[dict[str, str]] = []

    if config_ok:
        doctor_checks = get_doctor_checks(base, config_path=config_path)
        for check in doctor_checks:
            runtime = check_agent_runtime(check["agent"])
            installed = runtime.status != "missing"
            model_status, model_error = (
                check_agent_model(check["agent"]) if runtime.status == "available" else ("unchecked", None)
            )
            cli_results[check["name"]] = {
                "backend": check["agent"].backend,
                "installed": installed,
                "status": runtime.status,
                "version": runtime.version,
                "error": runtime.error,
                "recovery": runtime.recovery,
                "model": check["model"],
                "model_source": check["model_source"],
                "effort": check["effort"],
                "effort_source": check["effort_source"],
                "model_check": model_status,
                "model_error": model_error,
            }
            if runtime.status != "available":
                hint = f"{runtime.error}. {runtime.recovery}" if runtime.error else runtime.recovery
                cli_issues.append({"name": check["name"], "hint": hint})
            elif model_status == "unavailable":
                recovery = "Choose a model and effort shown by the provider CLI, then run `kd doctor`."
                cli_issues.append({"name": check["name"], "hint": f"{model_error or 'Model unavailable'}. {recovery}"})

    contexts = execution_context_issues(base)
    tickets = ticket_issues(base)
    worktrees = worktree_ticket_issues(base)
    resolutions = resolution_issues(base)
    host_installs = host_install_issues(base, Path.home())
    state_issues = [*contexts, *tickets, *worktrees, *resolutions, *host_installs]
    if state_issues:
        has_issues = True

    if output_json:
        console = Console()
        console.print_json(
            json.dumps(
                {
                    "config": config_result,
                    "agents": cli_results,
                    "contexts": [issue.to_dict() for issue in contexts],
                    "tickets": [issue.to_dict() for issue in tickets],
                    "worktrees": [issue.to_dict() for issue in worktrees],
                    "resolutions": [issue.to_dict() for issue in resolutions],
                    "host_installs": [issue.to_dict() for issue in host_installs],
                },
                indent=2,
            )
        )
    else:
        if not config_ok:
            typer.echo("\nAgent CLIs:")
            styled_echo("  ○ Skipped (fix config first)", fg=typer.colors.YELLOW)
        else:
            typer.echo("\nAgent CLIs:")
            for check in doctor_checks:
                name = check["name"]
                result = cli_results[name]
                version = result["version"] or "unknown"
                model = result["model"]
                model_source = result["model_source"]
                effort = result["effort"]
                effort_source = result["effort_source"]
                model_check = result["model_check"]
                if result["status"] != "available":
                    styled_echo(
                        f"  ✗ {name:12} ({result['backend']}; {result['status']}; "
                        f"version: {version}; {result['error'] or 'unavailable'})",
                        fg=typer.colors.RED,
                    )
                elif model_check == "unavailable":
                    styled_echo(
                        f"  ✗ {name:12} ({result['backend']}; version: {version}; "
                        f"model: {model} [{model_source}, {model_check}]; "
                        f"effort: {effort} [{effort_source}]; {result['model_error']})",
                        fg=typer.colors.RED,
                    )
                elif model_check == "unchecked" and result["model_error"]:
                    styled_echo(
                        f"  ○ {name:12} ({result['backend']}; version: {version}; "
                        f"model: {model} [{model_source}, unchecked]; "
                        f"effort: {effort} [{effort_source}]; {result['model_error']})",
                        fg=typer.colors.YELLOW,
                    )
                else:
                    styled_echo(
                        f"  ✓ {name:12} ({result['backend']}; version: {version}; "
                        f"model: {model} [{model_source}, {model_check}]; "
                        f"effort: {effort} [{effort_source}])",
                        fg=typer.colors.GREEN,
                    )

            if cli_issues:
                typer.echo("\nIssues found:")
                for issue in cli_issues:
                    typer.echo(f"  {issue['name']}: {issue['hint']}")

        doctor_sections = (
            ("Contexts", contexts),
            ("Tickets", tickets),
            ("Linked worktree tickets", worktrees),
            ("Ticket resolutions", resolutions),
            ("Host integrations", host_installs),
        )
        for title, issues in doctor_sections:
            typer.echo(f"\n{title}:")
            if not issues:
                styled_echo("  ✓ No issues found", fg=typer.colors.GREEN)
                continue
            for issue in issues:
                styled_echo(f"  ✗ [{issue.code}] {issue.message}", fg=typer.colors.RED)
                if issue.path:
                    typer.echo(f"    Path: {issue.path}")
                typer.echo(f"    Repair: {issue.repair}")
        typer.echo("\nDoctor is read-only; no files were changed.")
        typer.echo()

    if has_issues or cli_issues:
        raise typer.Exit(code=1)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    app()


if __name__ == "__main__":
    main()
