from __future__ import annotations

from dataclasses import replace
import os
import re
import subprocess
import tempfile

from ci_common import (CUT_PREFIX, READY_STATUS, agent_context, change_env, check_context, checks_state, failing,
                       forge, git, git_run, head_checks, moment, msg, opened_into, place_trusted, protected_status, release_branches,
                       runs_finished)
import ci_common
from executables import executable
from facts_change import awaited, current_change, labelled, mark_ready
from manifest import workflow
from facts_review import observe_merged, observe_ready, task_default
from pipeline_facts import Action, Fact, act, end, wait
from pipeline_state import Blocked
from process_config import fallback
import text_templates

RELEASE_START_MINUTES = 180


def cut_of(head: str, source: str) -> bool:
    if not re.fullmatch(r"[0-9a-f]{40}", head or ""):
        return False
    git_run("fetch", "--quiet", "origin", source, check=False, auth=True, timeout=60)
    return git_run("merge-base", "--is-ancestor", head, f"origin/{source}", check=False, timeout=30).returncode == 0


def branches(context) -> tuple[str, str]:
    return context.memo("branches", release_branches)


def target(context, into: str) -> str:
    production, base = branches(context)
    return production if into == "production" else base


def detour(context) -> dict:
    return context.remembered("detour") or {}


def fix(context):
    return context.memo("fix", lambda: forge.change(detour(context)["change"]) if detour(context) else None)


def skipped(name: str) -> bool:
    return name == agent_context() or protected_status(name)


def green(found: dict) -> bool:
    return getattr(found.get(check_context()), "kind", "") == "job"


def checks_of(context, sha: str, merged: bool) -> dict:
    return context.memo(("checks", sha), lambda: {check.name: check for check in forge.checks(sha)} if merged
                        else head_checks(sha))


def failed(found: dict) -> str:
    return ", ".join(f"{check.name} ({check.url})" if check.url else check.name for check in failing(found, skipped))


def waiting(sha: str, state: str):
    return wait("release-wait", {"ReleaseState": state}, head=sha)


def release_change(context):
    number = context.remembered("release", 0)
    if number:
        return forge.change(number)
    found = opened_into(branches(context)[0], CUT_PREFIX)
    if found:
        context.keep(release=found[0].number)
    return found[0] if found else None


def cut_unreviewed(readiness, change) -> bool:
    found = readiness.base_entry(change, "release-pr")
    if not found:
        return False
    git_config = found[0].get("git", {})
    release, source = git_config.get("releaseBranch"), git_config.get("baseBranch")
    return (bool(release and source) and change.base == release and ci_common.release_change(change.head, change.base)
            and cut_of(change.head_sha, source))


RELEASE_VALUES = ("ProductionBranch", "BaseBranch", "ChangeNumber", "ChangeLink", "FixRef", "PollMinutes")


def release_values(context) -> dict:
    pull, found = context.pull, fix(context)
    production, base = branches(context)
    return {"ProductionBranch": production, "BaseBranch": base, "ChangeNumber": pull.number if pull else "",
            "ChangeLink": forge.change_link(pull.number) if pull else "",
            "FixRef": forge.change_ref(found.number) if found else "", "PollMinutes": fallback("pollMinutes")}


def cut(context, stage: dict, step: dict):
    if context.pull is not None:
        return None
    if context.ack(stage, step):
        if cuttable(context):
            return end("blocked", msg("gate_release_cut_missing", branches(context)[1]))
        return end("done", msg("gate_release_empty"))
    return act("cut")


def cuttable(context) -> bool:
    from release import plan
    base = branches(context)[1]
    git("fetch", "--quiet", "--tags", "origin", base, cwd=context.root, check=False, auth=True)
    return plan(git("rev-parse", f"origin/{base}^{{commit}}", cwd=context.root), major=False)["mode"] == "release"


def observe_release(pipeline) -> dict:
    return current_change(pipeline)


def release_ready(context, stage: dict, step: dict):
    pull = context.pull
    if pull.state == "closed":
        return end("done", msg("gate_outcome_closed"))
    if pull.state != "open":
        return None
    sha = pull.head_sha
    base = branches(context)[1]
    local = task_default("origin/" + base, "checks") != "ci"
    checks_found = checks_of(context, sha, False)
    check = checks_found.get(check_context())
    if getattr(check, "state", "") == "failure":
        return act("fix", {"FailedChecks": failed(checks_found)}, head=sha)
    state = checks_state(checks_found, skipped)
    if state == "failure":
        return waiting(sha, msg("gate_release_red", failed(checks_found)))
    checked = not state and (local or getattr(check, "state", "") == "success" and green(checks_found))
    if checked and pull.draft:
        if not cut_of(sha, base):
            return end("blocked", msg("gate_release_not_cut", forge.change_ref(pull.number), base))
        return act("ready", {"ReadyBasis": msg("gate_release_local") if local else msg("gate_release_checked")}, head=sha)
    return None if checked else waiting(sha, msg("gate_release_checks"))


