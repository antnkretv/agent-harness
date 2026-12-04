from __future__ import annotations

import subprocess

import change_cost
from ci_common import BASE_BRANCH, forge, msg, tracker
from pipeline_facts import act, action, applies, checks, declare, describes, end, hears, observes, pause, reports
from pipeline_state import Blocked
import review_evidence
from task_workspace import Workspace, git


def terms(context) -> str:
    from facts_review import review_default, round_limit

    entry = context.state.get("entry", {})
    base = entry.get("base") or BASE_BRANCH
    return msg("gate_entry", base.removeprefix("origin/"), entry.get("review") or review_default(base),
               entry.get("rounds") or round_limit(context, context.step_of("reviewed")) or "max",
               entry.get("merge") or "human")


describes("task-branch")(terms)


@checks("task-branch", variants={"claim": ()})
def branch(context, stage: dict, step: dict):
    return None if context.data else act("claim", tail=terms(context))


def evidence_claim(pipeline) -> dict:
    change = pipeline.change()
    return pipeline.claim(change.head, change)


@observes("task-branch", history=True, first=True, evidence=evidence_claim)
def observe_claim(pipeline) -> dict:
    change = pipeline.change() if pipeline.args.change or pipeline.state.get('change') else None
    return pipeline.claim(pipeline.runtime.git('branch', '--show-current'), change, actor=True)


@checks("clarified", variants=dict.fromkeys(("ask", "wait", "answered"), ("ClarifyQuestions",)), action="clarify")
def clarified(context, stage: dict, step: dict):
    clarify = context.state.get("clarify", {})
    if clarify.get("done") or clarify.get("sdd") and (context.path / clarify["sdd"] / "spec.md").is_file():
        return None
    values = {"ClarifyQuestions": "\n".join("- " + item for item in clarify.get("questions", []))}
    track = clarify.get("sdd", "")
    if clarify.get("questions") and not clarify.get("answered"):
        return pause("wait", values, edits=track)
    if clarify.get("questions"):
        return act("answered", values, edits=track)
    return act("ask", values, edits=track)


@action("clarify", flags=(("question", {"action": "append", "default": []}),
                          ("assume", {"action": "append", "default": []}),
                          ("clarified", {"action": "store_true"}), ("sdd", {"default": ""})))
def note_clarify(context, step, args, head: str = ""):
    def change(fresh: dict) -> None:
        clarify = fresh.setdefault("clarify", {})
        if args.question:
            clarify.update(questions=clarify.get("questions", []) + args.question, answered=False)
        if args.sdd:
            clarify["sdd"] = args.sdd
        if args.clarified:
            clarify["done"] = True
        fresh["assumptions"] = fresh.get("assumptions", []) + args.assume

    return change


@hears("clarified")
def answered(state: dict) -> None:
    if state.get("clarify", {}).get("questions"):
        state["clarify"]["answered"] = True


@reports("clarified")
def assumptions(context, live) -> dict:
    return {"Assumptions": "\n".join("- " + item for item in context.state.get("assumptions", [])) or msg("value_no")}


@checks("base-merged", variants={"merge": ("BaseRef",)})
def merged_base(context, stage: dict, step: dict):
    from facts_review import pending

    base = context.data["base"]
    behind = subprocess.run(["git", "-C", str(context.path), "merge-base", "--is-ancestor", base, "HEAD"],
                            capture_output=True, check=False).returncode == 1
    if not behind or context.committed and context.pull and context.pull.state == "open" and pending(context):
        return None
    return act("merge", {"BaseRef": base})


@observes("base-merged", history=True, first=True, evidence=True)
def observe_base(pipeline) -> dict:
    base = pipeline.snapshot()['base']
    result = subprocess.run(['git', '-C', pipeline.runtime.path, 'merge-base', '--is-ancestor', base, 'HEAD'], check=False)
    if result.returncode:
        raise Blocked(msg('runtime_current_base_has_not_been_merged_into_head'))
    return {'base': base}


@checks("committed", variants={"commit": (), "implement": ()})
def commits(context, stage: dict, step: dict):
    if context.dirty:
        return act("commit")
    return None if context.committed else act("implement")


@observes("committed", history=True, evidence=True)
def observe_commits(pipeline) -> dict:
    pipeline.require_clean()
    if not pipeline.runtime.git('rev-list', pipeline.snapshot()['base'] + '..HEAD'):
        raise Blocked(msg('runtime_no_implementation_commits_relative_to_base'))
    return {'head': pipeline.runtime.git('rev-parse', 'HEAD')}


@checks("clean", variants={"commit": ()})
def clean(context, stage: dict, step: dict):
    return act("commit") if context.dirty else None


@observes("clean", history=True, first=True)
def observe_clean(pipeline) -> dict:
    pipeline.require_clean()
    return {'head': pipeline.runtime.git('rev-parse', 'HEAD')}


