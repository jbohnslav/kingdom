"""Council CLI commands."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

if TYPE_CHECKING:
    from kingdom.thread import Message, ThreadLocation, ThreadStatus

import click
import typer
from rich.console import Console
from rich.markdown import Markdown

from kingdom.council import create_council
from kingdom.session import get_current_thread, set_current_thread
from kingdom.state import logs_root, read_execution_ticket_context, resolve_execution_context
from kingdom.thread import thread_dir

from .display import error_console, print_error
from .helpers import require_project_root, verbose_echo

council_app = typer.Typer(name="council", help="Query council members.")


def resolve_council_thread_location(base: Path, thread_id: str | None, *, command: str) -> ThreadLocation:
    """Only viewing commands can fall back to another Hand's recent thread."""
    from kingdom.thread import (
        AmbiguousThreadMatch,
        ThreadLocation,
        ThreadNotFoundError,
        get_thread,
        list_threads,
        resolve_thread,
        resolve_thread_globally,
    )

    if thread_id is None:
        current = get_current_thread(base)
        if current:
            try:
                meta = get_thread(base, current)
                if meta.pattern == "council":
                    return ThreadLocation(meta)
            except FileNotFoundError:
                pass
        if command == "retry":
            print_error("No current Council thread for this session. Use kd council list and kd council retry <id>.")
            raise typer.Exit(code=1)
        recent = [t for t in list_threads(base) if t.pattern == "council"]
        if not recent:
            print_error("No council threads. Use `kd council ask` to start one.")
            raise typer.Exit(code=1)
        typer.echo(f"Using most recent thread: {recent[-1].id}")
        return ThreadLocation(recent[-1])

    try:
        try:
            return ThreadLocation(resolve_thread(base, thread_id, pattern="council"))
        except ThreadNotFoundError:
            if command not in {"show", "chat"}:
                raise
            return resolve_thread_globally(base, thread_id, pattern="council")
    except AmbiguousThreadMatch as exc:
        print_error(f"'{thread_id}' matches multiple threads:")
        for meta in exc.matches:
            error_console.print(f"  {meta.id}  {meta.created_at:%Y-%m-%d %H:%M}  {topic_for_thread(base, meta.id)}")
        error_console.print(f"Be more specific, e.g.: kd council {command} {exc.matches[0].id}")
    except ThreadNotFoundError as exc:
        print_error(f"Thread not found: {thread_id}")
        if exc.available:
            error_console.print("Available council threads:")
            for meta in exc.available[-5:]:
                error_console.print(f"  {meta.id}  {meta.created_at:%Y-%m-%d %H:%M}  {topic_for_thread(base, meta.id)}")
            if len(exc.available) > 5:
                error_console.print(f"  ... and {len(exc.available) - 5} more (use `kd council list`)")
        else:
            print_error("No council threads exist. Use `kd council ask` to start one.")
    raise typer.Exit(code=1)


def thread_topic(messages: list[Message]) -> str:
    """Summarize the first question, including existing generated review prompts."""
    first = next((msg for msg in messages if msg.from_ == "king"), None)
    if not first:
        return ""
    title, _, body = first.body.strip().partition("\n")
    if title == "## Code Review Request":
        subject = body.lstrip().partition("\n")[0]
        if subject.startswith(("**Ticket:** ", "**Branch:** ", "**Base:** ")):
            title = "Review · " + subject.partition("** ")[2].strip()
    return title[:72] + ("…" if len(title) > 72 else "")


def topic_for_thread(base: Path, thread_id: str) -> str:
    """Look up a topic for thread suggestions."""
    from kingdom.thread import list_messages

    try:
        return thread_topic(list_messages(thread_dir(base, thread_id)))
    except FileNotFoundError:
        return ""


