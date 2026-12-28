"""Gates of issue-dev: which reports they reject on the way of a task, runs of test_run.py show the ones they take."""

import hashlib
import json

import pytest

from tests.workflows.issue_dev.conftest import CHANGES, DONE, ISSUE, MESSAGE, PLAN_REVIEWERS, REQUIREMENT, REVIEWERS

RUN = ("run", "issue-dev", "--issue", "7")
CODE = ("plan", "implement", "simplify")
SORT = {"quote": "Sort the notes", "kind": "missed", "requirement": 2}
SORTED = {"text": "Notes are sorted", "quote": "Sort the notes"}


# Одна задача с ответом человека: по каждому гейту требований - отказ, затем принятый отчет.
@pytest.mark.parametrize("before, step, gate, word, fields", [
    ((), "plan", "issue-dev/requirements-traced", "diary", {"requirements": [{**REQUIREMENT, "quote": "Keep a diary"}]}),
    ((), "plan", "issue-dev/requirements-covered", "Notes", {"context": []}),
    ((), "plan", "issue-dev/requirements-covered", "file", {"requirements": [{**REQUIREMENT, "quote": "Keep notes in a"}]}),
    ((), "plan", "issue-dev/requirements-covered", "requirement", {"requirements": [], "context": ["Notes", "Keep notes in a file"]}),
    ((), "plan", "issue-dev.plan/plan-reviewed", "plan", {"plan": " "}),
    ((), "plan", "issue-dev.plan/plan-reviewed", "complexity", {"review": dict.fromkeys(PLAN_REVIEWERS[:-1], "нет")}),
    (("plan",), "implement", "issue-dev/requirements-reported", "1", {"requirements": []}),
    (("plan",), "implement", "issue-dev/requirements-reported", "1", {"requirements": [{**DONE, "evidence": []}]}),
    (CODE, "brief", "issue-dev.accept/criteria-listed", "Notes are kept", {"criteria": []}),
], ids=["foreign quote", "line without a place", "part of a line", "no requirements", "no plan", "silent reviewer", "no status", "no evidence", "no check"])
def test_requirements_are_kept_from_the_task_to_the_acceptance(issue, before, step, gate, word, fields):
    issue.tell(*RUN, "--accept", "change")
    if before:
        issue.work(*before)
    issue.refused(step, gate, word, **fields)
    issue.work(step)


def test_mark_of_an_acceptance_does_not_replace_the_quote_of_a_human(issue):
    issue.tell(*RUN, "--accept", "all")
    issue.work("plan", "brief")
    issue.tell("accept", "--changes", "Sort the notes")
    new = {"id": 2, "text": "Notes are sorted", "status": "open", "source": "acceptance"}
    remark = [{"quote": "Sort the notes", "kind": "missed", "requirement": 2}]
    issue.refused("plan", "issue-dev/requirements-traced", "Print them", requirements=[REQUIREMENT, {**new, "quote": "Print them"}], findings=remark)
    issue.work("plan", requirements=[REQUIREMENT, {**new, "quote": "Sort the notes"}], findings=remark)


# С областью, которой нет, требование пропало бы из всех следующих заданий.
@pytest.mark.parametrize("steps, code", [([], 2), (["implement.nope"], 2), (["implement.implement"], 0)])
def test_requirement_names_steps_of_the_workflow(issue, steps, code):
    issue.tell(*RUN)
    issue.work("plan", code=code, requirements=[{**REQUIREMENT, "steps": steps}])
    assert ("requirements.0.steps" in issue.said.err and "implement.implement" in issue.said.err) == bool(code)


def test_line_of_the_task_may_be_split_between_requirements(issue):
    issue.tell(*RUN)
    issue.work("plan", requirements=[{**REQUIREMENT, "quote": "Keep notes"}, {**REQUIREMENT, "id": 2, "quote": "in a file"}])
    assert issue.went("implement")


def test_quote_may_end_in_the_middle_of_the_next_line(issue):
    issue.reply("tracker.fake", "get-issue", {"status": "success", "data": {**ISSUE, "body": "- [ ] Keep notes. Sort them by\n  date. Print them."}})
    quotes = ("Keep notes.", "Sort them by date.", "Print them.")
    issue.tell(*RUN)
    issue.work("plan", requirements=[{**REQUIREMENT, "id": number, "quote": quote} for number, quote in enumerate(quotes, 1)])
    assert issue.went("implement")


