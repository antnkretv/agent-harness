from __future__ import annotations

from ci_common import READY_STATUS, check_context, checks_state, ci_checked, forge, moment, msg, protected_status, runs_finished
from facts_change import current_draft
from manifest import workflow
from pipeline_facts import act, action, checks, end, observes, wait
from pipeline_state import Blocked
from process_config import fallback
import text_templates
from task_workspace import git


def next_module():
    import pipeline_next

    return pipeline_next


def waiting(sha: str, state: str):
    return wait("wait", {"ReleaseState": state}, head=sha)


@checks("release-pr", variants={"cut": ()})
def cut(context, stage: dict, step: dict):
    if context.pull is not None:
        return None
    if context.ack(stage, step):
        if cuttable(context):
            return end("blocked", msg("gate_release_cut_missing", context.base))
        return end("done", msg("gate_release_empty"))
    return act("cut")


def cuttable(context) -> bool:
    from release import plan
    git(context.root, "fetch", "--quiet", "--tags", "origin", context.base, optional=True)
    return plan(git(context.root, "rev-parse", f"origin/{context.base}^{{commit}}"), major=False)["mode"] == "release"


@observes("release-pr")
def observe_release(pipeline) -> dict:
    return current_draft(pipeline)


@checks("release-ready", variants={"fix": ("FailedChecks",), "wait": ("ReleaseState",), "ready": ()})
def release_ready(context, stage: dict, step: dict):
    pull = context.pull
    if pull.state == "closed":
        return end("done", msg("gate_outcome_closed"))
    if pull.state != "open":
        return None
    sha = pull.head_sha
    checks_found = context.checks(sha, False)
    check = checks_found.get(check_context())
    if getattr(check, "state", "") == "failure":
        return act("fix", {"FailedChecks": context.failed(checks_found)}, head=sha)
    state = checks_state(checks_found, next_module().skipped)
    if state == "failure":
        return waiting(sha, msg("gate_release_red", context.failed(checks_found)))
    checked = (not ci_checked() or getattr(check, "state", "") == "success") and next_module().green(checks_found) \
        and not state
    if checked and pull.draft:
        from pipeline_readiness import cut_of
        if not cut_of(sha, context.base):
            return end("blocked", msg("gate_release_not_cut", forge.change_ref(pull.number), context.base))
        return act("ready", head=sha)
    return None if checked else waiting(sha, msg("gate_release_checks"))


@action("release-ready")
def mark_release_ready(context, step, args, head: str = "") -> None:
    next_module().mark_ready(context.pull.number, step.head)


def released(context, step: dict, sha: str) -> dict:
    path = workflow(step["workflow"]) if step.get("workflow") else ""
    paths: dict[str, str] = {}

    def own(check) -> bool:
        run = forge.run_of(check.url)
        if run and run not in paths:
            paths[run] = forge.run_path(run)
        return not run or paths[run] == path

    return {name: check for name, check in context.checks(sha, True).items() if own(check)}


@checks("release-delivered", variants={"wait": ("ReleaseState",), "accept": ("SHA", "ReleaseJobs"),
                                        "hotfix": ("FailedChecks", "SHA")})
def delivered(context, stage: dict, step: dict):
    fix = context.fix
    sha = fix.merge_sha if fix is not None and fix.state == "merged" and fix.base == context.branch \
        else context.pull.merge_sha
    found = released(context, step, sha)
    engine = next_module()
    if not found:
        started = context.remembered("started", {}).get(sha) or engine.now()
        if engine.time.time() - moment(started) > engine.RELEASE_START_MINUTES * 60:
            return end("done", msg("gate_release_missing", sha[:9], engine.RELEASE_START_MINUTES))
        context.keep(started={sha: started})
    state = checks_state(found, engine.skipped)
    if not found or state == "pending" or not runs_finished(found):
        return waiting(sha, msg("gate_release_running"))
    if context.ack(stage, step).get("head") == sha:
        return end("done", msg("gate_release_done"))
    if state == "failure":
        return act("hotfix", {"FailedChecks": context.failed(found), "SHA": sha}, head=sha)
    return act("accept", {"SHA": sha, "ReleaseJobs": ", ".join(sorted(found))}, head=sha)


@observes("release-delivered")
def observe_delivery(pipeline) -> dict:
    raise Blocked(msg('runtime_release_completion_requires_observed_release_workflow_and_back_me'))


@checks("fix-green", variants={"fix": ("FailedChecks",)})
def fix_green(context, stage: dict, step: dict):
    fix = context.fix
    if fix.state == "closed":
        return end("done", msg("gate_release_fix_closed", forge.change_ref(fix.number)))
    if fix.state == "open":
        found = context.checks(fix.head_sha, False)
        if checks_state(found, next_module().skipped) == "failure":
            return act("fix", {"FailedChecks": context.failed(found)}, head=fix.head_sha)
    return None


@checks("fix-ready-status", variants={"review": (), "wait": ("ReleaseState",)})
def fix_ready(context, stage: dict, step: dict):
    fix = context.fix
    found = context.checks(fix.head_sha, False) if fix.state == "open" else {}
    if fix.state != "open" or fix.base != context.base or getattr(found.get(READY_STATUS), "state", "") == "success":
        return None
    engine = next_module()
    mark = context.remembered("fix_round") or {}
    if mark.get("head") != fix.head_sha:
        mark = {"head": fix.head_sha, "tries": 0}
    pending = any(protected_status(name) and check.state == "pending" for name, check in found.items()) \
        and not mark.get("retry")
    if pending and not mark.get("started"):
        mark = {**mark, "started": True, "since": mark.get("since") or engine.now()}
        context.keep(fix_round=mark)
    if pending or mark.get("since") and not mark.get("started"):
        if engine.time.time() - moment(mark["since"]) <= fallback("waitMinutes") * 60:
            return waiting(fix.head_sha, msg("gate_release_fix_round", forge.change_ref(fix.number)))
        if mark["tries"] >= fallback("retries"):
            return end("blocked", msg("gate_release_fix_stalled", forge.change_ref(fix.number)))
        context.keep(fix_round={"head": fix.head_sha, "tries": mark["tries"] + 1, "retry": True})
    return act("review", head=fix.head_sha)


@action("fix-review")
def request_fix_review(context, step, args, head: str = "") -> None:
    fix = context.fix
    forge.request_review(fix.number)
    mark = context.remembered("fix_round") or {}
    context.keep(fix_round={"head": fix.head_sha, "tries": mark.get("tries", 0) if mark.get("head") == fix.head_sha else 0,
                            "since": next_module().now()})


@checks("release-closed", variants={"close": ()})
def release_closed(context, stage: dict, step: dict):
    fix = context.fix
    if context.pull.state == "open" or git(context.root, "ls-remote", "--heads", "origin", "refs/heads/" + context.pull.head):
        return act("close", head=fix.merge_sha)
    return None


@action("release-close")
def close_release(context, step, args, head: str = "") -> None:
    pull = context.pull
    if pull.state == "open":
        failed = context.failed(context.checks(pull.head_sha, False))
        fix = forge.change_ref(context.fix.number)
        forge.close_noted(pull.number, text_templates.published(forge.CLOSE_NOTE, text_templates.render("comment/close-note", {
            "CloseReason": msg("gate_release_close_reason", failed), "CloseSuccessor": msg("gate_release_close_next", fix),
            "CloseKept": msg("gate_release_close_kept", fix), "CloseRemaining": msg("gate_release_close_left")})))
    try:
        forge.delete_branch(pull.head)
    except forge.ForgeError as error:
        if error.status != 404:
            raise
