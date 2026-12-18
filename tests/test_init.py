from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from kingdom.cli.helpers import (
    SKILL_MANIFEST,
    content_hash,
    install_skill,
    install_skill_target,
    read_skill_manifest,
    write_skill_bundle,
)
from kingdom.state import (
    ensure_base_layout,
    write_json,
)

SKILL_REFERENCE_FILES = {"council.md", "tickets.md"}


def assert_skill_files_copied(skill_dir: Path) -> None:
    assert (skill_dir / "SKILL.md").exists()
    reference_files = {path.name for path in (skill_dir / "references").iterdir()}
    assert reference_files >= SKILL_REFERENCE_FILES


def test_ensure_base_layout_idempotent(tmp_path: Path) -> None:
    """ensure_base_layout can be called multiple times safely."""
    paths1 = ensure_base_layout(tmp_path)
    paths2 = ensure_base_layout(tmp_path)

    assert paths1 == paths2
    assert (tmp_path / ".kd").is_dir()


def test_ensure_base_layout_skips_gitignore_when_requested(tmp_path: Path) -> None:
    """ensure_base_layout respects create_gitignore=False."""
    paths = ensure_base_layout(tmp_path, create_gitignore=False)

    assert (tmp_path / ".kd").is_dir()
    assert not (tmp_path / ".kd" / ".gitignore").exists()
    assert paths["tickets_root"].is_dir()


def test_install_skill_copies_files(tmp_path: Path) -> None:
    """install_skill copies SKILL.md and references to Claude's skill dir."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()

    with patch("kingdom.cli.helpers.Path.home", return_value=fake_home):
        result = install_skill()

    skill_dir = fake_home / ".claude" / "skills" / "kingdom"
    assert result == "refreshed"
    assert_skill_files_copied(skill_dir)

    # Verify content is non-empty
    assert len((skill_dir / "SKILL.md").read_text()) > 100


def test_install_skill_uses_explicit_target_home(monkeypatch, tmp_path: Path) -> None:
    skill_home = tmp_path / "isolated-agent-home"
    skill_home.mkdir()
    monkeypatch.setenv("KD_SKILL_HOME", str(skill_home))

    with patch("kingdom.cli.helpers.Path.home", side_effect=AssertionError("host home was read")):
        result = install_skill()

    assert result == "refreshed"
    assert_skill_files_copied(skill_home / ".claude" / "skills" / "kingdom")


def test_install_skill_copies_files_to_cursor_when_root_exists(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    (fake_home / ".cursor").mkdir()

    with patch("kingdom.cli.helpers.Path.home", return_value=fake_home):
        result = install_skill()

    skill_dir = fake_home / ".cursor" / "skills" / "kingdom"
    assert result == "refreshed"
    assert_skill_files_copied(skill_dir)


def test_install_skill_copies_files_to_codex_when_root_exists(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    (fake_home / ".codex").mkdir()

    with patch("kingdom.cli.helpers.Path.home", return_value=fake_home):
        result = install_skill()

    skill_dir = fake_home / ".codex" / "skills" / "kingdom"
    assert result == "refreshed"
    assert_skill_files_copied(skill_dir)


def test_install_skill_skips_symlink(tmp_path: Path) -> None:
    """install_skill should not overwrite a dev symlink."""
    fake_home = tmp_path / "home"
    skill_dir = fake_home / ".claude" / "skills" / "kingdom"
    skill_dir.mkdir(parents=True)

    # Create a symlink to simulate dev setup
    real_target = tmp_path / "real_skill"
    real_target.mkdir()
    skill_dir.rmdir()
    skill_dir.symlink_to(real_target)

    with patch("kingdom.cli.helpers.Path.home", return_value=fake_home):
        result = install_skill()

    # Should still be a symlink, not overwritten
    assert result == "skipped"
    assert skill_dir.is_symlink()
    assert not (skill_dir / "SKILL.md").exists()


def test_install_skill_installs_cursor_when_claude_target_is_symlink(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    cursor_root = fake_home / ".cursor"
    claude_skill_dir = fake_home / ".claude" / "skills" / "kingdom"
    cursor_root.mkdir(parents=True)
    claude_skill_dir.mkdir(parents=True)

    real_target = tmp_path / "real_skill"
    real_target.mkdir()
    claude_skill_dir.rmdir()
    claude_skill_dir.symlink_to(real_target)

    with patch("kingdom.cli.helpers.Path.home", return_value=fake_home):
        result = install_skill()

    assert result == "refreshed"
    assert claude_skill_dir.is_symlink()
    assert not (claude_skill_dir / "SKILL.md").exists()
    assert_skill_files_copied(fake_home / ".cursor" / "skills" / "kingdom")


def test_install_skill_idempotent(tmp_path: Path) -> None:
    """install_skill can be called multiple times without error."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()

    with patch("kingdom.cli.helpers.Path.home", return_value=fake_home):
        assert install_skill() == "refreshed"
        assert install_skill() == "skipped"

    skill_dir = fake_home / ".claude" / "skills" / "kingdom"
    assert (skill_dir / "SKILL.md").exists()


