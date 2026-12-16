"""Background worker for async council queries.

Invoked as a subprocess by ``kd council ask`` (default async dispatch)::

    python -m kingdom.council.worker \\
        --base /path/to/project \\
        --thread-id council-abcd \\
        --prompt "the question" \\
        --timeout 120 \\
        [--phase council|review] [--to member-name]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console

from kingdom.council import create_council


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Council async worker")
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--thread-id", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--phase", choices=("council", "review"), default="council")
    parser.add_argument("--to", default=None, dest="to_member")
    parser.add_argument("--writable", action="store_true", default=False)
    args = parser.parse_args(argv)

    c = create_council(
        args.base,
        writable=args.writable,
        timeout=args.timeout,
        phase=args.phase,
    )

    if args.to_member:
        targets = set(args.to_member.split(","))
        missing = targets - {m.name for m in c.members}
        if missing:
            Console(stderr=True).print(f"[red]Unknown member: {', '.join(sorted(missing))}[/red]")
            sys.exit(1)
        c.members = [m for m in c.members if m.name in targets]

    c.query_to_thread(args.prompt, args.base, args.thread_id)
    c.save_sessions(args.base)


if __name__ == "__main__":
    main()
