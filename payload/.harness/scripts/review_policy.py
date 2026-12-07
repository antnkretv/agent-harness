from __future__ import annotations
import json
import re
from dataclasses import dataclass
from ci_common import MACHINE_TEXT_PREFIXES, harness_file, methodology, msg, title, warn
from review_inputs import prose_suffixes
from text_data import marked
import text_templates

MARKUP = re.compile(r"^[#*_> \t]+")

BLOCK = "changes"
OK = "approved"

CHANGES = re.compile(rf"\b{re.escape(methodology('tokens.verdicts.changes'))}\b[.\s]*$")
APPROVE = re.compile(rf"\b{re.escape(methodology('tokens.verdicts.approve'))}\b[.\s]*$")

# По этой метке внешний опрос телеметрии агентов находит круги у предела бюджета.
BUDGET_MARK = "review-budget-record"
RECORD_VERSION = 1


@dataclass(frozen=True)
class Mark:
    state: str
    headline: str
    sha: str
    body: str = ""
    created: str = ""
    base: str = ""
    policy: str = ""
    task: str = ""


@dataclass(frozen=True)
class Route:
    name: str
    run: bool
    why: str
    stalled: str
    outcome: str = "pending"
    since: str = ""


def review_prompt(name: str) -> str:
    return f"{text_templates.PROMPTS}review/{name}.md"


def passes() -> list[dict]:
    return [{**entry, "prompt": review_prompt(entry["id"])} for entry in methodology("review.passes")]


def marker(entry: dict) -> str:
    return methodology("tokens.passMarkers")[entry["id"]]


PHRASES = review_prompt("phrases")


def round_paths() -> set[str]:
    review = methodology("review")
    found = {review["doc"], review_prompt("common"), review["fallback"]["doc"], review_prompt("local"),
             review["fallback"]["script"], PHRASES}
    for entry in passes():
        found.add(entry["prompt"])
    return {path.partition("#")[0] for path in found}


def absent() -> set[str]:
    try:
        with open(harness_file("state/absent.json"), encoding="utf-8") as handle:
            return set(json.load(handle))
    except (OSError, ValueError):
        return set()


def not_prose() -> set[str]:
    prose = methodology("review.prose")
    shared = set(MACHINE_TEXT_PREFIXES)
    return (shared - set(prose.get("machineTextExcept", []))) | round_paths() | set(prose.get("except", []))


def prose_only(entry: dict, changed: list[str]) -> bool:
    if "prose" not in entry or not changed:
        return False
    skipped = tuple((set(entry["prose"].get("except", [])) - absent()) | not_prose())
    named = set(methodology("review.prose").get("also", []))
    # По расширению, а не по области карты: иначе проход снялся бы на правке своего диспетчера.
    return all(path in named or (path.endswith(prose_suffixes()) and not path.startswith(skipped))
               for path in changed)


def icon(state: str) -> str:
    return msg("verdict_icon_approve") if state == "approve" else msg("verdict_icon_changes")


def headline(body: str) -> str:
    data = marked(body or "", "review/verdict")
    if not data:
        return ""
    mark = methodology("tokens.localRound")
    # Ключ local_review_mode ставит метку локального круга первой.
    mode = f"{mark}: " if data.get("ReviewMode", "").startswith(mark) else ""
    return f"{data.get('ReviewType', '')}. {mode}{data.get('ReviewVerdict', '')}."


def note_headline(body: str) -> str:
    return headline(body) or (body or "").split("\n", 1)[0].rstrip("\r")


def head_of(body: str) -> str:
    return (marked(body or "", "review/verdict") or {}).get("SHA", "")


def task_of(body: str) -> str:
    return (marked(body or "", "review/verdict") or {}).get("Task", "")


def directed(body: str) -> bool:
    return (marked(body or "", "review/verdict") or {}).get("LocalReasonKey") == "direct"


def held(state: str, headline: str) -> bool:
    return state == BLOCK or bool(CHANGES.search(headline))


def local(headline: str) -> bool:
    return methodology("tokens.localRound") in headline


def settled(state: str, headline: str) -> bool:
    return state == OK or bool(APPROVE.search(headline))


def verdict(state: str, headline: str) -> str:
    return "approve" if settled(state, headline) else "changes" if held(state, headline) else ""


def mine(mark: Mark, marker: str) -> bool:
    return MARKUP.sub("", mark.headline).startswith(marker)


def counts(marks: list[Mark], marker: str, head: str, base: str = "", policy: str = "", task: str = "") -> tuple[int, str, int, str]:
    spent, last, streak, since = 0, "", 0, ""
    for mark in marks:
        if not mine(mark, marker):
            continue
        current = bool(head and mark.sha == head and (not base or mark.base == base)
                       and (not policy or mark.policy == policy) and (not task or mark.task == task))
        if current:
            spent += 1
        if held(mark.state, mark.headline):
            last = BLOCK
            streak += 1
            if streak == 1:
                since = mark.sha
        elif settled(mark.state, mark.headline) and not local(mark.headline) and mark.sha:
            streak, since = 0, ""
            last = OK
        elif current:
            last = mark.state
    return spent, last, streak, since


def covered(events: list[tuple[str, str, str]]) -> dict[str, str]:
    names = [entry["id"] for entry in passes()]
    latest: dict[str, str] = {}
    since, fresh = "", set()
    for name, state, sha in events:
        if name not in names:
            continue
        if state == "approve":
            latest[name] = sha
            fresh.add(name)
        else:
            latest.pop(name, None)
        if not since and len(latest) == len(names):
            since, fresh = sha, set()
    return {name: sha if name in fresh else since for name, sha in latest.items()} if since else {}


def route(marks: list[Mark], changed: list[str], head: str, base: str = "", policy: str = "",
          task: str = "") -> list[Route]:
    stall = methodology("review.limits.stallRounds")
    found = []
    for entry in passes():
        name = entry["id"]
        spent, last, streak, since = counts(marks, marker(entry), head, base, policy, task)
        budget = entry["budget"]

        within = spent < budget
        run, why = within, msg("plan_budget_spent")
        outcome = "pending" if run else "budget-exhausted"
        if last == OK:
            run, why, outcome = False, msg("plan_already_approved"), "approved"
        if run and last != BLOCK and prose_only(entry, changed):
            run, why, outcome = False, msg("plan_prose_only"), "not-applicable"

        print(msg("plan_counts", name, spent, budget, last or msg("value_no"), streak))
        if run or (not within and last != OK):
            limit = spent + (1 if run else 0) >= budget
            print(f"{BUDGET_MARK} {json.dumps({'v': RECORD_VERSION, 'pass': name, 'at_limit': limit})}")

        stalled = ""
        if stall and streak >= stall and since:
            values = {"ReviewTitle": title("pass", name), "SHA": since, "StallRounds": streak,
                      "StallLimit": stall}
            stalled = (text_templates.render("comment/review-stalled", values) + "\n\n"
                       + text_templates.mark("comment/review-stalled", {"ReviewTitle": values["ReviewTitle"],
                                                                        "SHA": values["SHA"]}))
            warn("plan_stalled_note", name, streak, stall)
        found.append(Route(name, run, "" if run else why, stalled, outcome, since))
    return found
