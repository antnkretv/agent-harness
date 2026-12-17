from __future__ import annotations

from functools import cache
import hashlib
import json
from pathlib import Path
import re
import sys

import change_cost
import text_data
from ci_common import (READY_STATUS, agent_context, check_context, checks_state, forge, git, head_checks, moment, msg,
                       protected_status, threads_resolved)
from facts_change import ancestor, authorized, description_flags, draft_values, handed, mark_ready as marked_ready, merge_label
from pipeline_facts import EXECUTOR, Action, Fact, Outcome, act, end, wait
from pipeline_state import Blocked, Pending, base_manifest
from process_config import fallback
import manifest
from manifest import enabled, methodology, module_setting
import review_policy
import text_templates


def verdicts(pull) -> tuple[dict[str, dict], set[str], list[tuple[str, str, str]]]:
    import review_evidence
    entries = review_policy.passes()
    found: dict[str, dict] = {}
    returned: set[str] = set()
    events: list[tuple[str, str, str, str]] = []

    def owner(headline: str) -> str:
        return next((entry["id"] for entry in entries
                     if review_policy.mine(review_policy.Mark("", headline, ""), review_policy.marker(entry))), "")

    for item in reversed(forge.reviews(pull.number)):
        headline = review_policy.headline(item.body)
        name = owner(headline)
        if not name or review_policy.local(headline):
            continue
        if name in found:
            state = review_policy.verdict(item.state, headline)
            if state and review_evidence.review_author(item):
                events.append((item.created, name, state, item.sha))
                if state == "changes":
                    returned.add(item.sha)
            continue
        mark = review_evidence.review_mark(pull.number, item, headline, item.body)
        state = review_policy.verdict(mark.state, headline) if mark else ""
        if state:
            events.append((item.created, name, state, mark.sha))
            found[name] = {"state": state, "sha": mark.sha, "at": mark.created, "source": "remote",
                           "task": mark.task}
            if state == "changes":
                returned.add(mark.sha)
    login = forge.login()
    for note in forge.notes(pull.number):
        headline = review_policy.headline(note.body)
        name, sha = owner(headline), review_policy.head_of(note.body)
        state, task = review_policy.verdict("", headline), review_policy.task_of(note.body)
        if not (name and sha and state and note.author == login and review_policy.local(headline)):
            continue
        events.append((note.created, name, state, sha))
        if state == "changes":
            returned.add(sha)
        if moment(note.created) >= moment(found.get(name, {}).get("at", "")):
            found[name] = {"state": state, "sha": sha, "at": note.created, "source": "local",
                           "task": task, "direct": review_policy.directed(note.body)}
    events.sort(key=lambda item: moment(item[0]))
    return found, returned, [event[1:] for event in events]


def pending_passes(pull, current: dict, events: list[tuple[str, str, str]]) -> list[dict]:
    entries = review_policy.passes()
    approved = review_policy.covered(events)
    missing = {entry["id"] for entry in entries if entry["id"] not in current}
    files = (forge.change_files(pull.number) or []) if missing else []
    return [entry for entry in entries
            if entry["id"] not in approved and current.get(entry["id"], {}).get("state") != "approve"
            and not (entry["id"] in missing and review_policy.prose_only(entry, files))]


TERMS = ("review", "checks", "rounds", "merge", "plan", "worktree")


@cache
def task_default(base: str, key: str) -> str:
    try:
        project = base_manifest(base, "project/manifest.json")
    except Blocked:
        project = manifest.project()
    paths = enabled(project)
    if key == "merge":
        return "human"
    if key in ("plan", "worktree"):
        return "false"
    if key == "checks":
        return "local" if project and "ci/gates" not in paths else "ci"
    if key == "review":
        return "ci" if methodology("review.module") in paths else "local"
    return str(module_setting(project, "agents", key))


def task_terms(base: str, given: dict) -> dict:
    return {key: str(given.get(key) or task_default(base, key)) for key in TERMS}


def round_limit(context) -> int | None:
    rounds = context.state.get("entry", {}).get("rounds", "max")
    return None if rounds == "max" else int(rounds) + context.state.get("facts", {}).get("rounds_added", 0)


