from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

import change_cost
from ci_common import BASE_BRANCH, forge, git, git_run, methodology, msg, processes, tracker
from executables import executable
from manifest import catalog_spec, extensions, module_setting, project
from pipeline_facts import Action, Fact, act, end, pause
from pipeline_state import Blocked
import review_evidence
from task_workspace import Workspace, dirty
import text_data
import text_templates


def terms(context) -> str:
    from facts_review import task_terms

    entry = context.state.get("entry", {})
    base = entry.get("base") or BASE_BRANCH
    found = task_terms(base, entry)
    text = msg("gate_entry", base.removeprefix("origin/"), found["review"], found["rounds"], found["merge"], found["checks"])
    return text + (" " + msg("gate_checks_off") if found["checks"] == "none" else "")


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
    if clarify.get("done"):
        return None
    values = {"ClarifyQuestions": "\n".join("- " + item for item in clarify.get("questions", []))}
    if clarify.get("questions") and not clarify.get("answered"):
        return pause("wait", values)
    if clarify.get("questions"):
        return act("answered", values)
    if not context.remembered("clarify_asked"):
        from session_log import journal_mark

        context.keep(clarify_asked=journal_mark(context.state))
    return act("ask", values)


def stated(text: str) -> str:
    if not text.strip():
        raise argparse.ArgumentTypeError(msg("gate_assume_empty"))
    return text.strip()


def note_clarify(context, step, args, head: str = ""):
    from session_log import spoke

    if (args.assume or args.clarified) and module_setting(project(), "agents", "pushback") == "full" \
            and not spoke(context.state, context.remembered("clarify_asked", {})):
        raise RuntimeError(msg("gate_clarify_silent"))

    def change(fresh: dict) -> None:
        clarify = fresh.setdefault("clarify", {})
        if args.question:
            clarify.update(questions=([] if clarify.get("done") else clarify.get("questions", [])) + args.question,
                           answered=False, done=False)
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


def planner(state: dict) -> dict | None:
    if state.get("entry", {}).get("plan") != "true":
        return None
    found = next((catalog_spec(f"plan/{name}").get("plan") for name in extensions("plan")), None)
    if not found:
        raise RuntimeError(msg("gate_plan_off"))
    return found


def task_commits(context) -> int:
    return int(git("rev-list", "--count", "--no-merges", context.data["base"] + "..HEAD", cwd=context.path))