def test_second_remark_in_a_line_is_not_lost(issue):
    issue.tell(*RUN, "--accept", "change")
    issue.work(*CODE, "brief")
    issue.tell("accept", "--changes", "Sort the notes. Name the file")
    issue.refused("revise", "issue-dev/feedback-resolved", "Name the file")


@pytest.mark.parametrize("gate, word, fields", [
    ("issue-dev/feedback-resolved", "Sort the notes", {"findings": []}),
    ("issue-dev/feedback-resolved", "missed", {"findings": [SORT]}),
    ("issue-dev/feedback-resolved", "question", {"findings": [{**SORT, "kind": "question"}]}),
    ("issue-dev/feedback-resolved", "outside", {"findings": [{**SORT, "kind": "outside"}]}),
    ("issue-dev/requirements-traced", "Print", {"added": [{**SORTED, "quote": "Print the notes"}]}),
], ids=["no answer", "no new requirement", "question", "outside", "foreign quote"])
def test_remark_of_a_human_is_answered_by_its_kind(issue, gate, word, fields):
    issue.tell(*RUN, "--accept", "change")
    issue.work(*CODE, "brief")
    issue.tell("accept", "--changes", "Sort the notes")
    issue.refused("revise", gate, word, **fields)
    issue.work("revise", findings=[SORT], added=[SORTED])
    issue.refused("brief", "issue-dev.accept/criteria-listed", "Notes are sorted")


# Требование из прошлого ответа гейты следующих заходов с новым ответом не сверяют.
def test_requirement_from_an_earlier_remark_stays(issue):
    issue.tell(*RUN, "--accept", "all")
    issue.work("plan", "brief")
    issue.tell("accept", "--changes", "Sort the notes")
    both = [REQUIREMENT, {**REQUIREMENT, "id": 2, "text": "Notes are sorted", "quote": "Sort the notes"}]
    issue.work("plan", requirements=both, findings=[SORT])
    checks = [{"requirement": number, "check": "Open the file"} for number in (1, 2)]
    issue.work("brief", criteria=checks)
    issue.tell("accept", "--changes", "Name the file")
    issue.work("plan", requirements=both, findings=[{"quote": "Name the file", "kind": "defect", "requirement": 1}])
    issue.work("brief", criteria=checks)
    assert issue.waited() == ["plan-accept.reply"] * 3


def test_conflict_is_quoted_from_rules_of_the_changed_files(issue):
    text = "Notes live in a file.\nNames are short.\n"
    rules = {"notes": "**/*.py", "pages": "**/*.html"}
    for name in rules:
        issue.write(f"rules/{name}.md", text)
    issue.write(".ah/registry.yaml", json.dumps({"schema": 2, "rules": [
        {"id": name, "path": f"rules/{name}.md", "paths": [mask], "hash": hashlib.sha256(text.encode()).hexdigest()}
        for name, mask in rules.items()]}))
    issue.commit("rules")
    issue.git("branch", "-f", "main")
    issue.write("notes.py", "NOTES = []\n")
    issue.write("rules/notes.md", "Notes live in memory.\n")
    issue.tell(*RUN)
    issue.work("plan")

    def conflict(path, quote):
        side = {"path": "contract:issue-dev.implement/implement", "quote": "Написать код по требованиям"}
        return [{"rule": {"path": path, "quote": quote}, "other": side}]

    issue.refused("implement", "issue-dev/conflicts-traced", "memory", conflicts=conflict("rules/notes.md", "Notes live in memory."))
    issue.refused("implement", "issue-dev/conflicts-traced", "rules/pages.md", conflicts=conflict("rules/pages.md", "Names are short."))
    issue.work("implement", conflicts=conflict("rules/notes.md", "Notes live in a file. Names are short."))


FIXED = {"id": "1", "resolution": "fixed", "evidence": [{"kind": "file", "path": "notes.py"}]}


@pytest.mark.parametrize("answer", [
    {"id": "1", "resolution": "rejected", "reason": " "}, FIXED, {**FIXED, "evidence": DONE["evidence"]},
], ids=["no reason", "file outside the diff", "no file"])
def test_finding_of_the_review_is_fixed_in_the_diff_or_rejected_with_a_reason(issue, answer):
    issue.tell(*RUN)
    issue.work(*CODE, "round", **CHANGES)
    issue.refused("fix", "issue-dev.fix/findings-resolved", "Notes are lost", findings=[answer])
    issue.write("notes.py", "NOTES = []\n")
    issue.work("fix", findings=[FIXED])
    assert issue.went("fix", "round") == ["round", "fix", "round"]