def limited(context, spent: int, extend: bool = False) -> str:
    limit = round_limit(context)
    if limit is None or spent < limit:
        return ""
    asked = context.remembered("limit_asked") == context.head
    if extend and asked and context.remembered("limit_heard"):
        context.keep(rounds_added=context.remembered("rounds_added", 0) + 1, limit_asked=None, limit_heard=None)
        return ""
    if not asked:
        context.keep(limit_asked=context.head, limit_heard=None)
    return msg("gate_round_limit", spent, limit)


def heard(state: dict) -> None:
    facts = state.get("facts", {})
    if facts.get("limit_asked"):
        facts["limit_heard"] = True


def unreviewed(context) -> bool:
    return round_limit(context) == 0


def history(context) -> tuple[dict, set[str], list[tuple[str, str, str]]]:
    return context.memo("review", lambda: verdicts(context.pull) if context.pull else ({}, set(), []))


def current(context) -> dict:
    return history(context)[0]


def pending(context) -> list[dict]:
    return context.memo("pending", lambda: pending_passes(context.pull, current(context), history(context)[2])
                        if context.pull and not unreviewed(context) else [])


def review_report(context, live) -> dict:
    if live is None:
        return {}
    found = current(context) if live else {}
    return {"ReviewVerdicts": ", ".join(f"{name}: {item['state']} ({item['source']}, {item['sha'][:9]})"
                                        for name, item in sorted(found.items())) or msg("value_no")}


def local_reason(last: dict) -> tuple[str, str]:
    key = last.get("reason") or "unavailable"
    return key, text_templates.local_round(methodology("tokens.localRound"), key)


def carried(head: str, current: dict) -> bool:
    import review_verdict
    states = forge.commit_results(head)
    return all(getattr(states.get(review_verdict.context(name)), "state", "") == "success" for name in current)


def carry(context) -> Outcome:
    state, head, found = context.state, context.head, current(context)
    answered = max((moment(item["at"]) for item in found.values() if item["sha"] == head), default=0)
    rounds = [item for item in state["rounds"] if item["head"] == head and moment(item["at"]) > answered]
    wait_minutes = fallback("waitMinutes")
    last = rounds[-1] if rounds else {}
    values = {"WaitMinutes": wait_minutes}
    if last.get("mode") == "remote" and context.clock() - moment(last["at"]) < wait_minutes * 60 \
            and not round_failure(context, head, moment(last["at"])):
        return wait("wait", values)
    if not rounds or last["mode"] == "remote" and len(rounds) <= fallback("retries"):
        return act("carry", values)
    return end("blocked", msg("gate_carry_failed", last.get("error") or local_reason(last)[1]))


def prepared(context, head: str, since: float = 0.0, passes: tuple = ()) -> str:
    from session_log import journaled, recorded_answer
    from task_workspace import Workspace

    plan = Workspace(context.data["path"]).review(context.data, head) / "round.json"
    data = json.loads(plan.read_text(encoding="utf-8")) if plan.is_file() else {}
    if (data.get("head_sha") != head or plan.stat().st_mtime < since
            or passes and sorted(item["id"] for item in data["passes"]) != sorted(passes)):
        return ""
    if not journaled(context.state):
        return str(plan.parent) if all(recorded_answer(context.state.get("answers", {}), item["response"]) for item in data["passes"]) else ""
    return str(plan.parent)


def requested(rounds: list[dict]) -> int:
    return sum(not item.get("carry") and (item["mode"] == "remote" or "passes" in item)
               and not (before and before["head"] == item["head"] and before["mode"] == "remote" and not before.get("carry"))
               for before, item in zip([{}, *rounds], rounds))


def uncollected(context, head: str) -> dict:
    from task_workspace import Workspace

    last = context.state["rounds"][-1] if context.state["rounds"] else {}
    if last.get("mode") != "local" or last.get("carry") or "passes" in last or last["head"] == head:
        return {}
    plan = Workspace(context.data["path"]).review(context.data, last["head"]) / "round.json"
    return {**last, "work": str(plan.parent)} if plan.is_file() else {}


FAILURE_GRACE = 300


