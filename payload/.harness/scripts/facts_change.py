from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

import change_cost
from ci_common import BASE_BRANCH, forge, git, git_run, load_prompt, methodology, msg, processes, tracker
from executables import executable
from manifest import catalog_spec, extensions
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
    return None if context.data else act("start", tail=terms(context))


def evidence_start(pipeline) -> dict:
    change = pipeline.change()
    return pipeline.claim(change.head, change)


def observe_start(pipeline) -> dict:
    change = pipeline.change() if pipeline.args.change or pipeline.state.get('change') else None
    return pipeline.claim(git('branch', '--show-current', cwd=pipeline.runtime.path), change, actor=True)


OPTION = re.compile(r"^[ \t]*(?:-|\d+\.)[ \t]+\S", re.M)


def angle_lines(angles: list[str]) -> list[re.Pattern]:
    return [re.compile(rf"^[ \t]*-[ \t]*{re.escape(angle)}[ \t]*:[ \t]*(\S.*)$", re.M | re.I) for angle in angles]


def scope(text: str, angles: list[str]) -> set[str] | None:
    found = [line.search(text) for line in angle_lines(angles)]
    return {item[1].strip().rstrip(".").casefold() for item in found} if all(found) else None


def options(text: str, angles: list[str]) -> int:
    for line in angle_lines(angles):
        text = line.sub("", text)
    return len(OPTION.findall(text))


def scope_values(step: dict, plan: dict) -> dict:
    lines, asked = angle_lines(step["angles"]), plan.get("questions", [])
    sweep = [found[0].strip() for text in asked for line in lines for found in line.finditer(text)]
    for line in lines:
        asked = [re.sub(line.pattern + r"\n?", "", text, flags=line.flags) for text in asked]
    return {"PlanQuestions": "\n\n".join(text.strip() for text in asked),
            "PlanScope": "\n".join(sweep) or "-", "ScopeAngles": "\n".join(f"- {angle}:" for angle in step["angles"])}


def planned(context, stage: dict, step: dict):
    plan = context.state.get("plan", {})
    found = planner(context.state)
    if found is None and plan.get("done") or found is not None and context.remembered("plan_commits") is not None:
        return None
    values = scope_values(step, plan)
    if plan.get("questions") and not plan.get("answered"):
        return pause("wait", values)
    if not context.remembered("plan_asked"):
        from session_log import journal_mark

        context.keep(plan_asked=journal_mark(context.state) or {"at": context.now()})
    if found is None:
        return act("answered" if plan.get("questions") else "ask", values)
    if plan.get("scope") and plan_holds(context, found["ready"]):
        context.keep(plan_commits=task_commits(context))
        return None
    return act("plan", {**values, "PlanPrompt": load_prompt(context.path / found["prompt"]).strip()})


def note_plan(context, step, args, head: str = ""):
    from session_log import spoke

    declared = context.step_of("planned")
    angles, plan = declared["angles"], context.state.get("plan", {})
    if any(options(question, angles) < 2 for question in args.question):
        raise RuntimeError(msg("gate_question_form"))
    found = [items for items in (scope(text, angles) for text in [*args.question, args.planned]) if items]
    clear = declared["clear"].casefold()
    explained = rf"{re.escape(clear)}(?:\s*[-–—:;,(]\s*(?!.*\b(?:но|кроме|однако|если|только)\b).*)?"
    objection = plan.get("objection") or any(not re.fullmatch(explained, item) for items in found for item in items)
    unasked = objection and not (plan.get("objection") and plan.get("answered"))
    if args.planned and (not (found or plan.get("scope")) or unasked):
        raise RuntimeError(msg("gate_plan_scope", ", ".join(angles), declared["clear"]))
    if args.planned and not spoke(context.state, context.remembered("plan_asked", {})):
        raise RuntimeError(msg("gate_plan_silent"))

    def change(fresh: dict) -> None:
        current = fresh.setdefault("plan", {})
        if args.question:
            current.update(questions=([] if current.get("answered") else current.get("questions", [])) + args.question, answered=False)
        if found:
            current.update(scope=True, objection=objection)
        if args.planned and not (current.get("questions") and not current.get("answered")):
            current["done"] = True

    return change


def answered(state: dict) -> None:
    if state.get("plan", {}).get("questions"):
        state["plan"]["answered"] = True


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
    return int(git("rev-list", "--count", "--no-merges", (context.data.get("fork") or context.data["base"]) + "..HEAD", cwd=context.path))


