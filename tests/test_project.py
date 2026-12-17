"""The restart test: each checkout sees the same work, even without sessions."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from kingdom.cli import app


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=test@example.com", "-c", "user.name=Test", "-c", "commit.gpgsign=false", *args],
        cwd=root,
        check=True,
    )


def kd(*args: str, hand: str = "jim") -> str:
    result = CliRunner().invoke(app, args, env={"KD_CONTEXT": hand})
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout.strip()


def create(*args: str) -> str:
    return Path(kd("tk", "create", *args).splitlines()[-1]).stem


def test_linked_worktree_preserves_carriage_return_in_main_path(tmp_path: Path) -> None:
    from kingdom.state import project_checkout

    main = tmp_path / "main\rcheckout"
    main.mkdir()
    linked = tmp_path / "linked"
    git(main, "init", "-b", "main")
    git(main, "commit", "--allow-empty", "-m", "init")
    git(main, "worktree", "add", "-b", "other", str(linked))

    assert project_checkout(linked) == main.resolve()


def test_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    main = tmp_path / "main"
    main.mkdir()
    linked = tmp_path / "linked"
    git(main, "init", "-b", "main")
    git(main, "commit", "--allow-empty", "-m", "init")
    git(main, "worktree", "add", "-b", "other", str(linked))
    subdir = linked / "src"
    subdir.mkdir()
    monkeypatch.chdir(subdir)
    epic = create("Search", "--type", "epic")
    assert not (linked / ".kd").exists()
    assert (main / ".kd/tickets" / f"{epic}.md").exists()
    git(main, "check-ignore", f".kd/tickets/{epic}.md")
    (linked / ".kd/tickets").mkdir(parents=True)
    copy = linked / ".kd/tickets" / f"{epic}.md"
    copy.write_text("leave untouched")
    git(linked, "add", "-f", str(copy))
    git(linked, "commit", "-m", "Tracked legacy copy")
    assert kd("tk", "find", epic) == str(main / f".kd/tickets/{epic}.md")
    (subdir / "change.py").write_text("linked change")
    git(linked, "add", "src/change.py")
    with patch("kingdom.cli.council.council_ask") as ask:
        kd("council", "review", "--base", "main", "--ticket", epic)
        assert "src/change.py" in ask.call_args.kwargs["prompt"]
        assert "Search" in ask.call_args.kwargs["prompt"]
    from kingdom.cli.hook import runtime_dir

    assert runtime_dir(str(subdir)) == main / ".kd/runtime"
    assert not (linked / ".kd/runtime").exists()
    kd("tk", "log", epic, "Linked review")
    children = [create(title, "--parent", epic) for title in ("Index", "Export", "Test")]
    standalone = [create("Login"), create("Billing")]
    idea = create("Later", "--backlog")
    hands = [*children, *standalone]
    for i, tid in enumerate(hands):
        monkeypatch.chdir(main if i % 2 else subdir)
        kd("tk", "start", tid, hand=str(i))
    monkeypatch.chdir(main)
    before = json.loads(kd("status", "--json"))
    assert len(before["contexts"]) == 5
    assert {p["id"] for p in before["projects"]} == {epic, *standalone}
    assert idea not in kd("tk", "ls")
    assert idea in kd("tk", "ls", "--backlog")
    for i, tid in enumerate(hands):
        assert kd("tk", "current", "--id", hand=str(i)) == tid
    assert copy.read_text() == "leave untouched"
    assert "leave untouched" not in kd("tk", "show", epic)
    git(linked, "commit", "-m", "Feature")
    git(main, "worktree", "remove", str(linked))
    assert "Linked review" in kd("tk", "show", epic)
    shutil.rmtree(main / ".kd/runtime")
    after = json.loads(kd("status", "--json"))
    assert not after["contexts"]
    assert after["projects"] == before["projects"]
    assert all(name in kd("status") for name in ("Search", "Login", "Billing"))
    kd("tk", "start", children[0], hand="fresh")
    assert kd("tk", "current", "--id", hand="fresh") == children[0]


@pytest.fixture
def fresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("KD_SKILL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    git(tmp_path, "init", "-b", "main")
    return tmp_path


def test_upgrade_finds_tickets_even_without_main_store(fresh: Path) -> None:
    git(fresh, "commit", "--allow-empty", "-m", "init")
    linked = fresh / "linked"
    git(fresh, "worktree", "add", "-b", "other", str(linked))
    ticket = linked / ".kd/tickets/abc1234.md"
    ticket.parent.mkdir(parents=True)
    ticket.write_text("Only copy")
    runner = CliRunner()
    first = runner.invoke(app, ["status"])
    assert "1 ticket file" in first.stderr and "kd doctor" in first.stderr
    assert "kd doctor" not in runner.invoke(app, ["status"]).stderr
    with patch("kingdom.cli.get_doctor_checks", return_value=[]):
        report = runner.invoke(app, ["doctor", "--json"])
    assert json.loads(report.stdout)["worktrees"][0]["path"] == str(ticket)
    assert not (fresh / ".kd").exists()
    assert ticket.read_text() == "Only copy"


def test_upgrade_warns_once_and_doctor_rechecks_linked_copies(fresh: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kingdom.state import ensure_base_layout
    from kingdom.ticket import Ticket, write_ticket

    ensure_base_layout(fresh)
    git(fresh, "commit", "--allow-empty", "-m", "init")
    linked = fresh / "other checkout"
    git(fresh, "worktree", "add", "-b", "other", str(linked))
    (linked / ".gitignore").write_text(".kd/\n")
    same = Path(".kd/backlog/tickets/aaaa.md")
    changed = Path(".kd/branches/feature/tickets/aaaa.md")
    missing = Path(".kd/archive/old/tickets/bbbb.md")
    for relative in [same, changed]:
        write_ticket(Ticket(id="aaaa", title="Original", status="open"), fresh / relative)
        (linked / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fresh / relative, linked / relative)
    (linked / changed).write_text("Local edits")
    (linked / missing).parent.mkdir(parents=True)
    (linked / missing).write_text("Only copy")
    git(linked, "check-ignore", str(missing))
    runner = CliRunner()
    monkeypatch.chdir(linked)
    with patch("kingdom.cli.worktree_ticket_issues") as scan:
        json.loads(kd("status", "--json"))
        kd("tk", "ls")
        scan.assert_not_called()
    first = runner.invoke(app, ["status"])
    assert first.exit_code == 0, first.output
    assert "2 ticket files" in first.stderr and "kd doctor" in first.stderr
    monkeypatch.chdir(fresh)
    with patch("kingdom.cli.worktree_ticket_issues") as scan:
        assert "kd doctor" not in runner.invoke(app, ["status"]).output
        scan.assert_not_called()

    def snapshot() -> dict[Path, bytes]:
        return {p: p.read_bytes() for tree in [fresh, linked] for p in (tree / ".kd").rglob("*") if p.is_file()}

    with (
        patch("kingdom.cli.get_doctor_checks", return_value=[]),
        patch("kingdom.cli.host_install_issues", return_value=[]),
    ):
        before = snapshot()
        human = runner.invoke(app, ["doctor"])
        machine = runner.invoke(app, ["doctor", "--json"])
        assert human.exit_code == machine.exit_code == 1
        assert str(linked / missing) in human.stdout and str(fresh / changed) in human.stdout
        assert {issue["path"]: issue["code"] for issue in json.loads(machine.stdout)["worktrees"]} == {
            str(linked / changed): "worktree.ticket_differs",
            str(linked / missing): "worktree.ticket_only",
        }
        assert snapshot() == before
        shutil.copyfile(fresh / changed, linked / changed)
        (linked / missing).unlink()
        assert json.loads(kd("doctor", "--json"))["worktrees"] == []


def test_in_place_lifecycle_and_shared_focus(fresh: Path) -> None:
    first = create("Later", "--backlog")
    assert (fresh / "home/.claude/skills/kingdom/SKILL.md").exists()
    path = fresh / f".kd/tickets/{first}.md"
    assert "status: backlog" in path.read_text()
    path.write_text(path.read_text().replace("status:", 'branch: "work/main"\nstatus:') + "\n## Notes\n\nTest handoff")
    second = create("Second")
    assert "status: open" in kd("tk", "show", second)
    assert CliRunner().invoke(app, ["tk", "pull", first, "missing"]).exit_code == 1
    assert "status: backlog" in path.read_text()
    kd("tk", "pull", first)
    assert first in kd("tk", "ls")
    kd("tk", "start", first, hand="a")
    kd("tk", "start", first, hand="b")
    assert len(json.loads(kd("status", "--json"))["contexts"]) == 2
    activity = kd("status")
    assert "kingdom:a" in activity and "kingdom:b" in activity
    assert "Test handoff" in kd("tk", "show", hand="a")
    kd("tk", "start", second, hand="a")
    assert kd("tk", "current", "--id", hand="b") == first
    kd("tk", "defer", first, "--reason", "Next week")
    assert first not in kd("tk", "ls")
    assert first in kd("tk", "ls", "--backlog")
    kd("tk", "pull", first, "--start", hand="b")
    kd("tk", "close", first, "--reason", "Verified")
    assert kd("tk", "current", "--id", hand="a") == second
    kd("tk", "reopen", first)
    assert Path(kd("tk", "find", first)) == path
    assert all(text in path.read_text() for text in ('branch: "work/main"', "Test handoff", "Next week", "Verified"))


def test_legacy_inventory(fresh: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = fresh / ".kd"
    expected = {}
    for folder, tid in (
        ("branches/long-running-work", "0de8"),
        ("backlog", "0de8"),
        ("archive/backlog", "0de8"),
        ("branches/old", "a3f9"),
        ("backlog", "a3f92bc"),
    ):
        path = root / folder / f"tickets/{tid}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        expected[path] = f"---\nid: {tid}\nstatus: open\n---\n# {folder}\n"
        path.write_text(expected[path])
    (root / ".gitignore").write_text("logs/\n")
    assert "branches/old" in kd("tk", "find", "a3f9")
    assert kd("tk", "find", "a3f92").endswith("a3f92bc.md")
    for prefix in ("a3f", "0de8"):
        result = CliRunner().invoke(app, ["tk", "start", prefix])
        assert result.exit_code == 1
        assert all(str(p) in result.output for p in expected if p.stem.startswith(prefix))
    assert "a3f92bc" not in kd("tk", "ls")
    items = json.loads(kd("tk", "ls", "--all", "--json"))
    assert {i["location"] for i in items if i["id"] == "0de8"} == {
        "branch:long-running-work",
        "backlog",
        "archive:backlog",
    }
    assert {p: p.read_text() for p in expected} == expected
    with monkeypatch.context() as m:
        m.setattr("kingdom.ticket.secrets.token_hex", lambda n: "00000012")
        parent = create("Parent", "--type", "epic")
    assert parent == "0000001"
    child = create("Child", "--parent", "00000", "--dep", "00000")
    details = json.loads(kd("tk", "show", child, "--json"))
    assert details["parent"] == parent and details["deps"] == [{"id": parent, "status": "open"}]
    assert (root / ".gitignore").read_text() == "logs/\n"
    kd("tk", "pull", "a3f92")
    assert "a3f92bc" in kd("tk", "ls")
    assert (root / "backlog/tickets/a3f92bc.md").exists()


def test_review_selects_only_requested_or_current_ticket(fresh: Path) -> None:
    git(fresh, "commit", "--allow-empty", "-m", "initial")
    git(fresh, "checkout", "--detach")
    (fresh / "src").mkdir()
    (fresh / "src/file").write_text("new")
    git(fresh, "add", "src/file")
    first = create("Alpha")
    second = create("Beta")
    kd("tk", "start", first, hand="a")
    kd("tk", "start", second, hand="b")
    for hand, flags, expected in (
        ("a", [], "Alpha"),
        ("b", [], "Beta"),
        ("a", ["--ticket", second], "Beta"),
        ("c", [], None),
    ):
        with patch("kingdom.cli.council.council_ask") as ask:
            output = kd("council", "review", "--base", "main", *flags, hand=hand)
            prompt = ask.call_args.kwargs["prompt"]
            assert "src/file" in prompt
            assert ("Alpha" in prompt) == (expected == "Alpha")
            assert ("Beta" in prompt) == (expected == "Beta")
            assert (expected or "without a ticket") in output
    assert CliRunner().invoke(app, ["council", "review", "--ticket", "missing"]).exit_code == 1


def test_concurrent_first_create(fresh: Path) -> None:
    root = fresh / ".kd"
    root.mkdir()
    config = root / "config.json"
    config.write_text('{"council": {"timeout": 400}}')
    workers = [
        subprocess.Popen(
            [sys.executable, "-m", "kingdom", "tk", "create", title],
            cwd=fresh,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for title in ("First", "Second")
    ]
    for worker in workers:
        out, err = worker.communicate(timeout=20)
        assert not worker.returncode, (out, err)
    files = list((root / "tickets").glob("*.md"))
    assert len(files) == 2
    assert all(len(f.stem) == 7 and "status: open" in f.read_text() for f in files)
    assert not (root / "current").exists()
    assert config.read_text() == '{"council": {"timeout": 400}}'


def test_exact_focus_never_falls_back_to_a_prefix(fresh: Path) -> None:
    from kingdom.overview import project_overview
    from kingdom.state import record_execution_ticket_context, resolve_execution_context
    from kingdom.ticket import Ticket, write_ticket

    root = fresh / ".kd"
    for name, tid in (("one", "1234"), ("two", "1234"), ("three", "1234aaa")):
        write_ticket(Ticket(id=tid, title=name, status="in_progress"), root / f"branches/{name}/tickets/{tid}.md")
    context = resolve_execution_context(host="kingdom", session_id="jim", prefer_session_id=True)
    assert context
    record_execution_ticket_context(fresh, context, "1234", location="branch:one")
    assert "# one" in kd("tk", "show")
    assert project_overview(fresh)["contexts"][0]["ticket_title"] == "one"
    (root / "branches/one/tickets/1234.md").unlink()
    assert CliRunner().invoke(app, ["tk", "current"], env={"KD_CONTEXT": "jim"}).exit_code == 1
    assert not project_overview(fresh)["contexts"]


def test_independent_council_threads_and_sessions(fresh: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kingdom.session import get_agent_state, get_current_thread, set_current_thread, update_agent_state

    create("Initialize")
    for hand in ["first", "second"]:
        monkeypatch.setenv("KD_CONTEXT", hand)
        assert get_current_thread(fresh) is None
        set_current_thread(fresh, hand)
        update_agent_state(fresh, "claude", resume_id=hand)
    monkeypatch.setenv("KD_CONTEXT", "first")
    assert get_current_thread(fresh) == "first"
    assert get_agent_state(fresh, "claude").resume_id == "first"


def test_legacy_council_chat_uses_original_thread(fresh: Path) -> None:
    from kingdom.thread import create_thread

    create("Initialize")
    create_thread(fresh, "council-1234", ["king", "claude"], "council")
    original = fresh / ".kd/branches/previous/threads/council-1234"
    original.parent.mkdir(parents=True)
    (fresh / ".kd/threads/council-1234").rename(original)
    with patch("kingdom.tui.app.ChatApp") as chat:
        kd("council", "chat", "council-1234")
        assert chat.call_args.kwargs["directory"] == original
        assert chat.call_args.kwargs["thread_id"] == "council-1234"
        chat.return_value.run.assert_called_once()
    assert "council-1234" in kd("council", "list", "--all")


def test_status_groups_nested_work_and_survives_cycles(fresh: Path) -> None:
    epic = create("Search", "--type", "epic")
    task = create("Index", "--parent", epic)
    leaf = create("Tokenize", "--parent", task)
    kd("tk", "start", leaf)
    data = json.loads(kd("status", "--json"))
    assert [p["id"] for p in data["projects"]] == [epic]
    assert data["contexts"][0]["epic"] == epic
    assert "Tokenize" in kd("status") and "Search" in kd("status")
    duplicate = fresh / f".kd/branches/legacy/tickets/{epic}.md"
    duplicate.parent.mkdir(parents=True)
    shutil.copyfile(fresh / f".kd/tickets/{epic}.md", duplicate)
    data = json.loads(kd("status", "--json"))
    assert data["contexts"][0]["epic"] is None
    assert [p["id"] for p in data["projects"]] == [task]
    assert data["projects"][0]["ambiguous_parent"]
    kd("tk", "parent", task, leaf)
    data = json.loads(kd("status", "--json"))
    assert data["contexts"][0]["epic"] is None
    assert [p["id"] for p in data["projects"]] == [leaf]


@pytest.mark.parametrize("role", ["council", "council-writable"])
def test_council_scratch_create_does_not_install_skills(
    fresh: Path, monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    monkeypatch.setenv("KD_ROLE", role)
    create("Scratch")
    assert not (fresh / "home").exists()


def test_create_preserves_existing_managed_skill(fresh: Path) -> None:
    from kingdom.cli.helpers import install_skill_target

    target = fresh / "home/.claude/skills/kingdom"
    install_skill_target(target, {"SKILL.md": b"previous version"})
    create("Example")
    assert (target / "SKILL.md").read_bytes() == b"previous version"


def test_assignment_commands_are_retired(fresh: Path) -> None:
    tid = create("Example")
    for cmd in ("assign", "unassign"):
        assert "No such command" in CliRunner().invoke(app, ["tk", cmd, tid]).output