def round_failure(context, head: str, since: float) -> str:
    label = forge.review_label("failed")
    if label not in context.pull.labels:
        return ""
    notes = [note for note in reversed(forge.notes(context.pull.number)) if (note.bot or note.member)
             and text_data.marked(note.body, "comment/review-guard").get("SHA") == head]
    fresh = [note for note in notes if moment(note.created) >= since]
    prefix = methodology("tokens.statusPrefix") + "/"
    failing = {} if fresh else {name: check for name, check in forge.commit_results(head).items()
                                if name.startswith(prefix) and check.state in ("failure", "error")}
    if not fresh and all(moment(check.at) < since for check in failing.values()) and context.clock() - since < FAILURE_GRACE:
        return ""
    reasons = [line[2:].strip() for line in text_data.unmarked((fresh or notes)[0].body).splitlines()
               if line.startswith("- ")] if notes else []
    reasons = reasons or [f"{name}: {check.description}" for name, check in failing.items()]
    return text_data.inert("; ".join(reason.removesuffix(".") for reason in reasons)) or label


def round_outcome(context) -> Outcome | None:
    import review_evidence
    state, pull, head, found, waiting = context.state, context.pull, context.head, current(context), pending(context)
    returned = history(context)[1]

    @cache
    def task() -> str:
        return review_evidence.task_context(pull.number)

    def fresh(verdict: dict) -> bool:
        known = verdict.get("task")
        return verdict["sha"] == head and (not known or known == hashlib.sha256(task().encode()).hexdigest())

    if not waiting:
        if not found or any(item["source"] != "remote" for item in found.values()) or carried(head, found):
            return None
        return carry(context)
    fixes = [entry["id"] for entry in waiting
             if found.get(entry["id"], {}).get("state") == "changes" and fresh(found[entry["id"]])]
    answered = max((moment(found[entry["id"]]["at"]) for entry in waiting
                    if found.get(entry["id"], {}).get("sha") == head), default=0)
    rounds = [item for item in state["rounds"] if item["head"] == head and moment(item["at"]) > answered]
    if (fixes or not rounds) and (refusal := limited(context, max(len(returned), requested(state["rounds"])))):
        return end("blocked", refusal)
    if fixes:
        return act("fix", {"ReviewPasses": ", ".join(fixes), "ChangeLink": pull.url})
    values = {"ReviewPasses": ", ".join(entry["id"] for entry in waiting)}
    if not rounds and (last := uncollected(context, head)):
        if not ancestor(context, last["head"], head):
            return end("blocked", msg("gate_round_uncollected", last["head"][:9]))
        return act("collect", {"ChangeNumber": pull.number, "LocalWork": last["work"]})
    if not rounds:
        return act("request", values)
    last = rounds[-1]
    wait_minutes = fallback("waitMinutes")
    values.update(WaitMinutes=wait_minutes, RoundReason=msg("gate_local_timeout", wait_minutes))
    failure = round_failure(context, head, moment(last["at"])) if last["mode"] == "remote" else ""
    if failure:
        values["RoundReason"] = failure
    elif last["mode"] == "remote" and context.clock() - moment(last["at"]) < wait_minutes * 60:
        return wait("wait", values)
    if last["mode"] == "remote" and sum(item["mode"] == "remote" for item in rounds) <= fallback("retries"):
        return act("retry", values)
    if work := prepared(context, head, moment(last["at"]), tuple(entry["id"] for entry in waiting)):
        return act("collect", {"ChangeNumber": pull.number, "LocalWork": work})
    path = context.session_file(f"{head[:9]}.context.md")
    path.write_text(task(), encoding="utf-8")
    key, why = local_reason(last)
    return act("local", {**values, "RoundReason": f"{why}: {failure}" if failure else why, "WorkTree": context.data["path"],
                         "ChangeNumber": pull.number, "LocalReasonKey": key, "LocalContext": path,
                         "PassFlags": " ".join("--pass " + entry["id"] for entry in waiting)})


def reviewed(context, stage: dict, step: dict):
    found = None if unreviewed(context) else round_outcome(context)
    if found is None and context.state.get("costed") != context.head:
        context.cost("costed", context.head, lambda: change_cost.publish(context.pull.number, context.state))
    return found