def test_install_skill_target_removes_unmodified_retired_files(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    current_files = {
        "SKILL.md": b"current skill\n",
        "references/retired.md": b"retired reference\n",
    }
    next_files = {"SKILL.md": b"current skill\n"}
    write_skill_bundle(target, current_files)

    status, note = install_skill_target(target, next_files)

    assert (status, note) == ("updated", "removed references/retired.md")
    assert not (target / "references" / "retired.md").exists()
    assert read_skill_manifest(target / SKILL_MANIFEST) == {"SKILL.md": content_hash(next_files["SKILL.md"])}


def test_install_skill_target_preserves_modified_retired_files(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    current_files = {
        "SKILL.md": b"old skill\n",
        "references/retired.md": b"managed reference\n",
    }
    next_files = {"SKILL.md": b"new skill\n"}
    write_skill_bundle(target, current_files)
    retired = target / "references" / "retired.md"
    retired.write_bytes(b"user customization\n")

    status, note = install_skill_target(target, next_files)

    assert (status, note) == ("updated", "updated SKILL.md\nkept locally edited references/retired.md")
    assert (target / "SKILL.md").read_bytes() == next_files["SKILL.md"]
    assert retired.read_bytes() == b"user customization\n"
    assert read_skill_manifest(target / SKILL_MANIFEST) == {"SKILL.md": content_hash(next_files["SKILL.md"])}
    assert install_skill_target(target, next_files) == ("skipped", "already current")
    assert retired.read_bytes() == b"user customization\n"


def test_install_skill_target_rejects_manifest_paths_outside_target(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    target.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"previously managed\n")
    write_json(
        target / SKILL_MANIFEST,
        {
            "schema_version": 1,
            "files": {"../outside.md": content_hash(outside.read_bytes())},
        },
    )

    result = install_skill_target(target, {"SKILL.md": b"current skill\n"})

    assert result == ("manual", "managed-file manifest is invalid")
    assert outside.read_bytes() == b"previously managed\n"
    assert not (target / "SKILL.md").exists()


def test_install_skill_target_rejects_retired_file_through_symlinked_parent(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    target.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    retired = outside / "retired.md"
    retired.write_bytes(b"previously managed\n")
    (target / "references").symlink_to(outside, target_is_directory=True)
    write_json(
        target / SKILL_MANIFEST,
        {
            "schema_version": 1,
            "files": {"references/retired.md": content_hash(retired.read_bytes())},
        },
    )

    result = install_skill_target(target, {"SKILL.md": b"current skill\n"})

    assert result == ("manual", "managed-file manifest is invalid")
    assert retired.read_bytes() == b"previously managed\n"
    assert not (target / "SKILL.md").exists()


def test_install_skill_target_rejects_retired_file_symlink(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    target.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"previously managed\n")
    retired = target / "retired.md"
    retired.symlink_to(outside)
    write_json(
        target / SKILL_MANIFEST,
        {
            "schema_version": 1,
            "files": {"retired.md": content_hash(outside.read_bytes())},
        },
    )

    result = install_skill_target(target, {"SKILL.md": b"current skill\n"})

    assert result == ("manual", "managed-file manifest is invalid")
    assert retired.is_symlink()
    assert outside.read_bytes() == b"previously managed\n"
    assert not (target / "SKILL.md").exists()


def test_install_skill_target_rejects_nul_manifest_path(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    target.mkdir()
    write_json(
        target / SKILL_MANIFEST,
        {
            "schema_version": 1,
            "files": {"references/retired\0.md": content_hash(b"managed\n")},
        },
    )

    result = install_skill_target(target, {"SKILL.md": b"current skill\n"})

    assert result == ("manual", "managed-file manifest is invalid")
    assert not (target / "SKILL.md").exists()


def test_install_skill_target_rejects_manifest_path_resolution_error(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    target.mkdir()
    loop = target / "loop"
    loop.symlink_to(loop)
    write_json(
        target / SKILL_MANIFEST,
        {
            "schema_version": 1,
            "files": {"loop/retired.md": content_hash(b"managed\n")},
        },
    )

    result = install_skill_target(target, {"SKILL.md": b"current skill\n"})

    assert result == ("manual", "managed-file manifest is invalid")
    assert not (target / "SKILL.md").exists()


def test_install_skill_target_rejects_new_file_through_symlinked_parent(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    target.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (target / "references").symlink_to(outside, target_is_directory=True)

    result = install_skill_target(target, {"references/new.md": b"new reference\n"})

    assert result == ("manual", "bundled skill paths are invalid")
    assert not (outside / "new.md").exists()
    assert not (target / SKILL_MANIFEST).exists()


def test_install_skill_target_rejects_live_manifest_symlink(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    target.mkdir()
    skill = target / "SKILL.md"
    skill.write_bytes(b"old skill\n")
    outside_manifest = tmp_path / "outside-manifest.json"
    write_json(
        outside_manifest,
        {
            "schema_version": 1,
            "files": {"SKILL.md": content_hash(skill.read_bytes())},
        },
    )
    original_manifest = outside_manifest.read_bytes()
    (target / SKILL_MANIFEST).symlink_to(outside_manifest)

    result = install_skill_target(target, {"SKILL.md": b"new skill\n"})

    assert result == ("manual", "managed-file manifest is invalid")
    assert skill.read_bytes() == b"old skill\n"
    assert outside_manifest.read_bytes() == original_manifest


def test_install_skill_target_rejects_dangling_manifest_symlink(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    target.mkdir()
    outside_manifest = tmp_path / "missing" / "outside-manifest.json"
    manifest = target / SKILL_MANIFEST
    manifest.symlink_to(outside_manifest)

    result = install_skill_target(target, {"SKILL.md": b"new skill\n"})

    assert result == ("manual", "managed-file manifest is invalid")
    assert manifest.is_symlink()
    assert not outside_manifest.exists()
    assert not (target / "SKILL.md").exists()


def test_install_skill_target_rejects_regular_file_as_incoming_parent(tmp_path: Path) -> None:
    target = tmp_path / "kingdom"
    current_files = {
        "SKILL.md": b"old skill\n",
        "retired.md": b"retired reference\n",
    }
    write_skill_bundle(target, current_files)
    manifest = target / SKILL_MANIFEST
    original_manifest = manifest.read_bytes()
    references = target / "references"
    references.write_bytes(b"user file\n")

    result = install_skill_target(
        target,
        {
            "SKILL.md": b"new skill\n",
            "references/new.md": b"new reference\n",
        },
    )

    assert result == ("manual", "bundled skill paths are invalid")
    assert (target / "SKILL.md").read_bytes() == current_files["SKILL.md"]
    assert (target / "retired.md").read_bytes() == current_files["retired.md"]
    assert references.read_bytes() == b"user file\n"
    assert manifest.read_bytes() == original_manifest


def test_install_skill_reports_each_supported_host(tmp_path: Path, capsys) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()

    with patch("kingdom.cli.helpers.Path.home", return_value=fake_home):
        result = install_skill()

    output = capsys.readouterr().out
    assert result == "refreshed"
    assert "claude: updated" in output
    assert "codex: skipped" in output
    assert "cursor: skipped" in output


def test_install_skill_preserves_unknown_existing_skill(tmp_path: Path, capsys) -> None:
    fake_home = tmp_path / "home"
    skill_dir = fake_home / ".claude" / "skills" / "kingdom"
    skill_dir.mkdir(parents=True)
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text("user customization\n", encoding="utf-8")

    with patch("kingdom.cli.helpers.Path.home", return_value=fake_home):
        result = install_skill()

    assert result == "failed"
    assert skill_file.read_text(encoding="utf-8") == "user customization\n"
    assert "claude: manual action needed" in capsys.readouterr().out


def test_install_skill_preserves_modified_managed_skill(tmp_path: Path, capsys) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()

    with patch("kingdom.cli.helpers.Path.home", return_value=fake_home):
        assert install_skill() == "refreshed"
        skill_file = fake_home / ".claude" / "skills" / "kingdom" / "SKILL.md"
        skill_file.write_text("managed, then customized\n", encoding="utf-8")
        result = install_skill()

    assert result == "failed"
    assert skill_file.read_text(encoding="utf-8") == "managed, then customized\n"
    assert "claude: manual action needed" in capsys.readouterr().out


def test_install_skill_permission_error_warns(tmp_path: Path, capsys) -> None:
    """An unwritable target reports the failure and identifies the affected host."""
    with (
        patch("kingdom.cli.helpers.Path.home", return_value=tmp_path),
        patch("kingdom.cli.helpers.Path.mkdir", side_effect=PermissionError("permission denied")),
    ):
        result = install_skill()

    assert result == "failed"
    output = capsys.readouterr().out
    assert "claude: manual action needed" in output
    assert "permission denied" in output


def test_install_skill_runtime_error_warns(capsys) -> None:
    """A missing home directory reports the installation failure."""
    with patch("kingdom.cli.helpers.Path.home", side_effect=RuntimeError("no home")):
        result = install_skill()

    assert result == "failed"
    assert "Warning: could not install skill (no home)" in capsys.readouterr().out