@checks("pushed", variants={"push": ("TaskBranch",)})
def pushed(context, stage: dict, step: dict):
    remote = git(context.path, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + context.data["branch"],
                 optional=True)
    return None if remote == context.head else act("push", {"TaskBranch": context.data["branch"]})


def draft_values(context) -> dict:
    return {"BaseBranch": context.data["base"].removeprefix("origin/"),
            "DescriptionFlags": "--session " + context.state["session"]}


@checks("draft-open", variants={"draft": ("BaseBranch", "DescriptionFlags"),
                                 "stats": ("ChangeNumber", "DescriptionFlags")})
def opened(context, stage: dict, step: dict):
    if not context.pull:
        return act("draft", draft_values(context))
    kept = change_cost.kept(context.pull.body)
    if not kept or kept[0] == context.state["session"] and change_cost.missing(kept[1]) and change_cost.journaled(context.state):
        number = context.pull.number
        return act("stats", {"ChangeNumber": number,
                             "DescriptionFlags": f"--change {number} --session {context.state['session']}"})
    return None


def current_draft(pipeline, bind: bool = False) -> dict:
    pipeline.require_clean()
    change = pipeline.change()
    if change.state != 'open' or not change.draft or change.head_sha != pipeline.runtime.git('rev-parse', 'HEAD'):
        raise Blocked(msg('runtime_the_forge_does_not_confirm_the_current_draft_pr'))
    pipeline.claim(change.head, change)
    if bind:
        Workspace(pipeline.runtime.path).bind(change.number)
    return {'change': change.number, 'head': change.head_sha}


@observes("draft-open", history=True, first=True)
def observe_draft(pipeline) -> dict:
    return current_draft(pipeline, bind=True)


def mark_ready(number: int, head: str) -> None:
    forge.mark_ready(number)
    seen = forge.change(number)
    if seen is None or seen.head_sha != head:
        raise RuntimeError(msg("gate_ready_stale", number))
    if seen.draft:
        raise RuntimeError(msg("gate_ready_kept"))


def labelled(steps: list[dict]) -> bool:
    return any(step.get("handoff") for step in steps)


def labels(context) -> set[str]:
    return {step["handoff"]["label"] for _, step in context.steps if step.get("handoff", {}).get("label")}


def merge_label(context) -> str:
    return next(iter(sorted(labels(context))), "")


def handed(step: dict, steps: list[dict]) -> dict[str, tuple[str, ...]]:
    found = {"handoff": ("MergeLabel", "ChangeNumber")} if labelled(steps) else {}
    if step.get("handoff"):
        found["merge"] = ("MergeLabel", "MergeMethod", "ChangeNumber", "MergeHead")
    return {**found, "watch": ("ChangeNumber",)}


def awaited(context, step: dict):
    label = merge_label(context)
    handoff = context.state["acks"].get("handoff", {}).get("head")
    if (label and context.state.get("entry", {}).get("merge") == "agent" and not context.pull.draft
            and not handoff == context.pull.head_sha == context.head):
        return act("handoff", {"MergeLabel": label, "ChangeNumber": context.pull.number})
    if labels(context) & set(context.pull.labels):
        found = step.get("handoff", {})
        return act("merge", {
            "MergeLabel": found["label"], "MergeMethod": step.get("method", ""),
            "ChangeNumber": context.pull.number, "MergeHead": context.pull.head_sha}) if found.get("label") else None
    if context.watching(context.pull.number):
        return end(step["id"], msg("gate_outcome_waiting"))
    return act("watch", {"ChangeNumber": context.pull.number})


@checks("merge-authorized", variants=handed)
def authorized(context, stage: dict, step: dict):
    return awaited(context, step)


@observes("issue-closed", history=True, first=True)
def observe_closed(pipeline) -> dict:
    change = pipeline.change()
    key = pipeline.related_issue(change.head, change)
    issue = tracker.issue(key) if key else None
    closing = bool(key and review_evidence.task_references(change).get(key))
    if change.state != 'merged' or (key and (issue is None or (closing and issue.open))):
        raise Blocked(msg('runtime_merged_pr_and_any_linked_task_closure_have_not_both_been_observed'))
    return {'change': change.number, 'issue': issue.key if issue else '', 'closing': closing, 'open': issue.open if issue else None}


@checks("workspace-retired", variants={"cleanup": ("ChangeNumber", "MainClone")})
def retired(context, stage: dict, step: dict):
    return act("cleanup", {"ChangeNumber": context.pull.number, "MainClone": context.workspace.common.parent})


@applies("retire-workspace")
def retire(pipeline, step: dict) -> None:
    Workspace(pipeline.runtime.path).finish(pipeline.change().number)


declare("workspace-retired", after="retire-workspace")