def round_result(context) -> None:
    if unreviewed(context):
        return
    try:
        done = list(current(context).values()) if context.pull and context.pull.state == "open" else []
        head = max(done, key=lambda item: moment(item["at"]))["sha"] if done else ""
        verdict = "changes" if any(item["sha"] == head and item["state"] == "changes" for item in done) \
            else "" if not done or pending(context) else "approve"
    except forge.ForgeError as error:
        print(msg("gate_cost_unwritten", error), file=sys.stderr)
        return
    if verdict and context.state.get("resulted") != [head, verdict]:
        context.cost("resulted", [head, verdict],
                     lambda: change_cost.round_result(context.pull.number, context.state, head, verdict))


def judged(pipeline, request: bool = False) -> str:
    import review_evidence
    import review_verdict

    if pipeline.args.command != 'check-ready':
        pipeline.require_clean()
    change = pipeline.change()
    if pipeline.args.command != 'check-ready' and change.head_sha != git('rev-parse', 'HEAD', cwd=pipeline.runtime.path):
        raise Blocked(msg('runtime_the_checkout_differs_from_the_pr_head'))
    files = forge.change_files(change.number)
    if files is None:
        raise Blocked(msg('runtime_changed_files_are_unavailable'))
    login = pipeline.args.reviewer or (forge.login() if forge.in_ci() else '')
    if not login:
        raise Blocked(msg('runtime_review_verification_requires_reviewer_with_the_protected_publishe'))
    task = review_evidence.task_hash(change.number)
    policy = review_evidence.policy_hash(change.base_sha)
    marks = []
    for item in reversed(forge.reviews(change.number)):
        mark = review_evidence.review_mark(change.number, item, review_policy.headline(item.body), item.body) if item.author == login else None
        if mark:
            marks.append(mark)
    marks.reverse()
    routes = review_policy.route(marks, list(files), change.head_sha, change.base_sha, policy, task)
    if not routes:
        raise Blocked(msg('runtime_no_mandatory_review_passes_configured'))
    states = forge.commit_results(change.head_sha)
    missing = [route for route in routes if route.outcome not in ('approved', 'not-applicable')]
    if not missing:
        snapshot = {'head': change.head_sha, 'base': change.base_sha, 'policy': policy, 'task': task}
        settled = True
        for route in routes:
            check = states.get(review_verdict.context(route.name))
            if not check or check.state == 'pending':
                settled = False
            elif check.state != 'success' or getattr(check, 'author', '') != login or (not review_evidence.trusted_status(change.number, check, snapshot, route.name, marks)):
                raise Blocked(msg('runtime_missing_successful_trusted_review_check') + route.name)
        if settled:
            return 'approved'
    else:
        current_marks = [mark for mark in marks if mark.sha == change.head_sha and mark.base == change.base_sha and (mark.policy == policy) and (mark.task == task)]
        if any((review_policy.counts(current_marks, review_policy.marker(entry), change.head_sha, change.base_sha, policy, task)[1] == review_policy.BLOCK for entry in review_policy.passes())):
            return 'changes'
        if any((route.outcome == 'budget-exhausted' for route in missing)):
            raise Blocked(msg('runtime_review_budget_exhausted_without_a_current_approval'))
    waiting = {'head': change.head_sha, 'base': change.base_sha, 'policy': policy, 'task': task}
    if request and pipeline.state.get('review-request') != waiting:
        forge.request_review(change.number)
        pipeline.state['review-request'] = waiting
        pipeline.save()
    raise Pending(msg('runtime_mandatory_review_results_are_pending_resume_after_the_trusted_rev'))


