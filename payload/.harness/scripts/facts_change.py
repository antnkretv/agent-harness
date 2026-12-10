from __future__ import annotations

import argparse
import sys

import change_cost
from ci_common import BASE_BRANCH, forge, git, git_run, kit_owned, msg, processes, tracker
from pipeline_facts import Action, Fact, act, end, pause
from pipeline_state import Blocked
import review_evidence
from task_workspace import Workspace
import text_templates


def terms(context) -> str:
    from facts_review import task_default

    entry = context.state.get("entry", {})
    base = entry.get("base") or BASE_BRANCH
    review, rounds, checks = (entry.get(key) or task_default(base, key) for key in ("review", "rounds", "checks"))
    found = msg("gate_entry", base.removeprefix("origin/"), review, rounds, entry.get("merge") or "human", checks)
    return found + (" " + msg("gate_checks_off") if checks == "none" else "")


def branch(context, stage: dict, step: dict):
    return None if context.data else act("claim", tail=terms(context))


def evidence_claim(pipeline) -> dict:
    change = pipeline.change()
    return pipeline.claim(change.head, change)


def observe_claim(pipeline) -> dict:
    change = pipeline.change() if pipeline.args.change or pipeline.state.get('change') else None
    return pipeline.claim(git('branch', '--show-current', cwd=pipeline.runtime.path), change, actor=True)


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


def stated(text: str) -> str:
    if not text.strip():
        raise argparse.ArgumentTypeError(msg("gate_assume_empty"))
    return text.strip()


def note_clarify(context, step, args, head: str = ""):
    def change(fresh: dict) -> None:
        clarify = fresh.setdefault("clarify", {})
        if args.question:
            clarify.update(questions=clarify.get("questions", []) + args.question, answered=False, done=False)
        if args.sdd:
            clarify["sdd"] = args.sdd
        waiting = clarify.get("questions") and not clarify.get("answered")
        if args.clarified or args.assume and not waiting:
            clarify["done"] = True
        fresh["assumptions"] = fresh.get("assumptions", []) + args.assume

    return change


def answered(state: dict) -> None:
    if state.get("clarify", {}).get("questions"):
        state["clarify"]["answered"] = True


def assumptions(context, live) -> dict:
    return {"Assumptions": "\n".join("- " + item for item in context.state.get("assumptions", [])) or msg("value_no")}


def ancestor(context, commit: str, of: str) -> bool | None:
    code = git_run("merge-base", "--is-ancestor", commit, of, cwd=context.path, check=False).returncode
    return None if code > 1 else code == 0


def merged_base(context, stage: dict, step: dict):
    from facts_review import pending

    base, started = context.data["base"], context.data.get("baseSha", "")
    old = git("merge-base", "--fork-point", base, "HEAD", check=False, cwd=context.path) or (
        started if started and ancestor(context, started, "HEAD") else "")
    rewritten = bool(old) and ancestor(context, old, base) is False
    behind = ancestor(context, base, "HEAD") is False
    if not (rewritten or behind) or context.committed and context.pull and context.pull.state == "open" and pending(context):
        return None
    return act("rebase", {"BaseRef": base, "OldBase": old[:12]}) if rewritten else act("merge", {"BaseRef": base})


def observe_base(pipeline) -> dict:
    base = pipeline.snapshot()['base']
    if git_run('merge-base', '--is-ancestor', base, 'HEAD', cwd=pipeline.runtime.path, check=False).returncode:
        raise Blocked(msg('runtime_current_base_has_not_been_merged_into_head'))
    return {'base': base}


def commits(context, stage: dict, step: dict):
    if context.dirty:
        return act("commit")
    return None if context.committed else act("implement")


def observe_commits(pipeline) -> dict:
    pipeline.require_clean()
    if not git('rev-list', pipeline.snapshot()['base'] + '..HEAD', cwd=pipeline.runtime.path):
        raise Blocked(msg('runtime_no_implementation_commits_relative_to_base'))
    return {'head': git('rev-parse', 'HEAD', cwd=pipeline.runtime.path)}


def clean(context, stage: dict, step: dict):
    return act("commit") if context.dirty else None


def observe_clean(pipeline) -> dict:
    pipeline.require_clean()
    return {'head': git('rev-parse', 'HEAD', cwd=pipeline.runtime.path)}


def pushed(context, stage: dict, step: dict):
    remote = git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + context.data["branch"], check=False,
                 cwd=context.path)
    if remote == context.head:
        return None
    if remote and ancestor(context, "HEAD", remote):
        return act("pull", {"TaskBranch": context.data["branch"]})
    return act("rewritten" if remote and ancestor(context, remote, "HEAD") is False else "push", {"TaskBranch": context.data["branch"]})


def description_flags(context, number: int = 0) -> str:
    return (f"--change {number} " if number else "") + "--session " + context.state["session"]


def draft_values(context) -> dict:
    off = context.state.get("entry", {}).get("checks") == "none"
    base = context.data["base"].removeprefix("origin/")
    action = msg("gate_draft_open", base) if not context.pull else msg("gate_draft_convert", context.pull.number)
    return {"DraftAction": action,
            "DescriptionFlags": description_flags(context),
            "DescriptionChecks": msg("gate_checks_off_description") if off else ""}


def opened(context, stage: dict, step: dict):
    if not context.pull or not context.pull.draft and not context.state.get("rounds"):
        return act("draft", draft_values(context))
    kept = change_cost.kept(context.pull.body)
    if not kept or kept[0] == context.state["session"] and change_cost.missing(kept[1]) and change_cost.journaled(context.state):
        number = context.pull.number
        return act("stats", {"ChangeNumber": number, "DescriptionFlags": description_flags(context, number)})
    return None