def plan_holds(context, command: list[str]) -> bool:
    return subprocess.run([executable(command[0]), *command[1:], "--base", context.data["base"]], cwd=context.path,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0


def commits(context, stage: dict, step: dict):
    if context.dirty:
        return act("commit")
    found = planner(context.state)
    if not found:
        return None if context.committed else act("implement")
    if task_commits(context) > context.remembered("plan_commits") and (not found.get("done") or plan_holds(context, found["done"])):
        return None
    return act("by-plan", {"ImplementPlan": load_prompt(context.path / found["implement"]).strip()})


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
    from merge_policy import required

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
            "MergeLabel": found["label"], "MergeMethod": required(context.pull.head, context.pull.base),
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
DONE = {"simplify": "simplified", "self-check": "self-checked"}
POINTS = re.compile(r"^1\. .*?(?=\n\n|\Z)", re.M | re.S)
TITLE = re.compile(r"^(\d+)\. \*\*(.+?)\.\*\*", re.M)


def report_of(context, name: str, head: str = "") -> tuple[str, dict]:
    return text_templates.task_report(str(context.path), REPORTED[name][0], context.data["branch"], head or context.head)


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
    from session_log import issue, journaled, runner, subagent_answered, session_journal

    tree = str(context.path)
    items = edit_prompt(context, name, before)[1]
    prompt, response = issued(context, name), edit_files(context, name)[1]
    journal = session_journal(context.state) if journaled(context.state) else ""
    said = subagent_answered(runner(context.state), journal, str(prompt), str(response), context.state.get("answers", {}))[1]
    if (dirty(context.path) or git("branch", "--show-current", cwd=tree) != context.data["branch"]
            or ancestor(context, before, after) is not True):
        raise RuntimeError(msg("gate_edit_tree", name, before[:12], after[:12]))
    lines = [inert(found.group(0)) for found in LINE.finditer(said)]
    if missing := [item for item in items if item not in {LINE.match(line)["item"] for line in lines}]:
        raise RuntimeError(msg("gate_report_uncovered", name, ", ".join(missing), response))
    if fault := deferred(name, "\n".join(line[LINE.match(line).end("kind") + 2:] for line in lines)):
        fresh = prompt.with_name(f"{name}-{max(reissued(context, name), default=1) + 1}.prompt.md")
        issue(fresh, edit_prompt(context, name, before)[0] + "\n\n" + fault, context.state)
        raise RuntimeError(msg("gate_report_deferred", name, fault, fresh))
    write(context, "", name, {"SHA": after, "Branch": context.data["branch"],
                              "Lines": json.dumps(lines, ensure_ascii=False), "Answers": "{}"})
    for path in reissued(context, name).values():
        path.unlink()


def edited(name: str):
    def check(context, stage: dict, step: dict):
        if context.remembered(DONE[name]):
            return None
        path, data = report_of(context, name)
        if not path:
            return act("launch", {"PromptPath": issued(context, name)})
        if waiting := unanswered(data):
            return act("answer", {"ReportPath": path, "ReportLines": ", ".join(waiting)})
        context.keep(**{DONE[name]: context.head})
        return None

    return check


def subagent(context, step, args, head: str = ""):
    from session_log import issue, journaled, session_journal

    name = step.key.rpartition("/")[2]
    prepared = context.remembered(name, {})
    if prepared.get("rounds") == len(context.state["rounds"]) and ancestor(context, prepared.get("head", ""), head):
        verify(context, name, prepared["head"], head)
        return lambda fresh: fresh.setdefault("facts", {}).pop(name, None)
    if journaled(context.state):
        session_journal(context.state)
    prompt, response = edit_files(context, name)
    for path in reissued(context, name).values():
        path.unlink()
    issue(prompt, edit_prompt(context, name, head)[0], context.state)
    response.unlink(missing_ok=True)
    return lambda fresh: fresh.setdefault("facts", {}).update({name: {"head": head, "rounds": len(fresh["rounds"])}})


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


EDIT_VARIANTS = {"launch": ("PromptPath",), "answer": ("ReportPath", "ReportLines")}
FACTS = {
    "task-branch": Fact(branch, {"start": ()}, observe=observe_start, evidence=evidence_start, history=True, first=True),
    "base-merged": Fact(merged_base, {"merge": ("BaseRef",), "rebase": ("BaseRef", "OldBase")}, observe=observe_base, evidence=observe_base, history=True,
                        first=True),
    "planned": Fact(planned, {"ask": ("ScopeAngles",), "wait": ("PlanQuestions", "PlanScope"), "answered": ("ScopeAngles",),
                              "plan": ("ScopeAngles", "PlanPrompt")}, action="plan"),
    "committed": Fact(commits, {"commit": (), "implement": (), "by-plan": ("ImplementPlan",)}, observe=observe_commits, evidence=observe_commits,
                      history=True),
    "clean": Fact(clean, {"commit": ()}, observe=observe_clean, history=True, first=True),
    "pushed": Fact(pushed, dict.fromkeys(("push", "pull", "rewritten"), ("TaskBranch",))),
    "change-open": Fact(opened, {"draft": ("DraftAction", "DescriptionFlags", "DescriptionChecks"), "stats": ("ChangeNumber", "DescriptionFlags")},
                       observe=observe_change, history=True, first=True),
    "issue-closed": Fact(observe=observe_closed, history=True, first=True),
    "workspace-retired": Fact(retired, {"cleanup": ("ChangeNumber", "TaskBranch", "MainClone")}, after="retire-workspace"),
    "simplified": Fact(edited("simplify"), EDIT_VARIANTS, action="answer", once=True),
    "self-checked": Fact(edited("self-check"), EDIT_VARIANTS, action="answer", once=True),
}
ACTIONS = {
    "plan": Action(note_plan, flags=(("question", {"action": "append", "default": []}),
                                     ("planned", {"default": "", "metavar": "SCOPE"}))),
    "retire-workspace": Action(apply=retire),
    "subagent": Action(subagent),
    "answer": Action(answer, flags=(("answer", {"action": "append", "default": [], "metavar": "N"}),)),
}
