from __future__ import annotations

import process_validation
import review_round
from contextlib import nullcontext
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import shutil

from ci_common import BASE_BRANCH, ROOT, UNCHECKED, forge, tracker, msg, required_checks, workflow
from pipeline_execution import Pipeline
import pipeline_engine as engine
from pipeline_state import Blocked, Pending, locked
from task_workspace import Workspace


def planned(pipeline: str) -> list[dict]:
    stages = engine.stages(pipeline)
    for stage in stages:
        stage["definition"] = {**stage["definition"], "steps": [
            {**step, "workflowPath": workflow(step["workflow"])} if step.get("workflow") else step
            for step in stage["definition"]["steps"]]}
    return stages


def main() -> int:
    if sys.argv[1:2] == ["next"]:
        import pipeline_next
        return pipeline_next.cli(sys.argv[2:])
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("next", "plan", "run", "verify", "audit", "check-ready", "ready"))
    parser.add_argument("pipeline")
    parser.add_argument("--task", default="")
    parser.add_argument("--workdir", default="")
    parser.add_argument("--report", default="")
    parser.add_argument("--wait-minutes", type=float, default=0)
    parser.add_argument("--publish-context", default="")
    parser.add_argument("--issue", default="")
    parser.add_argument("--task-key", default="")
    parser.add_argument("--task-type", default="")
    parser.add_argument("--change", type=int, default=0)
    parser.add_argument("--base", default="")
    parser.add_argument("--until", default="")
    parser.add_argument("--ignore-check", action="append", default=[])
    parser.add_argument("--reviewer", default="")
    parser.add_argument("--required-check", action="append", default=[])
    parser.add_argument("--timeout-minutes", type=float, default=25)
    args = parser.parse_args()
    if args.command == "next":
        parser.error(msg("pipeline_next_first"))
    from facts_review import task_default

    args.gated = task_default(args.base or "origin/" + BASE_BRANCH, "checks") == "ci"
    args.required_check = required_checks(args.required_check, args.gated)
    worktree = ROOT
    temporary = ""
    try:
        if args.command == "plan":
            problems = []
            process_validation.check_contract(problems)
            if problems:
                raise Blocked("\n".join(problems))
            print(json.dumps({"pipeline": args.pipeline, "steps": planned(args.pipeline)}, ensure_ascii=False,
                             indent=2))
            return 0
        if args.workdir:
            worktree = str(Path(args.workdir).resolve())
        elif args.command == "audit":
            change = forge.change(args.change)
            if not change:
                raise Blocked(msg('runtime_current_pr_is_unavailable'))
            temporary = tempfile.mkdtemp(prefix="pipeline-audit-")
            worktree = os.path.join(temporary, "head")
            review_round.checkout(worktree, {"change": change.number, "head": change.head_sha,
                "base": change.base, "base_sha": change.base_sha, "fetch": change.fetch_ref})
        data = None
        if args.command == "run" and engine.entry_of(args.pipeline).get("workspace") == "task":
            workspace = Workspace(worktree)
            data = workspace.prepare(issue=args.issue, key=args.task_key, kind=args.task_type, base=args.base, change=args.change,
                                     resume_merged=True)
            if data is None:
                raise Blocked(msg("gate_session_unknown", worktree))
            worktree = data["path"]
            args.base = data["base"]
        elif args.command in ("run", "verify") and engine.entry_of(args.pipeline).get("workspace") == "main":
            worktree = Workspace(worktree).release({})["path"]
        if not args.base:
            current = forge.change(args.change) if args.change else None
            if args.change and current is None:
                raise Blocked(msg("runtime_current_pr_is_unavailable"))
            args.base = "origin/" + current.base if current else BASE_BRANCH
        pipeline = Pipeline(args, worktree)
        if args.command == "audit":
            return pipeline.readiness.audit()
        if args.command == "check-ready":
            return pipeline.readiness.check_ready()
        if args.command == "ready":
            return pipeline.readiness.ready()
        guard = Workspace(worktree).pipeline_session() if data else nullcontext()
        with guard, locked(pipeline.journal.folder / "runner.lock"):
            pipeline.state = pipeline.journal.load()
            pipeline.records = pipeline.state["records"]
            result = pipeline.run()
        if args.command == "run" and args.change and forge.change(args.change).state == "merged":
            for outcome in Workspace(ROOT).reap():
                print(outcome, file=sys.stderr)
        return result
    except Pending as error:
        print(msg("pipeline_run_pending", error), file=sys.stderr)
        return UNCHECKED
    except (RuntimeError, OSError, ValueError, KeyError, forge.ForgeError, tracker.TrackerError) as error:
        print(msg("pipeline_run_blocked", error), file=sys.stderr)
        return 1
    finally:
        if temporary:
            shutil.rmtree(temporary, ignore_errors=True)