def mark_release_ready(context, step, args, head: str = "") -> None:
    mark_ready(context.pull.number, step.head)


def back_merge(step: dict) -> bool:
    return "back" in step.get("merges", {}).get("from", [])


def merge_variants(step: dict, steps: list[dict]) -> dict[str, tuple[str, ...]]:
    from facts_change import handed

    if labelled(steps):
        return handed(step, steps)
    waiting = {"release-wait": ("ReleaseState",)}
    return waiting if back_merge(step) else {"merge": (), **waiting}


def merged(context, stage: dict, step: dict):
    if context.subject.state == "merged":
        return None
    if labelled([item for _, item in context.steps]):
        return awaited(context, step)
    pull = context.subject
    local = task_default("origin/" + branches(context)[1], "checks") != "ci"
    found = checks_of(context, pull.head_sha, False)
    if not pull.draft and not checks_state(found, skipped) and (local or green(found)) \
            and context.state.get("entry", {}).get("merge") == "agent" and not back_merge(step):
        return act("merge", head=pull.head_sha)
    waited = msg("gate_release_fix", forge.change_ref(pull.number)) if context.focus else msg("gate_release_merge")
    return waiting(pull.head_sha, waited)


def released(context, step: dict, sha: str) -> dict:
    path = workflow(step["workflow"]) if step.get("workflow") else ""
    paths: dict[str, str] = {}

    def own(check) -> bool:
        run = forge.run_of(check.url)
        if run and run not in paths:
            paths[run] = forge.run_path(run)
        return not run or paths[run] == path

    return {name: check for name, check in checks_of(context, sha, True).items() if own(check)}


def delivered(context, stage: dict, step: dict):
    found_fix = fix(context)
    sha = found_fix.merge_sha if found_fix is not None and found_fix.state == "merged" \
        and found_fix.base == branches(context)[0] else context.pull.merge_sha
    found = released(context, step, sha)
    if not found:
        started = context.remembered("started", {}).get(sha) or context.now()
        if context.clock() - moment(started) > RELEASE_START_MINUTES * 60:
            return end("done", msg("gate_release_missing", sha[:9], RELEASE_START_MINUTES))
        context.keep(started={sha: started})
    state = checks_state(found, skipped)
    if not found or state == "pending" or not runs_finished(found):
        return waiting(sha, msg("gate_release_running"))
    if context.ack(stage, step).get("head") == sha:
        return end("done", msg("gate_release_done"))
    if state == "failure":
        return act("hotfix", {"FailedChecks": failed(found), "SHA": sha}, head=sha)
    return act("accept", {"SHA": sha, "ReleaseJobs": ", ".join(sorted(found))}, head=sha)


def observe_delivery(pipeline) -> dict:
    raise Blocked(msg('runtime_release_completion_requires_observed_release_workflow_and_back_me'))


def fix_green(context, stage: dict, step: dict):
    found_fix = fix(context)
    if found_fix.state == "closed":
        return end("done", msg("gate_release_fix_closed", forge.change_ref(found_fix.number)))
    if found_fix.state == "open":
        found = checks_of(context, found_fix.head_sha, False)
        if checks_state(found, skipped) == "failure":
            return act("fix", {"FailedChecks": failed(found)}, head=found_fix.head_sha)
    return None


def fix_ready(context, stage: dict, step: dict):
    found_fix = fix(context)
    found = checks_of(context, found_fix.head_sha, False) if found_fix.state == "open" else {}
    if found_fix.state != "open" or found_fix.base != branches(context)[1] \
            or getattr(found.get(READY_STATUS), "state", "") == "success":
        return None
    mark = context.remembered("fix_round") or {}
    if mark.get("head") != found_fix.head_sha:
        mark = {"head": found_fix.head_sha, "tries": 0}
    pending = any(protected_status(name) and check.state == "pending" for name, check in found.items()) \
        and not mark.get("retry")
    if pending and not mark.get("started"):
        mark = {**mark, "started": True, "since": mark.get("since") or context.now()}
        context.keep(fix_round=mark)
    if pending or mark.get("since") and not mark.get("started"):
        if context.clock() - moment(mark["since"]) <= fallback("waitMinutes") * 60:
            return waiting(found_fix.head_sha, msg("gate_release_fix_round", forge.change_ref(found_fix.number)))
        if mark["tries"] >= fallback("retries"):
            return end("blocked", msg("gate_release_fix_stalled", forge.change_ref(found_fix.number)))
        context.keep(fix_round={"head": found_fix.head_sha, "tries": mark["tries"] + 1, "retry": True})
    return act("review", head=found_fix.head_sha)