# Без находок правка была бы пустой, а новый круг пошел бы на той же голове.
def test_request_for_changes_names_them(issue):
    issue.tell(*RUN)
    issue.work(*CODE)
    issue.refused("round", "issue-dev.review/changes-named", "findings", **{**CHANGES, "findings": []})
    issue.work("round", **CHANGES)
    assert issue.went("round", "fix") == ["round", "fix"]


def test_reviewer_without_a_verdict_has_not_approved(issue):
    issue.tell(*RUN)
    issue.work(*CODE, "round", verdicts=dict.fromkeys(REVIEWERS[1:], "approve"))
    [failed] = issue.data("engine/stage.failed")
    assert failed["step"] == "verdict" and REVIEWERS[0] in failed["reason"]


def test_review_that_did_not_happen_stops_the_run(issue):
    issue.tell(*RUN)
    issue.work(*CODE)
    issue.work("round", code=3, verdict="blocked", verdicts=CHANGES["verdicts"], body="No access to the code")
    [blocked] = issue.data("engine/run.blocked")
    assert blocked["cause"] == "error" and "No access to the code" in blocked["reason"]


@pytest.mark.parametrize("requirements", [[], [{**DONE, "status": "partial"}], [{**DONE, "evidence": []}]],
                         ids=["not told", "partial", "no evidence"])
def test_open_requirement_does_not_reach_the_change(issue, requirements):
    issue.tell(*RUN, "--skip", "review")
    issue.work(*CODE)
    issue.refused("verify", "issue-dev.verify/definition-of-done", "Notes are kept", requirements=requirements)
    issue.tell("requirement", "drop", "1", "--reason", "not needed")
    issue.work("verify", requirements=[])
    assert issue.went("ready")


# Команда читает адрес стенда и падает, пока файла нет.
@pytest.mark.parametrize("args, word", [((), "https://own.x"), (("-e", "demo"), "https://feature-7-notes.demo.x")], ids=["own", "of the task"])
def test_command_kind_runs_against_its_stand(issue_stand, args, word):
    run = "python3 -c \"import os, sys; sys.exit(0 if os.path.exists('done.txt') else os.environ['AH_URL'])\""
    issue_stand.settle(
        environments={name: {"use": "web", "modes": ["change"], "url": f"https://{name}.x"} for name in ("demo", "own")},
        workflows={"issue-dev": {"settings": {"tests": {"e2e": {"run": run, "format": "exit-code", "env": "own"}, "slow": {"run": "false", "format": "exit-code"}}}}})
    issue_stand.reply("environments", "deploy", {"data": {"url": "https://feature-7-notes.demo.x"}})
    issue_stand.tell(*RUN, "--skip", "review", "--tests", "e2e", *args)
    issue_stand.work(*CODE)
    issue_stand.refused("verify", "issue-dev.verify/tests-passed", word)
    issue_stand.done()
    issue_stand.work("verify")


def test_verify_on_its_own_takes_the_address_of_the_named_stand(issue_stand):
    issue_stand.settle(
        environments={name: {"use": "web", "modes": ["change"], "url": f"https://{name}.x"} for name in ("demo", "own")},
        workflows={"issue-dev": {"settings": {"tests": {"e2e": {
            "run": "python3 -c \"import os, sys; sys.exit(os.environ['AH_URL'])\"", "format": "exit-code", "env": "own"}}}}})
    issue_stand.tell(*RUN, "--skip", "review", "-e", "demo")
    issue_stand.work(*CODE, "verify", "brief")
    issue_stand.tell("accept")
    issue_stand.work("ready")
    issue_stand.change(state="merged")
    issue_stand.tell("next")
    verify = ("run", "issue-dev", "--stage", "verify", "--tests", "e2e", "--environment", "own")
    issue_stand.tell(*verify)
    issue_stand.refused("verify", "issue-dev.verify/tests-passed", "https://own.x")
    issue_stand.tell(*verify, "--task", "Notes\n\nKeep notes in a file", "--address", "https://branch-7.own.x")
    issue_stand.refused("verify", "issue-dev.verify/tests-passed", "https://branch-7.own.x")