def current_draft(pipeline, bind: bool = False) -> dict:
    pipeline.require_clean()
    change = pipeline.change()
    if change.state != 'open' or not change.draft or change.head_sha != git('rev-parse', 'HEAD', cwd=pipeline.runtime.path):
        raise Blocked(msg('runtime_the_forge_does_not_confirm_the_current_draft_pr'))
    pipeline.claim(change.head, change)
    if bind:
        Workspace(pipeline.runtime.path).bind(change.number)
    return {'change': change.number, 'head': change.head_sha}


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
    from facts_review import current, pending, unreviewed

    label = merge_label(context)
    handoff = context.state["acks"].get("handoff", {}).get("head")
    head = context.pull.head_sha
    found = current(context).values()
    agent = label and context.state.get("entry", {}).get("merge") == "agent" and not context.pull.draft
    approved = found and all(item["state"] == "approve" and item["sha"] == head for item in found)
    if agent and not (unreviewed(context) or not pending(context) and approved):
        print(msg("gate_handoff_unapproved_head", head[:9]), file=sys.stderr)
    elif agent and not handoff == head == context.head:
        return act("handoff", {"MergeLabel": label, "ChangeNumber": context.pull.number})
    elif labels(context) & set(context.pull.labels):
        found = step.get("handoff", {})
        return act("merge", {
            "MergeLabel": found["label"], "MergeMethod": step.get("method", ""),
            "ChangeNumber": context.pull.number, "MergeHead": head}) if found.get("label") else None
    if context.watching(context.pull.number):
        return end(step["id"], msg("gate_outcome_waiting"))
    return act("watch", {"ChangeNumber": context.pull.number})


def authorized(context, stage: dict, step: dict):
    return awaited(context, step)


def observe_closed(pipeline) -> dict:
    change = pipeline.change()
    key = pipeline.related_issue(change.head, change)
    issue, read = tracker.readable(key) if key else (None, True)
    closing = bool(key and review_evidence.task_references(change).get(key))
    if change.state != 'merged' or (key and read and (issue is None or (closing and issue.open))):
        raise Blocked(msg('runtime_merged_pr_and_any_linked_task_closure_have_not_both_been_observed'))
    return {'change': change.number, 'issue': issue.key if issue else key, 'closing': closing, 'open': issue.open if issue else None}


def retired(context, stage: dict, step: dict):
    return act("cleanup", {"ChangeNumber": context.pull.number, "MainClone": context.workspace.common.parent})


def retire(pipeline, step: dict) -> None:
    Workspace(pipeline.runtime.path).finish(pipeline.change().number)


def reported(context, template: str, items: list[str]) -> None:
    path, text = text_templates.head_report(str(context.path), template, context.head)
    if not path:
        raise RuntimeError(msg("gate_report_missing", template, context.head[:12], ", ".join(items) or "-"))
    if missing := text_templates.uncovered(text, items):
        raise RuntimeError(msg("gate_report_uncovered", path, ", ".join(missing)))


def authored_files(context) -> list[str]:
    from generated_sources import authored
    from manifest import rule_setting

    fork = git_run("merge-base", context.data["base"], "HEAD", cwd=context.path).stdout.strip()
    owned, exclude = kit_owned(), rule_setting("pr-size", "exclude")
    changed = git_run("diff", "--name-only", "-M", "-z", fork, cwd=context.path).stdout.split("\0")
    return [path for path in changed if path and authored(path, owned, exclude)]


def simplified(context) -> None:
    skill = (context.path / processes()["simplification"]["doc"]).read_text(encoding="utf-8")
    angles = [line[4:].strip() for line in skill.splitlines() if line.startswith("### ")]
    reported(context, "report/simplify", angles + authored_files(context))


def self_checked(context) -> None:
    import agent_results

    doc = next(step["doc"] for step in processes()["simplification"]["steps"] if step["id"] == "self-check")
    reported(context, "report/self-check", agent_results.classes((context.path / doc).read_text(encoding="utf-8")))


FACTS = {
    "task-branch": Fact(branch, {"claim": ()}, observe=observe_claim, evidence=evidence_claim, history=True, first=True),
    "clarified": Fact(clarified, dict.fromkeys(("ask", "wait", "answered"), ("ClarifyQuestions",)), action="clarify",
                      report=assumptions),
    "base-merged": Fact(merged_base, {"merge": ("BaseRef",), "rebase": ("BaseRef", "OldBase")}, observe=observe_base, evidence=observe_base, history=True,
                        first=True),
    "committed": Fact(commits, {"commit": (), "implement": ()}, observe=observe_commits, evidence=observe_commits,
                      history=True),
    "clean": Fact(clean, {"commit": ()}, observe=observe_clean, history=True, first=True),
    "pushed": Fact(pushed, dict.fromkeys(("push", "pull", "rewritten"), ("TaskBranch",))),
    "draft-open": Fact(opened, {"draft": ("DraftAction", "DescriptionFlags", "DescriptionChecks"), "stats": ("ChangeNumber", "DescriptionFlags")},
                       observe=observe_draft, history=True, first=True),
    "issue-closed": Fact(observe=observe_closed, history=True, first=True),
    "workspace-retired": Fact(retired, {"cleanup": ("ChangeNumber", "MainClone")}, after="retire-workspace"),
    "simplified": Fact(done=simplified),
    "self-checked": Fact(done=self_checked),
}
ACTIONS = {
    "clarify": Action(note_clarify, flags=(("question", {"action": "append", "default": []}),
                                           ("assume", {"action": "append", "default": [], "type": stated}),
                                           ("clarified", {"action": "store_true"}), ("sdd", {"default": ""}))),
    "retire-workspace": Action(apply=retire),
}
