from __future__ import annotations

from ci_common import check_context, ci_checked, forge, head_checks, moment, msg
from pipeline_facts import checks, observes
from pipeline_next import Step, unreviewed
from pipeline_state import MERGE_FACTS, Blocked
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
                     if review_policy.mine(review_policy.Mark("", headline, ""), entry.get("marker", ""))), "")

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
    import post_approval

    entries = review_policy.passes()
    approved = review_policy.covered(events)
    missing = {entry["id"] for entry in entries if entry["id"] not in current}
    files = (forge.change_files(pull.number) or []) if missing else []
    return [entry for entry in entries
            if entry["id"] in approved and post_approval.stale(approved[entry["id"]], pull.head_sha, pull.fetch_ref,
                                                                     pull.base)
            or entry["id"] not in approved and current.get(entry["id"], {}).get("state") != "approve"
            and not (entry["id"] in missing and review_policy.prose_only(entry, files))]


@checks("ready-pr")
def ready(context, step: dict):
    if not context.pull.draft:
        return None
    skipped = unreviewed(context.state)
    if not skipped and all(item["source"] == "remote" for item in context.current.values()):
        return context.step(step, text_templates.prompt("session/ready",
                                                        context.values(step, ChangeNumber=context.pull.number)))
    if skipped or context.state.get("entry", {}).get("review") == "local" and all(
            item.get("direct") for item in context.current.values() if item["source"] == "local"):
        values = context.values(step, ChangeNumber=context.pull.number)
        text = (text_templates.prompt("session/ready-unreviewed", values) if skipped
                else text_templates.prompt("session/ready-local", values))
        return Step("ready-local", text, head=context.head)
    return None


@observes("ready-pr", act=True)
def observe_ready(pipeline) -> dict:
    pipeline.readiness.ready_inputs()
    change = pipeline.change()
    if change.draft:
        raise Blocked(msg('runtime_the_pr_is_still_draft'))
    return {'change': change.number, 'head': change.head_sha, 'base': change.base_sha}


@checks("verified-head")
def verified(context, step: dict):
    if not ci_checked():
        return context.by_actor(step)
    check = head_checks(context.head).get(check_context())
    state = getattr(check, "state", "")
    if state == "success" and getattr(check, "kind", "") == "job":
        return context.by_actor(step)
    import post_approval

    policy = post_approval.policy()
    values = context.values(step, ChangeNumber=context.pull.number, CheckName=check_context(),
                            CheckUrl=getattr(check, "url", ""), FixLines=policy.get("lines", 0),
                            FixDoc=policy.get("doc", ""))
    if state == "pending":
        return Step("gates-wait", text_templates.prompt("session/gates-wait", values), head=context.head,
                    counted=False)
    if state in ("", "skipped", "success"):
        return Step("gates-missing", text_templates.prompt("session/gates-missing", values), head=context.head)
    return context.step(step, text_templates.prompt("session/gates-fix", values))


@observes("merge-authorization", history=True)
def observe_authorized(pipeline) -> dict:
    pipeline.readiness.ready_inputs()
    change = pipeline.change()
    if change.state != 'open' or change.draft:
        raise Blocked(msg('runtime_before_merge_requires_the_current_open_ready_pr'))
    return {'change': change.number, 'head': change.head_sha, 'base': change.base_sha}


@checks("merged")
def merged(context, step: dict):
    return None if context.pull.state == "merged" else context.by_actor(step)


@observes(*sorted(MERGE_FACTS), history=True)
def observe_merged(pipeline) -> dict:
    change = pipeline.change()
    if change.state != 'merged':
        raise Blocked(msg('runtime_merge_requires_a_separate_human_authorization_and_an_observed_mer'))
    return {'change': change.number, 'state': 'merged', 'head': change.head_sha}