def request_round(context, step, args, head: str = ""):
    pull = context.pull
    if pull is None:
        draft = next(((stage, item) for stage, item in context.steps if "change-open" in item.get("done", [])))
        raise RuntimeError(context.answer(*draft, act("draft", draft_values(context))).text)
    last = next((item for item in reversed(context.state["rounds"]) if item["head"] == head), {})
    waiting = pending(context)
    left = uncollected(context, head) if waiting else {}
    found = current(context)
    answered = max((moment(found[entry["id"]]["at"]) for entry in waiting if found.get(entry["id"], {}).get("sha") == head), default=0)
    opened = any(item["head"] == head and moment(item["at"]) > answered for item in context.state["rounds"])
    if waiting and not opened and not left \
            and (refusal := limited(context, max(len(history(context)[1]), requested(context.state["rounds"])), extend=True)):
        raise RuntimeError(refusal)
    if left and not ancestor(context, left["head"], head):
        raise RuntimeError(msg("gate_round_uncollected", left["head"][:9]))
    if work := left.get("work") or last.get("mode") == "local" and "passes" not in last and prepared(context, head, moment(last["at"])):
        review = next(((stage, item) for stage, item in context.steps if "reviewed" in item.get("done", [])))
        raise RuntimeError(context.answer(*review, act("collect", {"ChangeNumber": pull.number, "LocalWork": work})).text)
    local = args.local or ("direct" if context.state.get("entry", {}).get("review") == "local" and waiting else "")
    if local:
        text_templates.choice("LocalReason", local)
    entry = {"head": head, "at": context.now(), "mode": "local", "reason": local, **({} if waiting else {"carry": True})}
    if not local:
        try:
            forge.request_review(pull.number)
            entry.update(mode="remote", reason="")
        except forge.ForgeUnsettled as error:
            entry.update(mode="remote", reason="unavailable", error=str(error))
        except (forge.ForgeError, RuntimeError, OSError) as error:
            entry.update(reason="unavailable", error=str(error))
    return lambda fresh: fresh["rounds"].append(entry)


def verified(context, stage: dict, step: dict):
    checks = context.state["entry"]["checks"]
    if checks != "ci":
        return EXECUTOR if checks == "local" else None
    check = head_checks(context.head).get(check_context())
    state = getattr(check, "state", "")
    if state == "success" and getattr(check, "kind", "") == "job":
        return EXECUTOR
    values = {"ChangeNumber": context.pull.number, "CheckName": check_context(), "CheckUrl": getattr(check, "url", "")}
    if state == "pending" and getattr(check, "queued", False):
        queued, run = context.remembered("check_queued", {}), {"head": context.head, "url": check.url}
        if {key: queued.get(key) for key in run} != run:
            context.keep(check_queued={**run, "since": context.now()})
        elif (seconds := context.clock() - moment(queued["since"])) >= fallback("waitMinutes") * 60:
            return end("blocked", msg("gate_check_queued", check_context(), round(seconds / 60)))
        return wait("wait", values)
    if state == "pending":
        return wait("wait", values)
    if state in ("", "skipped", "success"):
        return wait("missing", values)
    failed = failures(context.head)
    if failed and context.pull.base_sha and failed <= failures(context.pull.base_sha):
        return end("blocked", msg("gate_check_base_red", check_context(), ", ".join(sorted(failed)), context.pull.base_sha[:12]))
    return act("fix", values)


GATE_FAILED = re.compile(r"\b(?:FAIL|ERR ) (.+?) \(\d+ s\)")


def failures(sha: str) -> set[str]:
    found = set()
    for name, check in head_checks(sha).items():
        if check.kind != "job" or check.state != "failure":
            continue
        try:
            log = forge.job_log(check.url)
        except (forge.ForgeError, RuntimeError):
            log = ""
        found |= {f"{name}: {gate}" for gate in GATE_FAILED.findall(log)} or {name}
    return found


def ready(context, stage: dict, step: dict):
    if context.state.get("readied") == context.pull.number:
        return None
    values = {"ChangeNumber": context.pull.number}
    if text_data.marked(context.pull.body or "", "change/description").get("SHA") != context.head:
        return act("describe", {**values, "DescriptionFlags": description_flags(context, context.pull.number)})
    skipped = unreviewed(context)
    if not skipped and all(item["source"] == "remote" for item in current(context).values()):
        return act("ready", values)
    if skipped or context.state.get("entry", {}).get("review") == "local" and all(
            item.get("direct") for item in current(context).values() if item["source"] == "local"):
        return act("unreviewed" if skipped else "local", values)
    return None


def observe_ready(pipeline) -> dict:
    pipeline.readiness.ready_inputs()
    change = pipeline.change()
    return {'change': change.number, 'head': change.head_sha, 'base': change.base_sha}


