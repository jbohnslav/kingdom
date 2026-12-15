"""Council review prompts."""


def build_review_prompt(
    *,
    changed_files: str,
    base_branch: str = "",
    branch: str = "",
    commits: str = "",
    ticket_title: str = "",
    ticket_body: str = "",
    ticket_path: str = "",
    include_worktree: bool = False,
) -> str:
    """Point reviewers at the diff and optional ticket."""
    parts = ["## Code Review Request", ""]

    if ticket_title:
        parts.append(f"**Ticket:** {ticket_title}")
        if ticket_path:
            parts.append(f"**Ticket path:** {ticket_path}")
        parts.append("")
        if ticket_body:
            parts.extend(["### Ticket Description", ticket_body.strip(), ""])

    if branch:
        parts.append(f"**Branch:** {branch}")
    if base_branch:
        parts.append(f"**Base:** {base_branch}")
    if branch or base_branch:
        parts.append("")

    if commits:
        parts.extend(["### Commits", f"```\n{commits}\n```", ""])

    parts.extend(["### Changed Files", f"```\n{changed_files}\n```", ""])

    parts.extend(
        [
            "### How to Review",
            "You are a coding agent — inspect the code yourself. Suggested commands:",
        ]
    )
    if base_branch:
        parts.append(f"- `git diff {base_branch}...HEAD` — full diff")
        parts.append(f"- `git log --oneline {base_branch}..HEAD` — commit history")
        if include_worktree:
            parts.append("- `git diff HEAD` — staged and unstaged changes")
    else:
        parts.append("- `git diff HEAD~N` or `git log --oneline` — inspect recent changes")
    if ticket_path:
        parts.append(f"- `cat {ticket_path}` — read the full ticket")
    parts.append("- Read individual changed files to understand context")
    parts.append("")

    parts.extend(
        [
            "### Review Standard",
            "- Correctness: does it do what the ticket asks?",
            "- Edge cases: are there unhandled scenarios?",
            "- Code quality: is it readable, maintainable, and well-structured?",
            "- Tests: are changes adequately tested? Start from the author's reported test/lint results and the worklog.",
            "- Verification: inspect the changed code and tests yourself. Re-run targeted commands when something looks suspicious or the author's verification seems incomplete.",
            "- Cost: you do not need to rerun the full test suite or linter by default during review.",
            "- Regressions: could this break existing behavior?",
            "",
            "End your review with exactly one of these verdict lines:",
            "VERDICT: APPROVED",
            "VERDICT: BLOCKING",
            "",
            "Use BLOCKING only for issues that must be fixed before merge.",
            "Use APPROVED if the changes are acceptable (minor suggestions are fine with APPROVED).",
        ]
    )

    return "\n".join(parts)
