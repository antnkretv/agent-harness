#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401


def main() -> int:
    import manifest

    rooted = argparse.ArgumentParser(add_help=False)
    rooted.add_argument("--root", default=manifest.root())
    root = Path(rooted.parse_known_args()[0].root).resolve()
    manifest.set_root(str(root))
    from ci_common import TASK_BASE, git, msg

    parser = argparse.ArgumentParser(parents=[rooted])
    parser.add_argument("command", choices=("start", "take", "check", "ci", "cleanup", "await-merge", "refs", "handoff"))
    parser.add_argument("branch", nargs="?", default="")
    parser.add_argument("--issue", default="")
    parser.add_argument("--key", default="")
    parser.add_argument("--type", default="")
    parser.add_argument("--base", default="")
    parser.add_argument("--change", type=int, default=0)
    parser.add_argument("--message", default="")
    parser.add_argument("--push", action="store_true")
    parser.add_argument("--print-base", action="store_true")
    parser.add_argument("--phase", default="")
    parser.add_argument("--detach", action="store_true")
    parser.add_argument("--worktree", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    def emit(data: dict) -> None:
        print(json.dumps(data, ensure_ascii=False) if args.json else "\n".join(f"{key}={value}" for key, value in data.items()))

    from pipeline_state import Blocked
    from task_workspace import Workspace, check_ci, check_local, zero

    try:
        if args.command == "start":
            from pipeline_next import attach, entry

            workspace = Workspace(root)
            given = entry(root, args.base)
            given.update({"worktree": "true"} if args.worktree else {})
            data = workspace.start(issue=args.issue, key=args.key, kind=args.type, base=given.get("base", ""),
                                   change=args.change, terms=given)
            attach(root, data)
            emit(data)
        elif args.command == "take":
            emit(Workspace(root).take(args.branch))
        elif args.command == "handoff":
            emit(Workspace(root).handoff())
        elif args.command == "check":
            lines = sys.stdin.read().split("\n") if args.push else []
            lines = [line.split() for line in lines if line.strip()]
            data = check_local(root, args.message)
            if args.print_base and data:
                print(data["base"])
            current = git("branch", "--show-current", cwd=root) if lines else ""
            if lines and (data or os.environ.get("HARNESS_TASK_DETACHED")):
                target, sha = current, git("rev-parse", "HEAD", cwd=root)
                for local, local_sha, remote, remote_sha in lines:
                    if remote != "refs/heads/" + target or local_sha != sha:
                        raise Blocked(msg("workspace_branch_invalid", remote))
        elif args.command == "ci":
            check_ci(root, args.base or TASK_BASE, os.environ.get("PR_BRANCH") or git("branch", "--show-current", cwd=root))
        elif args.command == "await-merge":
            from pipeline_next import await_merge
            return await_merge(root, args.branch or git("branch", "--show-current", cwd=root), args.detach)
        elif args.command == "cleanup":
            workspace = Workspace(root)
            if args.branch:
                emit(workspace.cleanup(args.branch))
            else:
                print("\n".join(workspace.reap()))
        elif args.command == "refs" and args.phase == "prepared" and os.environ.get("HARNESS_TASK_BRANCH"):
            allowed = "refs/heads/" + os.environ["HARNESS_TASK_BRANCH"]
            for line in sys.stdin:
                old, new, ref = line.split()
                if (ref == allowed and zero(new) or ref.startswith("refs/")
                        and not ref.startswith(("refs/remotes/", "refs/tags/")) and ref != allowed):
                    raise Blocked(msg("workspace_branch_invalid", ref))
        return 0
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