def planned(context, stage: dict, step: dict):
    found = planner(context.state)
    if found is None or context.remembered("plan_commits") is not None:
        return None
    if subprocess.run([executable(found["ready"][0]), *found["ready"][1:], "--base", context.data["base"]], cwd=context.path,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0:
        context.keep(plan_commits=task_commits(context))
        return None
    return act("plan", {"PlanPrompt": (context.path / found["prompt"]).read_text(encoding="utf-8").strip()})


def commits(context, stage: dict, step: dict):
    if context.dirty:
        return act("commit")
    found = planner(context.state)
    if not found:
        return None if context.committed else act("implement", {"ImplementPlan": ""})
    if task_commits(context) > context.remembered("plan_commits"):
        return None
    return act("implement", {"ImplementPlan": "\n\n" + (context.path / found["implement"]).read_text(encoding="utf-8").strip()})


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
    return f"--change {number}" if number else ""


def draft_values(context) -> dict:
    off = context.state.get("entry", {}).get("checks") == "none"
    base = context.data["base"].removeprefix("origin/")
    return {"DraftAction": msg("gate_draft_open", base),
            "DescriptionFlags": description_flags(context),
            "DescriptionChecks": msg("gate_checks_off_description") if off else ""}


def opened(context, stage: dict, step: dict):
    if not context.pull:
        return act("draft", draft_values(context))
    kept = change_cost.kept(context.pull.body)
    if not kept or kept[0] == change_cost.key(context.state) and change_cost.missing(kept[1]) and change_cost.transcribed(context.state):
        number = context.pull.number
        return act("stats", {"ChangeNumber": number, "DescriptionFlags": description_flags(context, number)})
    return None


def current_change(pipeline, bind: bool = False) -> dict:
    pipeline.require_clean()
    change = pipeline.change()
    if change.state != 'open' or change.head_sha != git('rev-parse', 'HEAD', cwd=pipeline.runtime.path):
        raise Blocked(msg('runtime_the_forge_does_not_confirm_the_current_pr'))
    pipeline.claim(change.head, change)
    if bind:
        Workspace(pipeline.runtime.path).bind(change.number)
    return {'change': change.number, 'head': change.head_sha}


def observe_change(pipeline) -> dict:
    return current_change(pipeline, bind=True)


def mark_ready(number: int, head: str) -> None:
    forge.mark_ready(number)
    seen = forge.change(number)
    if seen is None or seen.head_sha != head:
        raise RuntimeError(msg("gate_ready_stale", number))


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
    return {**found, "watch": ("TaskBranch",)}


def awaited(context, step: dict):
    from facts_review import current, pending, unreviewed

    label = merge_label(context)
    handoff = context.state["acks"].get("handoff", {}).get("head")
    head = context.pull.head_sha
    found = current(context).values()
    agent = label and context.state.get("entry", {}).get("merge") == "agent"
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
    if context.watching(context.data["branch"]):
        return end(step["id"], msg("gate_outcome_waiting"))
    return act("watch", {"TaskBranch": context.data["branch"]})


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
    return end("done", "", variant="cleanup", values={"ChangeNumber": context.pull.number, "TaskBranch": context.data["branch"],
                           "MainClone": context.workspace.main})


def retire(pipeline, step: dict) -> None:
    Workspace(pipeline.runtime.path).finish(pipeline.change().number)


REPORTED = {
    "simplify": ("report/simplify", lambda body: text_templates.render("report/simplify", {
        "SimplifyReport": text_templates.form_text("SimplifyReport", body)})),
    "self-check": ("report/self-check", lambda body: text_templates.render("report/self-check", {
        "SelfCheckReport": text_templates.form_text("SelfCheckReport", body)})),
}
TOKENS = methodology("tokens.report")
LINE = re.compile(rf"^- (?P<item>[^:\n]+?): (?P<kind>{TOKENS['change']}|{TOKENS['finding']}|{TOKENS['none']}): \S.*$", re.M)
ANSWERS = {TOKENS["change"]: re.compile(rf"{TOKENS['kept']}|{TOKENS['reverted']}: \S.*"),
           TOKENS["finding"]: re.compile(rf"{TOKENS['fixed']}: (?P<commit>[0-9a-f]{{7,40}})|{TOKENS['rejected']}: \S.*")}
ANSWER = re.compile(r"(\d+): *(\S.*)")
POINTS = re.compile(r"^1\. .*?(?=\n\n|\Z)", re.M | re.S)
TITLE = re.compile(r"^(\d+)\. \*\*(.+?)\.\*\*", re.M)
BUILD = ["python3", ".harness/kit/scripts/check/check-all.py"]


def epoch(state: dict, head: str) -> int:
    return len({item["head"] for item in state["rounds"] if item["head"] != head})


def report_of(context, name: str, head: str = "") -> tuple[str, dict]:
    head = head or context.head
    return text_templates.task_report(str(context.path), REPORTED[name][0], context.data["branch"], head, epoch(context.state, head))


def lines_of(data: dict) -> list[str]:
    return json.loads(data.get("Lines") or "[]")


def unanswered(data: dict) -> list[str]:
    answers = json.loads(data.get("Answers") or "{}")
    return [str(number) for number, line in enumerate(lines_of(data), 1)
            if LINE.match(line)["kind"] in ANSWERS and str(number) not in answers]


def inert(text: str) -> str:
    return text_data.inert(text.strip()).replace("-->", "->")


def write(context, path: str, name: str, data: dict) -> str:
    answers = json.loads(data["Answers"])
    titles = dict(TITLE.findall(self_check_points(context))) if name == "self-check" else {}
    found = [LINE.match(line) for line in lines_of(data)]
    body = "\n".join(f"- {number}. {titles.get(item['item'], item['item'])}{item.string[item.end('item'):]}"
                     + (f"\n  - {answers[str(number)]}" if str(number) in answers else "")
                     for number, item in enumerate(found, 1))
    template, render = REPORTED[name]
    return text_templates.write_report(str(context.path), path, template, data, render(body))


def self_check_points(context) -> str:
    doc = next(step["doc"] for step in processes()["simplification"]["steps"] if step["id"] == "self-check")
    return POINTS.search((context.path / doc).read_text(encoding="utf-8")).group(0)


def edit_prompt(context, name: str, head: str) -> tuple[str, list[str]]:
    import agent_results

    values = {"WorkTree": context.path, "BaseRef": context.data["base"], "Head": head}
    if name == "simplify":
        angles = processes()["simplification"]["angles"]
        return text_templates.prompt("agent/simplify", {**values, "Angles": ", ".join(angles)}), angles
    points = self_check_points(context)
    return text_templates.prompt("agent/self-check", {**values, "SelfCheckItems": points}), agent_results.classes(points)


def edit_files(context, name: str) -> tuple[Path, Path]:
    return context.session_file(f"{name}.prompt.md"), context.session_file(f"{name}.response.md")


def reissued(context, name: str) -> dict[int, Path]:
    first = edit_files(context, name)[0]
    return {int(found[1]): path for path in first.parent.glob(f"{name}-*.prompt.md")
            if (found := re.fullmatch(rf"{re.escape(name)}-(\d+)\.prompt\.md", path.name))}


def issued(context, name: str) -> Path:
    found = reissued(context, name)
    return found[max(found)] if found else edit_files(context, name)[0]


def deferred(field: str, text: str) -> str:
    import text_gate

    fault = text_gate.deferral(field, text) if text_gate.defer_checked() else ""
    return fault and fault + "\n\n" + text_gate.defer_note()


def verify(context, name: str, before: str, after: str) -> None:
    from session_log import runner, subagent_answered, session_journal

    tree = str(context.path)
    items = edit_prompt(context, name, before)[1]
    prompt, response = issued(context, name), edit_files(context, name)[1]
    said = subagent_answered(runner(context.state), session_journal(context.state), str(prompt), str(response))[1]
    if (dirty(context.path) or git("branch", "--show-current", cwd=tree) != context.data["branch"]
            or ancestor(context, before, after) is not True or int(git("rev-list", "--count", f"{before}..{after}", cwd=tree)) > 1):
        raise RuntimeError(msg("gate_edit_tree", name, before[:12], after[:12]))
    lines = [inert(found.group(0)) for found in LINE.finditer(said)]
    if missing := [item for item in items if item not in {LINE.match(line)["item"] for line in lines}]:
        raise RuntimeError(msg("gate_report_uncovered", name, ", ".join(missing), response))
    if fault := deferred(name, "\n".join(line[LINE.match(line).end("kind") + 2:] for line in lines)):
        fresh = prompt.with_name(f"{name}-{max(reissued(context, name), default=1) + 1}.prompt.md")
        fresh.write_text(edit_prompt(context, name, before)[0] + "\n\n" + fault, encoding="utf-8")
        raise RuntimeError(msg("gate_report_deferred", name, fault, fresh))
    write(context, "", name, {"SHA": after, "Branch": context.data["branch"], "Round": str(epoch(context.state, after)),
                              "Lines": json.dumps(lines, ensure_ascii=False), "Answers": "{}"})
    for path in reissued(context, name).values():
        path.unlink()


def built(context) -> bool:
    record = context.remembered("build", {})
    return context.state.get("entry", {}).get("checks") == "none" or record.get("ok") and record.get("head") == context.head


def edited(name: str):
    def check(context, stage: dict, step: dict):
        path, data = report_of(context, name)
        if not path or (not context.pull and data["SHA"] != context.head):
            return act("launch", {"PromptPath": issued(context, name)})
        if waiting := unanswered(data):
            return act("answer", {"ReportPath": path, "ReportLines": ", ".join(waiting)})
        return None if built(context) else act("build", {"BuildTail": context.remembered("build", {}).get("tail", "")})

    return check


def subagent(context, step, args, head: str = ""):
    from session_log import session_journal

    name = step.key.rpartition("/")[2]
    prepared = context.remembered(name, {})
    if prepared.get("rounds") == len(context.state["rounds"]) and ancestor(context, prepared.get("head", ""), head):
        verify(context, name, prepared["head"], head)
        return lambda fresh: fresh.setdefault("facts", {}).pop(name, None)
    session_journal(context.state)
    prompt, response = edit_files(context, name)
    for path in reissued(context, name).values():
        path.unlink()
    prompt.write_text(edit_prompt(context, name, head)[0], encoding="utf-8")
    response.unlink(missing_ok=True)
    return lambda fresh: fresh.setdefault("facts", {}).update({name: {"head": head, "rounds": len(fresh["rounds"])}})


def build(context, step, args, head: str = ""):
    from pipeline_next import run_command

    outcome = run_command({"command": BUILD, "base": True}, context.data, context.session_file("build.log"))
    return lambda fresh: fresh.setdefault("facts", {}).update(build={"head": head, **outcome})


def answer(context, step, args, head: str = ""):
    head = head or context.head
    found = [(name, *report_of(context, name, head)) for name in REPORTED]
    name, path, data = next((item for item in found if item[1] and unanswered(item[2])), ("", "", {}))
    if not path:
        raise RuntimeError(msg("gate_answer_none"))
    lines, answers = lines_of(data), json.loads(data["Answers"])
    for given in args.answer:
        parsed = ANSWER.fullmatch(given.strip())
        number = int(parsed.group(1)) if parsed else 0
        line = lines[number - 1] if 0 < number <= len(lines) else ""
        rule = ANSWERS.get(LINE.match(line)["kind"]) if line else None
        fits = rule.fullmatch(parsed.group(2)) if rule else None
        commit = fits.groupdict().get("commit") if fits else None
        if not fits or commit and (ancestor(context, commit, head) is not True or ancestor(context, commit, data["SHA"]) is not False):
            raise RuntimeError(msg("gate_answer_invalid", given))
        if fault := deferred(str(number), parsed.group(2)):
            raise RuntimeError(fault)
        answers[str(number)] = inert(parsed.group(2))
    write(context, path, name, {**data, "Answers": json.dumps(answers, ensure_ascii=False)})


EDIT_VARIANTS = {"launch": ("PromptPath",), "answer": ("ReportPath", "ReportLines"), "build": ("BuildTail",)}
FACTS = {
    "task-branch": Fact(branch, {"claim": ()}, observe=observe_claim, evidence=evidence_claim, history=True, first=True),
    "clarified": Fact(clarified, dict.fromkeys(("ask", "wait", "answered"), ("ClarifyQuestions",)), action="clarify",
                      report=assumptions),
    "base-merged": Fact(merged_base, {"merge": ("BaseRef",), "rebase": ("BaseRef", "OldBase")}, observe=observe_base, evidence=observe_base, history=True,
                        first=True),
    "planned": Fact(planned, {"plan": ("PlanPrompt",)}),
    "committed": Fact(commits, {"commit": (), "implement": ("ImplementPlan",)}, observe=observe_commits, evidence=observe_commits,
                      history=True),
    "clean": Fact(clean, {"commit": ()}, observe=observe_clean, history=True, first=True),
    "pushed": Fact(pushed, dict.fromkeys(("push", "pull", "rewritten"), ("TaskBranch",))),
    "change-open": Fact(opened, {"draft": ("DraftAction", "DescriptionFlags", "DescriptionChecks"), "stats": ("ChangeNumber", "DescriptionFlags")},
                       observe=observe_change, history=True, first=True),
    "issue-closed": Fact(observe=observe_closed, history=True, first=True),
    "workspace-retired": Fact(retired, {"cleanup": ("ChangeNumber", "TaskBranch", "MainClone")}, after="retire-workspace"),
    "simplified": Fact(edited("simplify"), EDIT_VARIANTS, action="answer"),
    "self-checked": Fact(edited("self-check"), EDIT_VARIANTS, action="answer"),
}
ACTIONS = {
    "clarify": Action(note_clarify, flags=(("question", {"action": "append", "default": []}),
                                           ("assume", {"action": "append", "default": [], "type": stated}),
                                           ("clarified", {"action": "store_true"}))),
    "retire-workspace": Action(apply=retire),
    "subagent": Action(subagent),
    "build": Action(build),
    "answer": Action(answer, flags=(("answer", {"action": "append", "default": [], "metavar": "N"}),)),
}