@council_app.command("ask", help="Query council members.")
def council_ask(
    prompt: Annotated[str, typer.Argument(help="Prompt to send to council members.")],
    to: Annotated[str | None, typer.Option("--to", help="Send to a specific member only.")] = None,
    continue_thread: Annotated[
        bool, typer.Option("--continue", "-c", help="Continue the current council thread.")
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Output JSON format.")] = False,
    async_mode: Annotated[
        bool, typer.Option("--async", help="Dispatch in background, then watch for responses.")
    ] = False,
    no_watch: Annotated[bool, typer.Option("--no-watch", help="With --async, dispatch only without watching.")] = False,
    timeout: Annotated[int | None, typer.Option("--timeout", help="Per-model timeout in seconds.")] = None,
    writable: Annotated[
        bool, typer.Option("--writable", "-w", help="Grant council members full write permissions.")
    ] = False,
    phase: Annotated[str, typer.Option(hidden=True)] = "council",
) -> None:
    """Query council members via threaded conversations.

    Default: blocks in-process until all responses arrive, rendering as they come.
    Use --async to dispatch agents in background and watch for responses.
    Use --async --no-watch to dispatch and return immediately.
    Use --json for machine-readable batch output.
    """
    import re

    from kingdom.thread import add_message, create_thread

    base = require_project_root()

    console = Console()

    c = create_council(base, writable=writable, timeout=timeout, phase=phase)
    timeout = c.timeout

    verbose_echo(f"base: {base}")
    verbose_echo(f"members: {', '.join(m.name for m in c.members)}")
    verbose_echo(f"timeout: {timeout}s")
    verbose_echo(f"logs: {logs_root(base)}")

    targets = {to} if to else set()
    if not to and phase != "review":
        prompt_without_code = re.sub(r"```[\s\S]*?```", "", prompt)
        targets = set(re.findall(r"(?<!\w)@(\w+)", prompt_without_code))
        if "all" in targets:
            targets.clear()
            prompt = re.sub(r"(?<!\w)@all\b\s*", "", prompt).strip()

    if targets:
        available = {m.name for m in c.members}
        unknown = targets - available
        if unknown:
            label = "Unknown member" if to else "Unknown @mention(s)"
            print_error(f"{label}: {', '.join(sorted(unknown))}")
            print_error(f"Available: {', '.join(sorted(available))}")
            raise typer.Exit(code=1)
        c.members = [m for m in c.members if m.name in targets]
    member_names = [m.name for m in c.members]
    target = ",".join(member_names) if targets else "all"

    if continue_thread:
        current = get_current_thread(base)
        if current is None or not thread_dir(base, current).exists():
            print_error("No active council thread for this session. Drop --continue to start a new one.")
            raise typer.Exit(code=1)
        thread_id = current
    else:
        thread_id = f"council-{secrets.token_hex(2)}"
        create_thread(base, thread_id, ["king", *member_names], "council", phase=phase)
        set_current_thread(base, thread_id)

    tdir = thread_dir(base, thread_id)
    verbose_echo(f"thread: {thread_id} ({'continuing' if continue_thread else 'new'})")
    verbose_echo(f"thread dir: {tdir}")

    # Write king's message to thread
    add_message(tdir, from_="king", to=target, body=prompt)

    if json_output:
        responses = c.query_to_thread(prompt, base, thread_id)
        c.save_sessions(base)

        output = {
            "thread_id": thread_id,
            "responses": {
                name: {
                    "text": r.text,
                    "error": r.error,
                    "elapsed": r.elapsed,
                    "backend": r.backend,
                    "model": r.model,
                    "model_source": r.model_source,
                    "effort": r.effort,
                    "effort_source": r.effort_source,
                    "cli_version": r.cli_version,
                }
                for name, r in responses.items()
            },
        }
        console.print_json(json.dumps(output, indent=2))
        return

    # --async mode: dispatch agents in background, then watch
    member_names_str = ", ".join(member_names)
    console.print(f"[dim]Thread: {thread_id}[/dim]")
    console.print(f"[dim]Querying: {member_names_str}...[/dim]\n")
    if async_mode:
        worker_cmd = [
            sys.executable,
            "-m",
            "kingdom.council.worker",
            "--base",
            str(base),
            "--thread-id",
            thread_id,
            "--prompt",
            prompt,
            "--timeout",
            str(timeout),
            "--phase",
            phase,
        ]
        if target != "all":
            worker_cmd.extend(["--to", target])
        if writable:
            worker_cmd.append("--writable")

        # The detached worker has no TTY and may outlive a per-call host hook.
        worker_env = os.environ.copy()
        if context := resolve_execution_context():
            worker_env.update(KD_HOST=context.host, KD_CONTEXT=context.session_id)

        subprocess.Popen(
            worker_cmd,
            env=worker_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )

        if no_watch:
            typer.echo(f"Dispatched — use `kd council watch {thread_id}` to see responses")
            return

        # Fall through to watch — poll thread dir and render panels as they arrive
        watch_thread(thread_id=thread_id, timeout=timeout + 30)
        return

    def on_response(name, response):
        render_response(response, console)

    c.query_to_thread(prompt, base, thread_id, callback=on_response)
    c.save_sessions(base)


def detect_base_branch() -> str:
    """Detect the default base branch (main or master)."""
    for candidate in ("origin/main", "origin/master", "main", "master"):
        result = subprocess.run(
            ["git", "rev-parse", "--verify", candidate],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return candidate
    return "master"


@council_app.command("review", help="Ask the council to review code changes.")
def council_review(
    ticket_id: Annotated[
        str | None, typer.Option("--ticket", help="Ticket to review against. Defaults to this Hand's current ticket.")
    ] = None,
    base_branch: Annotated[str | None, typer.Option("--base", "-b", help="Base branch to diff against.")] = None,
    to: Annotated[str | None, typer.Option("--to", help="Send to a specific member only.")] = None,
    async_mode: Annotated[
        bool, typer.Option("--async", help="Dispatch in background, then watch for responses.")
    ] = False,
    no_watch: Annotated[bool, typer.Option("--no-watch", help="With --async, dispatch only without watching.")] = False,
    writable: Annotated[
        bool, typer.Option("--writable", "-w", help="Grant council members full write permissions.")
    ] = False,
) -> None:
    """Generate a changed-files summary and ask the council to review it."""
    base = require_project_root()
    from kingdom.cli.helpers import resolve_ticket_or_exit
    from kingdom.council.review import build_review_prompt
    from kingdom.ticket import bound_ticket

    if ticket_id:
        match = resolve_ticket_or_exit(base, ticket_id)
    else:
        context = resolve_execution_context()
        binding = read_execution_ticket_context(base, context) if context else None
        match = bound_ticket(base, binding) if binding and binding.get("active") is not False else None

    if base_branch is None:
        base_branch = detect_base_branch()

    merge_base_result = subprocess.run(
        ["git", "merge-base", base_branch, "HEAD"],
        capture_output=True,
        text=True,
    )
    if merge_base_result.returncode != 0:
        print_error(f"Failed to find merge base with {base_branch}: {merge_base_result.stderr.strip()}")
        raise typer.Exit(code=1)

    merge_base = merge_base_result.stdout.strip()
    stat_result = subprocess.run(
        ["git", "diff", "--stat", merge_base],
        capture_output=True,
        text=True,
    )
    if stat_result.returncode != 0:
        print_error(f"Failed to generate diff against {base_branch}: {stat_result.stderr.strip()}")
        raise typer.Exit(code=1)

    stat_output = stat_result.stdout.strip()
    untracked_result = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
        capture_output=True,
    )
    if untracked_result.returncode != 0:
        error = os.fsdecode(untracked_result.stderr).strip()
        print_error(f"Failed to inspect untracked files: {error}")
        raise typer.Exit(code=1)

    untracked_paths = [os.fsdecode(path) for path in untracked_result.stdout.split(b"\0") if path]
    if untracked_paths:
        if stat_output:
            typer.echo("Warning: untracked files are excluded from the review:")
        else:
            typer.echo("Untracked files cannot be included in the review:")
        for path in untracked_paths[:10]:
            typer.echo(f"  {json.dumps(path)}")
        if len(untracked_paths) > 10:
            typer.echo(f"  ... and {len(untracked_paths) - 10} more")
        typer.echo(f"Run `git add <paths>` (or commit them), then rerun `kd council review --base {base_branch}`.")
        if not stat_output:
            raise typer.Exit(code=1)

    if not stat_output:
        typer.echo(f"No changes since {base_branch}: no committed, staged, or unstaged changes.")
        raise typer.Exit(code=0)

    # Get commit log and current branch for context
    log_result = subprocess.run(
        ["git", "log", "--oneline", f"{base_branch}..HEAD"],
        capture_output=True,
        text=True,
    )
    commits = log_result.stdout.strip()

    branch_result = subprocess.run(
        ["git", "branch", "--show-current"],
        capture_output=True,
        text=True,
    )
    current_branch = branch_result.stdout.strip()

    typer.echo(
        f"Reviewing with ticket {match.ticket.id} — {match.ticket.title}"
        if match
        else "Reviewing the diff without a ticket."
    )
    review_prompt = build_review_prompt(
        changed_files=stat_output,
        base_branch=base_branch,
        branch=current_branch,
        commits=commits,
        ticket_title=match.ticket.title if match else "",
        ticket_body=match.ticket.body if match else "",
        ticket_path=str(match.path) if match else "",
    )

    # Delegate to council_ask — new thread by default now
    council_ask(
        prompt=review_prompt,
        to=to,
        json_output=False,
        async_mode=async_mode,
        no_watch=no_watch,
        writable=writable,
        phase="review",
    )


@council_app.command("reset", help="Clear council sessions.")
def council_reset(
    member_name: Annotated[str | None, typer.Option("--member", help="Reset only this member's session.")] = None,
    force: Annotated[bool, typer.Option("--force", "-f", help="Skip confirmation prompt.")] = False,
) -> None:
    """Clear council member sessions. Use --member to reset a single member."""
    base = require_project_root()

    c = create_council(base)

    if member_name:
        m = c.get_member(member_name)
        if m is None:
            available = ", ".join(sorted(mem.name for mem in c.members))
            print_error(f"Unknown member: {member_name}")
            error_console.print(f"Available: {available}")
            raise typer.Exit(code=1)
        if not force:
            typer.confirm(f"Clear session for {member_name}?", abort=True)
        m.reset_session()
        c.save_sessions(base)
        typer.echo(f"Session cleared for {member_name}")
    else:
        if not force:
            member_names = ", ".join(sorted(mem.name for mem in c.members))
            typer.confirm(f"Clear all council sessions ({member_names})?", abort=True)
        c.reset_sessions()
        c.save_sessions(base)
        typer.echo("All sessions cleared")


def group_messages_into_turns(messages: list) -> list[list]:
    """Group messages into conversational turns.

    A turn = one king message + all member responses before the next king message.
    Messages before the first king message (if any) form turn 0.
    """
    if not messages:
        return []

    turns: list[list] = []
    current_turn: list = []

    for msg in messages:
        if msg.from_ == "king" and current_turn:
            turns.append(current_turn)
            current_turn = []
        current_turn.append(msg)

    if current_turn:
        turns.append(current_turn)

    return turns


def print_turn(console: Console, turn_msgs: list, turn_number: int, total_turns: int) -> None:
    """Print a single conversational turn with header and separator."""
    first_msg = turn_msgs[0]
    ts = first_msg.timestamp.strftime("%Y-%m-%d %H:%M:%S")
    console.print(f"[bold cyan]── Turn {turn_number}/{total_turns} ── {ts} ──[/bold cyan]")
    console.print()

    for msg in turn_msgs:
        msg_ts = msg.timestamp.strftime("%H:%M:%S")
        subtitle = f"{msg_ts} · to {msg.to}"
        if msg.status and msg.status != "complete":
            subtitle += f" · {msg.status}"
        header = f"## [{subtitle}] {msg.from_}"
        console.print(Markdown(f"{header}\n\n{msg.body}"))
        console.print()


@council_app.command("show", help="Display a council thread.")
def council_show(
    thread_id: Annotated[str | None, typer.Argument(help="Thread ID.")] = None,
    last_n: Annotated[int | None, typer.Option("--last", help="Show last N turns.")] = None,
    show_all: Annotated[bool, typer.Option("--all", help="Show full thread history.")] = False,
) -> None:
    """Display a council thread's message history."""
    from kingdom.thread import list_messages, thread_dir_for_location

    base = require_project_root()
    console = Console()

    # Resolve via archive-aware location lookup
    loc = resolve_council_thread_location(base, thread_id, command="show")
    resolved_id = loc.meta.id

    tdir = thread_dir_for_location(base, loc)
    messages = list_messages(tdir)
    if not messages:
        if loc.archived:
            print_error(f"Thread {resolved_id}: no messages (archived from {loc.branch}).")
        else:
            print_error(f'Thread {resolved_id}: no messages. Send one with `kd council ask "prompt"`.')
        raise typer.Exit(code=1)

    turns = group_messages_into_turns(messages)
    total_turns = len(turns)
    total_msgs = len(messages)

    # Determine which turns to show
    if show_all:
        visible_turns = turns
        start_index = 0
    elif last_n is not None:
        n = min(last_n, total_turns)
        visible_turns = turns[-n:]
        start_index = total_turns - n
    else:
        # Default: show only the latest turn
        visible_turns = turns[-1:]
        start_index = total_turns - 1

    visible_msgs = sum(len(t) for t in visible_turns)
    hidden_turns = total_turns - len(visible_turns)

    def pl(n: int, word: str) -> str:
        return f"{n} {word}" if n == 1 else f"{n} {word}s"

    # Show thread header with archived label
    header = f"[bold]Thread: {resolved_id}[/bold]"
    if loc.archived:
        header += f"  [yellow]\\[archived — {loc.branch}][/yellow]"
    console.print(header)
    if hidden_turns > 0:
        console.print(
            f"[dim]Showing {pl(len(visible_turns), 'turn')} of {total_turns} "
            f"({pl(visible_msgs, 'message')} of {total_msgs}). "
            f"Use --all for full history.[/dim]"
        )
    else:
        console.print(f"[dim]{pl(total_turns, 'turn')}, {pl(total_msgs, 'message')}[/dim]")
    console.print()

    for i, turn_msgs in enumerate(visible_turns):
        turn_number = start_index + i + 1
        print_turn(console, turn_msgs, turn_number, total_turns)


@council_app.command("list", help="List all council threads.")
@council_app.command("ls", hidden=True)
def council_list(
    show_all: Annotated[bool, typer.Option("--all", help="Show threads from all branches including archived.")] = False,
    output_json: Annotated[bool, typer.Option("--json", help="Output as JSON.")] = False,
) -> None:
    """Show all council threads with topic summary and member status."""
    from kingdom.thread import (
        MEMBER_ERRORED,
        MEMBER_PENDING,
        MEMBER_RESPONDED,
        MEMBER_RUNNING,
        MEMBER_TIMED_OUT,
        ThreadLocation,
        list_all_threads,
        list_messages,
        list_threads,
        round_status,
        thread_dir_for_location,
    )

    base = require_project_root()
    current = get_current_thread(base)
    console = Console()

    state_symbols = {
        MEMBER_RESPONDED: ("[green]\u2713[/green]", "responded"),
        MEMBER_RUNNING: ("[yellow]\u25cb[/yellow]", "running"),
        MEMBER_ERRORED: ("[red]\u2717[/red]", "errored"),
        MEMBER_TIMED_OUT: ("[red]\u29d6[/red]", "timed out"),
        MEMBER_PENDING: ("[dim]\u2026[/dim]", "pending"),
    }

    locations = (
        list_all_threads(base, pattern="council")
        if show_all
        else [ThreadLocation(t) for t in list_threads(base) if t.pattern == "council"]
    )
    if not locations and not output_json:
        typer.echo('No council threads. Start one with `kd council ask "prompt"`.')
        return

    data = []
    for loc in locations:
        t = loc.meta
        tdir = thread_dir_for_location(base, loc)
        messages = list_messages(tdir)
        topic = thread_topic(messages)
        is_current = loc.branch is None and t.id == current
        members = {}
        if not show_all:
            status = round_status(tdir, t, messages)
            members = {name: ms.state for name, ms in sorted(status.member_states.items())}
        if output_json:
            row = {
                "id": t.id,
                "created_at": t.created_at.isoformat(),
                "message_count": len(messages),
                "topic": topic,
                "current": is_current,
            }
            if show_all:
                row.update(branch=loc.branch, archived=loc.archived)
            else:
                row["members"] = members
            data.append(row)
            continue

        marker = "[bold] *[/bold]" if is_current else ""
        label = ""
        if show_all:
            label = (
                f"  [yellow]\\[archived — {loc.branch}][/yellow]"
                if loc.archived
                else f"  [dim]\\[{loc.branch or 'project'}][/dim]"
            )
        count = f"[dim]{len(messages)} msg{'s' if len(messages) != 1 else ''}[/dim]"
        console.print(f"[bold]{t.id}[/bold]  [dim]{t.created_at:%Y-%m-%d %H:%M}[/dim]  {count}{label}{marker}")
        if topic:
            console.print(f"  {topic}", markup=False)
        if members:
            console.print("  " + "  ".join(f"{state_symbols[state][0]} {name}" for name, state in members.items()))
        console.print()

    if output_json:
        typer.echo(json.dumps(data, indent=2))
    elif not show_all:
        legend = " ".join(f"{symbol} {label}" for symbol, label in state_symbols.values())
        console.print(f"[dim]{legend}[/dim]")


@council_app.command("status", help="Show response status for council threads.")
def council_status(
    thread_id: Annotated[str | None, typer.Argument(help="Thread ID (defaults to current/most recent).")] = None,
    all_threads: Annotated[bool, typer.Option("--all", help="Show status for all threads.")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show log file paths.")] = False,
    output_json: Annotated[bool, typer.Option("--json", help="Output as JSON.")] = False,
) -> None:
    """Show which councillors have responded and which are still pending."""
    from kingdom.thread import list_threads, thread_response_status

    base = require_project_root()

    def thread_status_to_dict(ts: ThreadStatus) -> dict:
        members = {}
        for name in sorted(ts.member_states):
            ms = ts.member_states[name]
            entry: dict = {"state": ms.state}
            if ms.error:
                entry["error"] = ms.error
            members[name] = entry
        return {
            "thread_id": ts.thread_id,
            "expected": sorted(ts.expected),
            "responded": sorted(ts.responded),
            "pending": sorted(ts.pending),
            "members": members,
        }

    if all_threads:
        threads = list_threads(base)
        council_threads = [t for t in threads if t.pattern == "council"]
        if not council_threads:
            if output_json:
                typer.echo("[]")
            else:
                typer.echo('No council threads. Start one with `kd council ask "prompt"`.')
            return
        if output_json:
            data = []
            for t in council_threads:
                status = thread_response_status(base, t.id)
                data.append(thread_status_to_dict(status))
            typer.echo(json.dumps(data, indent=2))
            return
        for t in council_threads:
            status = thread_response_status(base, t.id)
            print_thread_status(status, base, verbose)
            typer.echo()
        return

    # Single thread mode
    thread_id = resolve_council_thread_location(base, thread_id, command="status").meta.id

    status = thread_response_status(base, thread_id)
    if output_json:
        typer.echo(json.dumps(thread_status_to_dict(status), indent=2))
        return
    print_thread_status(status, base, verbose)


def print_thread_status(status: ThreadStatus, base: Path, verbose: bool = False) -> None:
    """Print response status for a single thread with rich per-member states."""
    from kingdom.thread import (
        MEMBER_ERRORED,
        MEMBER_PENDING,
        MEMBER_RESPONDED,
        MEMBER_RUNNING,
        MEMBER_TIMED_OUT,
        thread_dir,
    )

    # Overall thread state
    has_errors = any(ms.state in (MEMBER_ERRORED, MEMBER_TIMED_OUT) for ms in status.member_states.values())
    has_running = any(ms.state == MEMBER_RUNNING for ms in status.member_states.values())

    if not status.pending and not has_errors:
        state_label = "[green]complete[/green]"
    elif has_running:
        state_label = "[blue]running[/blue]"
    elif has_errors and not status.pending:
        state_label = "[red]errors[/red]"
    else:
        state_label = "[yellow]waiting[/yellow]"

    console = Console(soft_wrap=True)
    console.print(f"{status.thread_id}  [{state_label}]")

    if verbose:
        tdir = thread_dir(base, status.thread_id)
        console.print(f"  [dim]thread: {tdir.relative_to(base)}[/dim]")

    STATE_STYLES = {
        MEMBER_RESPONDED: "[green]responded[/green]",
        MEMBER_RUNNING: "[blue]running[/blue]",
        MEMBER_ERRORED: "[red]errored[/red]",
        MEMBER_TIMED_OUT: "[red]timed out[/red]",
        MEMBER_PENDING: "[yellow]pending[/yellow]",
    }

    for name in sorted(status.expected):
        ms = status.member_states[name]
        styled = STATE_STYLES.get(ms.state, ms.state)
        line = f"  {name}: {styled}"
        if verbose and ms.error:
            err_preview = ms.error.replace("\n", " ")[:80]
            line += f"  [dim]{err_preview}[/dim]"

        if verbose:
            log_file = logs_root(base) / f"council-{name}.log"
            if log_file.exists():
                line += f"  [dim]log={log_file.relative_to(base)}[/dim]"

        console.print(line)


def watch_thread(
    thread_id: str | None = None,
    timeout: int = 300,
) -> None:
    """Core watch logic — poll a thread, tail stream files, and render responses.

    While waiting for members to respond, tails .stream-{member}.jsonl files
    and displays incremental text as it arrives. When the finalized message file
    lands, renders the full response panel.

    Args:
        thread_id: Thread to watch (defaults to current).
        timeout: Max seconds to wait.
    """
    from rich.live import Live
    from rich.text import Text

    from kingdom.agent import resolve_all_agents
    from kingdom.config import load_config
    from kingdom.council.base import AgentResponse
    from kingdom.thread import list_messages, round_status
    from kingdom.tui.poll import tail_stream_file

    base = require_project_root()
    console = Console()

    # Resolve thread_id
    meta = resolve_council_thread_location(base, thread_id, command="watch").meta
    thread_id = meta.id

    tdir = thread_dir(base, thread_id)

    messages = list_messages(tdir)
    expected_members = round_status(tdir, meta, messages).expected

    member_backends: dict[str, str] = {}
    try:
        cfg = load_config(base)
        agent_configs = resolve_all_agents(cfg.agents)
        for name in expected_members:
            ac = agent_configs.get(name)
            if ac:
                member_backends[name] = ac.backend
    except (KeyError, OSError, TypeError, ValueError) as exc:
        console.print(
            f"[yellow]Warning:[/yellow] stream preview disabled ({exc}); finalized messages will still appear."
        )

    console.print(f"[bold]Watching: {thread_id}[/bold]")
    console.print(f"[dim]Expecting: {', '.join(sorted(expected_members))}[/dim]\n")

    # Track which messages we've already rendered
    seen_sequences: set[int] = set()
    responded_members: set[str] = set()

    # Find the most recent king ask so we only consider responses to it
    last_ask_seq = 0
    for msg in messages:
        if msg.from_ == "king":
            last_ask_seq = msg.sequence

    # Render existing agent responses that came after the latest ask
    for msg in messages:
        seen_sequences.add(msg.sequence)
        if msg.sequence <= last_ask_seq:
            continue
        if msg.from_ != "king" and msg.from_ in expected_members:
            responded_members.add(msg.from_)
            response = AgentResponse(name=msg.from_, text=msg.body, elapsed=0.0)
            render_response(response, console)

    if responded_members >= expected_members:
        console.print("[dim]All members have responded.[/dim]")
        return

    # Stream tracking state
    stream_positions: dict[str, int] = {}  # member -> file byte offset
    accumulated_text: dict[str, str] = {}  # member -> accumulated streamed text
    streaming_members: set[str] = set()  # members with active stream files

    def build_status_display() -> Text:
        """Build a multi-line status display for the live area."""
        elapsed = int(time.monotonic() - start_time)
        lines: list[str] = []
        waiting = expected_members - responded_members

        for name in sorted(waiting):
            if name in streaming_members and name in accumulated_text:
                chars = len(accumulated_text[name])
                # Show last ~60 chars as preview
                preview = accumulated_text[name][-60:].replace("\n", " ")
                if len(accumulated_text[name]) > 60:
                    preview = "..." + preview
                lines.append(f"  {name}: streaming ({chars} chars) {preview}")
            else:
                lines.append(f"  {name}: waiting...")

        header = f"[{elapsed}s] Waiting for {len(waiting)} member(s):"
        return Text("\n".join([header, *lines]))

    def read_stream_files() -> None:
        """Read new lines from .stream-{member}.jsonl files via tail_stream_file."""
        for name in expected_members - responded_members:
            stream_file = tdir / f".stream-{name}.jsonl"
            if not stream_file.exists():
                if name in streaming_members:
                    streaming_members.discard(name)
                    stream_positions.pop(name, None)
                continue

            streaming_members.add(name)
            backend = member_backends.get(name, "claude_code")
            pos = stream_positions.get(name, 0)

            # Detect file recreation (retry): file smaller than our offset
            try:
                file_size = stream_file.stat().st_size
                if file_size < pos:
                    pos = 0
                    accumulated_text.pop(name, None)
            except OSError:
                continue

            if file_size <= pos:
                continue

            text, _thinking, _tools = tail_stream_file(stream_file, pos, backend)
            stream_positions[name] = file_size
            if text:
                accumulated_text.setdefault(name, "")
                accumulated_text[name] += text

    # Poll for new messages with live streaming display
    start_time = time.monotonic()
    try:
        with Live(build_status_display(), console=console, refresh_per_second=4) as live:
            while time.monotonic() - start_time < timeout:
                time.sleep(0.25)

                # Read stream files for live text
                read_stream_files()

                # Check for finalized messages
                messages = list_messages(tdir)
                for msg in messages:
                    if msg.sequence in seen_sequences:
                        continue
                    seen_sequences.add(msg.sequence)

                    if msg.from_ != "king" and msg.from_ in expected_members:
                        responded_members.add(msg.from_)
                        streaming_members.discard(msg.from_)
                        accumulated_text.pop(msg.from_, None)
                        stream_positions.pop(msg.from_, None)
                        # Print final response above the live area
                        response = AgentResponse(name=msg.from_, text=msg.body, elapsed=0.0)
                        live.console.print()
                        render_response(response, live.console)

                if responded_members >= expected_members:
                    live.update(Text(""))
                    live.console.print("[dim]All members have responded.[/dim]")
                    return

                live.update(build_status_display())
    except KeyboardInterrupt:
        console.print("\n[dim]Watch interrupted.[/dim]")
        return

    console.print(f"[yellow]Timeout after {timeout}s. Received from: {', '.join(sorted(responded_members))}[/yellow]")
    missing = expected_members - responded_members
    if missing:
        console.print(f"[yellow]Missing: {', '.join(sorted(missing))}[/yellow]")


@council_app.command("watch", help="Watch a council thread for incoming responses.")
def council_watch(
    thread_id: Annotated[str | None, typer.Argument(help="Thread ID (defaults to current).")] = None,
    timeout: Annotated[int, typer.Option("--timeout", help="Max seconds to wait.")] = 300,
) -> None:
    """Watch a council thread and render agent responses as they arrive."""
    watch_thread(thread_id=thread_id, timeout=timeout)


@council_app.command("retry", help="Re-query failed or missing members in a thread.")
def council_retry(
    thread_id: Annotated[str | None, typer.Argument(help="Thread ID (defaults to current).")] = None,
    timeout: Annotated[int | None, typer.Option("--timeout", help="Per-model timeout in seconds.")] = None,
) -> None:
    """Re-query only the members that failed or didn't respond in the last round.

    Uses the original prompt from the most recent king message in the thread.
    """
    from kingdom.thread import MEMBER_RESPONDED, list_messages, round_status

    base = require_project_root()
    console = Console()

    # Resolve thread_id
    meta = resolve_council_thread_location(base, thread_id, command="retry").meta
    thread_id = meta.id
    tdir = thread_dir(base, thread_id)
    messages = list_messages(tdir)

    last_king_msg = next((msg for msg in reversed(messages) if msg.from_ == "king"), None)
    if last_king_msg is None:
        print_error('No king message found in thread. Send one first with `kd council ask "prompt"`.')
        raise typer.Exit(code=1)

    prompt = last_king_msg.body

    status = round_status(tdir, meta, messages)
    failed = {name for name, member in status.member_states.items() if member.state != MEMBER_RESPONDED}
    if not failed:
        typer.echo("All members responded successfully. Nothing to retry.")
        return

    # Set up council filtered to failed members only
    c = create_council(base, timeout=timeout, phase=meta.phase)
    c.members = [m for m in c.members if m.name in failed]

    if not c.members:
        print_error(f"Failed members ({', '.join(sorted(failed))}) not found in council config.")
        raise typer.Exit(code=1)

    member_names_str = ", ".join(m.name for m in c.members)
    console.print(f"[dim]Thread: {thread_id}[/dim]")
    console.print(f"[dim]Retrying: {member_names_str}[/dim]\n")

    def on_response(name, response):
        render_response(response, console)

    c.query_to_thread(prompt, base, thread_id, callback=on_response)
    c.save_sessions(base)


def render_response(response, console):
    """Render a single AgentResponse as Markdown."""
    if response.error:
        content = f"> **Error:** {response.error}\n\n"
        if response.text:
            content += response.text
        else:
            content += "*No response*"
    else:
        content = response.text if response.text else "*No response*"

    from kingdom.tui.widgets import format_elapsed

    console.print(Markdown(f"## {response.name}\n\n{content}"))
    console.print(f"[dim]{format_elapsed(response.elapsed)}[/dim]", justify="right")
    console.print()


# ---------------------------------------------------------------------------
# kd council chat — TUI council chat
# ---------------------------------------------------------------------------


@council_app.command("chat", help="Open council chat TUI.")
def council_chat(
    thread_id: Annotated[str | None, typer.Argument(help="Thread ID to open.")] = None,
    debug: Annotated[
        bool,
        typer.Option(
            "--debug",
            help="Preserve per-member stream NDJSON files as .debug-stream-*.jsonl in the thread directory.",
        ),
    ] = False,
    writable: Annotated[
        bool, typer.Option("--writable", "-w", help="Grant council members full write permissions.")
    ] = False,
    color: Annotated[
        str,
        typer.Option(
            "--color",
            help="Color mode: auto, truecolor, ansi, none.",
            click_type=click.Choice(["auto", "truecolor", "ansi", "none"]),
        ),
    ] = "auto",
) -> None:
    """Open the council chat TUI.

    Creates a new thread by default, or opens an existing one by ID.
    """
    from kingdom.config import load_config
    from kingdom.thread import create_thread, thread_dir_for_location

    base = require_project_root()
    cfg = load_config(base)

    if thread_id:
        # Use archive-aware resolution
        loc = resolve_council_thread_location(base, thread_id, command="chat")
        if loc.archived:
            # Archived threads are read-only — show full history instead of TUI
            from kingdom.thread import list_messages

            console = Console()
            tdir = thread_dir_for_location(base, loc)
            messages = list_messages(tdir)
            if not messages:
                print_error(f"Thread {loc.meta.id}: no messages.")
                raise typer.Exit(code=1)
            console.print(f"[bold]Thread: {loc.meta.id}[/bold]  [yellow]\\[archived — {loc.branch}][/yellow]")
            console.print("[dim]Archived threads are read-only. Showing full history.[/dim]")
            console.print()
            turns = group_messages_into_turns(messages)
            for i, turn_msgs in enumerate(turns):
                print_turn(console, turn_msgs, i + 1, len(turns))
            return
        tid = loc.meta.id
        directory = thread_dir_for_location(base, loc)
        if loc.branch is None:
            set_current_thread(base, tid)
    else:
        # Default: new thread (same as ask)
        tid = f"council-{secrets.token_hex(2)}"
        member_names = cfg.council.members or list(cfg.agents)
        create_thread(base, tid, ["king", *member_names], "council")
        set_current_thread(base, tid)
        directory = thread_dir(base, tid)

    from kingdom.tui.app import ChatApp
    from kingdom.tui.terminal import in_tmux_control_mode

    # Resolve color mode
    explicit_color = color != "auto"
    if color == "auto":
        use_ansi = in_tmux_control_mode()
        if use_ansi:
            typer.echo("Detected tmux control mode (-CC) — using ANSI colors for compatibility.")
    elif color == "ansi":
        use_ansi = True
    elif color == "none":
        os.environ["NO_COLOR"] = "1"
        use_ansi = True
    else:  # truecolor
        use_ansi = False

    app_instance = ChatApp(
        base=base, directory=directory, thread_id=tid, debug_streams=debug, writable=writable, ansi_color=use_ansi
    )

    try:
        app_instance.run()
    except AttributeError as exc:
        if "_color" not in str(exc) or explicit_color:
            raise
        # Crash fallback: retry once with ANSI color mode (only when --color was auto)
        typer.echo()
        typer.echo("TUI crashed with a color rendering error. Retrying with ANSI color mode...")
        typer.echo("Hint: run with --color ansi to skip auto-detection, or --color none to disable colors.")
        app_instance = ChatApp(
            base=base, directory=directory, thread_id=tid, debug_streams=debug, writable=writable, ansi_color=True
        )
        app_instance.run()