def test_scenarios_of_a_kind_all_have_results(issue):
    for name in ("login", "logout"):
        issue.write(f"scenarios/{name}.yaml", json.dumps({"name": name, "steps": ["Open"], "expected": "Shown"}))
    issue.settle(workflows={"issue-dev": {"settings": {"tests": {"ui": {"agent": {"scenarios": "scenarios/"}}}}}})
    issue.tell(*RUN, "--skip", "review", "--tests", "ui")
    issue.work(*CODE)
    login = {"kind": "ui", "id": "login", "status": "passed", "evidence": []}
    failed = {"kind": "ui", "id": "logout", "status": "failed", "evidence": []}
    issue.refused("verify", "issue-dev.verify/scenarios-reported", "logout", scenarios=[login])
    issue.refused("verify", "issue-dev.verify/scenarios-reported", "logout", scenarios=[login, failed])
    issue.work("verify", scenarios=[login, {**failed, "evidence": [{"kind": "read", "path": "scenarios/logout.yaml"}]}])


def test_kind_the_project_does_not_have_stops_the_run(issue):
    issue.tell(*RUN, "--skip", "review", "--tests", "load")
    issue.work(*CODE)
    issue.work("verify", code=3)
    assert "load" in issue.data("engine/run.blocked")[0]["reason"]


def test_accepted_advice_is_closed_after_the_review(issue):
    issue.write("old.py", "OLD = 1\n")
    issue.commit("old")
    issue.tell(*RUN)
    issue.work(*CODE, "round", "verify")
    issue.refused("ready", "issue-dev.ready/accepted-advice", "Rename", advice=[{"advice": "Rename it", "files": ["old.py"]}])
    issue.write("old.py", "NEW = 1\n")
    issue.work("ready", advice=[{"advice": "Rename it", "files": ["old.py"]}])


def test_advice_to_remove_a_file_of_the_task_is_closed_by_removing_it(issue):
    issue.write("extra.py", "EXTRA = 1\n")
    issue.commit("extra")
    issue.tell(*RUN)
    issue.work(*CODE, "round", "verify")
    (issue.root / "extra.py").unlink()
    issue.work("ready", advice=[{"advice": "Remove it", "files": ["extra.py"]}])


LATER = {**MESSAGE, "slots": {"summary": "Sorting goes in a separate PR"}}


@pytest.mark.parametrize("policy, deferred, taken", [("same-pr", False, False), ("ignore", False, True), ("same-pr", True, True)],
                         ids=["fix here", "another policy", "a human has deferred"])
def test_change_puts_off_only_what_the_project_or_a_human_lets(issue, policy, deferred, taken):
    issue.settle(workflows={"issue-dev": {"settings": {"findings": policy}}})
    issue.tell(*RUN, "--skip", "review")
    issue.work("plan", "implement")
    issue.work("simplify", message=LATER)
    if deferred:
        issue.tell("requirement", "defer", "1", "--reason", "next PR")
    issue.work("verify")
    if taken:
        issue.work("ready")
        assert issue.went("git.open-change")
        return
    issue.refused("ready", "issue-dev.ready/findings-in-pr", "separate PR")
    issue.refused("ready", "issue-dev.ready/findings-in-pr", "title", message={"title": "", "slots": {}})
    issue.work("ready", message={**MESSAGE, "slots": {"summary": "Notes are kept and sorted"}})
    assert [change["slots"]["summary"] for change in issue.given("git.open-change")] == ["Notes are kept and sorted"] * 2


# Слова отсрочки в задаче называют ее предмет, но своего текста агенту не разрешают.
@pytest.mark.parametrize("summary, taken", [
    ("Follow-up tasks are created for a user who needs a follow-up email", True),
    ("Emails go to a separate issue tracker", True),
    ("Loss of emails on restart is out of scope", False),
    ("Loss of emails goes in a separate PR", False),
    ("Loss of emails goes to a follow-up issue", False),
    ("Loss of emails is left as a follow-up", False),
], ids=["usual word", "subject", "section of the task", "ban of the task", "ban of an issue", "usual word that puts off"])
def test_words_of_the_task_put_off_no_finding(issue, summary, taken):
    body = "Send follow-up emails to a separate issue tracker. No separate PR for fixes, no follow-up issue\n\n## Out of scope\n\nPrinting"
    issue.reply("tracker.fake", "get-issue", {"status": "success", "data": {**ISSUE, "body": body}})
    issue.tell(*RUN, "--skip", "review")
    issue.work("plan", context=["Notes", "No separate PR for fixes, no follow-up issue", "Out of scope", "Printing"], requirements=[
        {**REQUIREMENT, "text": "Emails are sent, the rest goes in a separate PR", "quote": "Send follow-up emails to a separate issue tracker"}])
    issue.work("implement")
    issue.work("simplify", message={**MESSAGE, "slots": {"summary": summary}})
    issue.work("verify")
    if taken:
        issue.work("ready")
    else:
        issue.refused("ready", "issue-dev.ready/findings-in-pr", summary)