def request_fix_review(context, step, args, head: str = "") -> None:
    found_fix = fix(context)
    forge.request_review(found_fix.number)
    mark = context.remembered("fix_round") or {}
    context.keep(fix_round={"head": found_fix.head_sha,
                            "tries": mark.get("tries", 0) if mark.get("head") == found_fix.head_sha else 0,
                            "since": context.now()})


def release_closed(context, stage: dict, step: dict):
    if context.pull.state == "open" or git("ls-remote", "--heads", "origin", "refs/heads/" + context.pull.head, cwd=context.root, auth=True):
        return act("close", head=fix(context).merge_sha)
    return None


def close_release(context, step, args, head: str = "") -> None:
    pull = context.pull
    if pull.state == "open":
        reason = failed(checks_of(context, pull.head_sha, False))
        ref = forge.change_ref(fix(context).number)
        forge.close_noted(pull.number, text_templates.published(forge.CLOSE_NOTE, text_templates.render("comment/close-note", {
            "CloseReason": msg("gate_release_close_reason", reason), "CloseSuccessor": msg("gate_release_close_next", ref),
            "CloseKept": msg("gate_release_close_kept", ref), "CloseRemaining": msg("gate_release_close_left")})))
    try:
        forge.delete_branch(pull.head)
    except forge.ForgeError as error:
        if error.status != 404:
            raise


def start_detour(context, step, args, head: str = "") -> None:
    spec = (step.spec or {}).get("detour")
    if not spec:
        raise RuntimeError(msg("gate_release_early", " / ".join(context.offer.detours)) + "\n" + step.text)
    found = forge.change(args.fix)
    into = target(context, spec["into"])
    if found is None or found.state != "open" or found.base != into:
        raise RuntimeError(msg("gate_release_fix_target", args.fix, into))
    env = {**os.environ, **change_env(found)}
    command = [executable(part) if part == "python3" else part for part in spec["command"]]
    git("fetch", "--quiet", "origin", found.head, cwd=context.root, auth=True)
    with tempfile.TemporaryDirectory(prefix="release-fix-") as folder:
        tree = os.path.join(folder, "head")
        git("worktree", "add", "--quiet", "--detach", tree, found.head_sha, cwd=context.root)
        try:
            place_trusted(tree)
            failed = subprocess.run([*command, "--base", "origin/" + into], cwd=tree, env=env, check=False).returncode
        finally:
            git("worktree", "remove", "--force", tree, cwd=context.root)
    if failed:
        raise RuntimeError(msg("gate_release_fix_gates", args.fix))
    context.keep(detour={**spec, "change": args.fix, "from": step.key})


def follow_detour(context):
    found = detour(context)
    if not found or found.get("abandon") and context.pull is not None and context.pull.state == "merged":
        return None
    context.origin = found["from"]
    context.focus = fix(context)
    step = context.walk_pipeline(found["pipeline"])
    context.focus = None
    if step:
        return step
    if found["resume"] == "restart":
        head = fix(context).merge_sha
        context.restart()
        step = context.renewed().next()
        return step if step.head else replace(step, head=head)
    return None


FACTS = {
    "release-pr": Fact(cut, {"cut": ()}, observe=observe_release),
    "release-ready": Fact(release_ready, {"fix": ("FailedChecks",), "release-wait": ("ReleaseState",), "ready": ("ReadyBasis",)},
                          observe=observe_ready, then="mark-ready"),
    "merged": Fact(merged, merge_variants, observe=observe_merged, history=True),
    "release-delivered": Fact(delivered, {"release-wait": ("ReleaseState",), "accept": ("SHA", "ReleaseJobs"),
                                          "hotfix": ("FailedChecks", "SHA")}, observe=observe_delivery),
    "fix-green": Fact(fix_green, {"fix": ("FailedChecks",)}),
    "fix-ready-status": Fact(fix_ready, {"review": (), "release-wait": ("ReleaseState",)}),
    "release-closed": Fact(release_closed, {"close": ()}),
}
ACTIONS = {
    "release-ready": Action(mark_release_ready),
    "fix-review": Action(request_fix_review),
    "release-close": Action(close_release),
    "detour": Action(start_detour, flags=(("fix", {"type": int, "default": 0, "metavar": "PR"}),)),
}