def confirmed(pull, head: str, local: bool, ci: bool, jobs_off: bool) -> None:
    if pull.head_sha != head:
        raise RuntimeError(msg("gate_owned_stale"))
    if not threads_resolved(pull.number):
        raise RuntimeError(msg("runtime_review_threads_are_unreadable_or_unresolved"))
    checks = head_checks(head)
    check = checks.get(check_context())
    if ci and getattr(check, "state", "") != "success":
        raise RuntimeError(msg("runtime_missing_or_unsuccessful_required_check") + check_context())
    if ci and getattr(check, "kind", "") != "job":
        raise RuntimeError(msg("runtime_required_ci_job_is_missing_a_same_name_status_is_insufficient") + check_context())
    jobs = {name for name, found in checks.items() if getattr(found, "kind", "") == "job"} if jobs_off else set()
    if checks_state(checks, lambda name: name == agent_context() or name in jobs or local and protected_status(name)):
        raise RuntimeError(msg("runtime_a_pr_check_is_pending_or_failed"))
    ready = checks.get(READY_STATUS)
    if not local and (getattr(ready, "state", "") != "success" or getattr(ready, "kind", "") != "status"):
        raise RuntimeError(msg("runtime_current_protected_process_readiness_does_not_match_the_review_rou"))


def owned_ready(context, head: str) -> None:
    entry = context.state["entry"]
    checks = entry["checks"]
    confirmed(context.pull, head, entry["review"] == "local" or unreviewed(context), checks == "ci", checks != "ci")


def mark_ready(context, step, args, head: str = ""):
    owned_ready(context, head)
    marked_ready(context.pull.number, head)
    return readied(context.pull.number)


def readied(number: int):
    return lambda state: state.update(readied=number)


def ready_journal(pipeline, step: dict) -> None:
    from pipeline_next import update

    pipeline.readiness.ready_inputs()
    before = pipeline.snapshot()
    pipeline.readiness.ready()
    if pipeline.snapshot() != before:
        raise Blocked(msg('runtime_head_base_changed_while_marking_ready'))
    update(Path(pipeline.runtime.path), readied(pipeline.change().number))


def handoff(context, step, args, head: str = ""):
    owned_ready(context, head)
    forge.add_label(context.pull.number, merge_label(context))
    return lambda fresh: fresh["acks"].update({"handoff": {"head": head}})


def observe_authorized(pipeline) -> dict:
    pipeline.readiness.ready_inputs()
    change = pipeline.change()
    if change.state != 'open':
        raise Blocked(msg('runtime_before_merge_requires_the_current_open_ready_pr'))
    return {'change': change.number, 'head': change.head_sha, 'base': change.base_sha}


def settled(context):
    if not (context.path and not context.dirty and context.committed and context.pull):
        return None
    if context.pull.state == "closed":
        return end("done", msg("gate_outcome_closed"), head="")
    return context.pull.state == "merged"


def observe_merged(pipeline) -> dict:
    change = pipeline.change()
    if change.state != 'merged':
        raise Blocked(msg('runtime_merge_requires_a_separate_human_authorization_and_an_observed_mer'))
    return {'change': change.number, 'state': 'merged', 'head': change.head_sha}


FACTS = {
    "reviewed": Fact(reviewed, {
        "request": ("ReviewPasses",), "retry": ("ReviewPasses", "WaitMinutes", "RoundReason"), "carry": ("WaitMinutes",),
        "wait": ("WaitMinutes",), "fix": ("ReviewPasses", "ChangeLink"),
        "local": ("ReviewPasses", "WaitMinutes", "RoundReason", "WorkTree", "ChangeNumber", "LocalReasonKey", "LocalContext",
                  "PassFlags"),
        "collect": ("ChangeNumber", "LocalWork")}, report=review_report),
    "ci-green": Fact(verified, dict.fromkeys(("fix", "wait", "missing"), (
        "ChangeNumber", "CheckName", "CheckUrl")), delegates=True),
    "ready": Fact(ready, {**dict.fromkeys(("ready", "unreviewed", "local"), ("ChangeNumber",)),
                          "describe": ("ChangeNumber", "DescriptionFlags")}, observe=observe_ready,
                  then="mark-ready"),
    "merge-authorized": Fact(authorized, handed, observe=observe_authorized, history=True),
}
ACTIONS = {
    "review-round": Action(request_round, owned=False, flags=(("local", {"default": "", "metavar": "KEY"}),)),
    "mark-ready": Action(mark_ready, apply=ready_journal),
    "handoff": Action(handoff),
}
