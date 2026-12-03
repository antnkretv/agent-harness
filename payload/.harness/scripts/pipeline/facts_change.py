from __future__ import annotations

import subprocess

import change_cost
from ci_common import msg, tracker
from pipeline_facts import checks, finishes, observes
from pipeline_next import Step, claim, clarify_step, described, drafted
from pipeline_state import Blocked
import review_evidence
from task_workspace import Workspace, git
import text_templates


@checks("branch")
def branch(context, step: dict):
    return None if context.data else Step(step["id"], claim(context.state, context.steps))


def evidence_claim(pipeline) -> dict:
    change = pipeline.change()
    return pipeline.claim(change.head, change)


@observes("branch", history=True, first=True, evidence=evidence_claim)
def observe_claim(pipeline) -> dict:
    change = pipeline.change() if pipeline.args.change or pipeline.state.get('change') else None
    return pipeline.claim(pipeline.runtime.git('branch', '--show-current'), change, actor=True)


@checks("clarified")
def clarified(context, step: dict):
    return clarify_step(context.state, step, context.path)


@checks("merged-base")
def merged_base(context, step: dict):
    base = context.data["base"]
    behind = subprocess.run(["git", "-C", str(context.path), "merge-base", "--is-ancestor", base, "HEAD"],
                            capture_output=True, check=False).returncode == 1
    if not behind or context.committed and context.pull and context.pull.state == "open" and context.pending:
        return None
    return context.step(step, text_templates.prompt("session/sync-base", context.values(step, BaseRef=base)))


@observes("merged-base", history=True, first=True, evidence=True)
def observe_base(pipeline) -> dict:
    base = pipeline.snapshot()['base']
    result = subprocess.run(['git', '-C', pipeline.runtime.path, 'merge-base', '--is-ancestor', base, 'HEAD'], check=False)
    if result.returncode:
        raise Blocked(msg('runtime_current_base_has_not_been_merged_into_head'))
    return {'base': base}


@checks("commits")
def commits(context, step: dict):
    if context.dirty:
        return context.step(step, text_templates.prompt("session/commit", context.values(step)))
    if context.committed:
        return None
    return context.step(step, text_templates.prompt("session/implement", context.values(step)))


@observes("commits", history=True, evidence=True)
def observe_commits(pipeline) -> dict:
    pipeline.require_clean()
    if not pipeline.runtime.git('rev-list', pipeline.snapshot()['base'] + '..HEAD'):
        raise Blocked(msg('runtime_no_implementation_commits_relative_to_base'))
    return {'head': pipeline.runtime.git('rev-parse', 'HEAD')}


@checks("simplification-checkpoint")
def clean(context, step: dict):
    return context.step(step, text_templates.prompt("session/commit", context.values(step))) if context.dirty else None


@observes("simplification-checkpoint", history=True, first=True)
def observe_clean(pipeline) -> dict:
    pipeline.require_clean()
    return {'head': pipeline.runtime.git('rev-parse', 'HEAD')}


@checks("pushed-head")
def pushed(context, step: dict):
    remote = git(context.path, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + context.data["branch"],
                 optional=True)
    return None if remote == context.head else context.step(step, text_templates.prompt(
        "session/push", context.values(step, TaskBranch=context.data["branch"])))


@checks("draft-pr")
def opened(context, step: dict):
    if not context.pull:
        return context.step(step, drafted(context.state, context.data, step))
    kept = change_cost.kept(context.pull.body)
    if not kept or kept[0] == context.state["session"] and change_cost.missing(kept[1]) and change_cost.journaled(context.state):
        text = text_templates.prompt("session/draft-stats", context.values(step, ChangeNumber=context.pull.number))
        return context.step(step, described(text, f"--change {context.pull.number} --session {context.state['session']}"))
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


@observes("draft-pr", history=True, first=True)
def observe_draft(pipeline) -> dict:
    return current_draft(pipeline, bind=True)


@observes("closed-issue", history=True, first=True)
def observe_closed(pipeline) -> dict:
    change = pipeline.change()
    key = pipeline.related_issue(change.head, change)
    issue = tracker.issue(key) if key else None
    closing = bool(key and review_evidence.task_references(change).get(key))
    if change.state != 'merged' or (key and (issue is None or (closing and issue.open))):
        raise Blocked(msg('runtime_merged_pr_and_any_linked_task_closure_have_not_both_been_observed'))
    return {'change': change.number, 'issue': issue.key if issue else '', 'closing': closing, 'open': issue.open if issue else None}


@checks("retired-workspace")
def retired(context, step: dict):
    return context.step(step, text_templates.prompt("session/cleanup", context.values(
        step, ChangeNumber=context.pull.number, MainClone=context.workspace.common.parent)))


finishes("retired-workspace")
