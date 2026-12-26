"""Runs of the issue-dev workflow from the issue to the end on stubs of the modules."""

import json

import pytest

from tests.engine.test_hooks import hook, shell
from tests.workflows.issue_dev.conftest import BRANCH, BUILT, CHANGES, FINDING, ISSUE, MESSAGE, PUSHED, REQUIREMENT, SQUASH

CODE = ("plan", "implement", "simplify")
RUN = ("run", "issue-dev", "--issue", "7")
REVIEW = {"id": "1", "body": "", "findings": []}


def test_task_reaches_the_merge_by_a_human_without_a_stop(issue):
    told = {"calls": [], "subagents": []}
    issue.reply("agents.fake", "transcript", {"status": "success", "data": {**told, "usage": {"inputTokens": 7001, "outputTokens": 502}}})
    issue.tell(*RUN)
    hook(issue, shell("ah workflow run", issue.said.out))
    issue.work(*CODE, "round", "verify", "ready")
    assert issue.waited() == ["finish.merge-human"]
    issue.tell("next")
    assert not issue.went("tracker.set-status", "git.cleanup")
    issue.change(state="merged")
    issue.tell("next")
    assert issue.went("round", "verify", "ready", "git.open-change", "git.mark-ready", "tracker.set-status", "git.cleanup") == [
        "round", "verify", "ready", "git.open-change", "git.mark-ready", "git.open-change", "tracker.set-status", "git.cleanup"]
    assert [change["number"] for change in issue.given("git.open-change")] == [None, 12]
    assert issue.given("tracker.set-status") == [{"key": "7", "status": "closed"}]
    assert issue.data("engine/run.finished") == [{"output": {"change": 12}}]
    assert all(word in issue.said.out for word in ("PR 12", "7 Notes", "7001", "502"))


def test_plan_goes_on_only_after_a_human_accepts_it(issue):
    issue.tell(*RUN, "--accept", "all")
    issue.work("plan", "brief")
    assert issue.waited() == ["plan-accept.reply"]
    issue.tell("accept", "--changes", "Name the file")
    issue.work("plan", plan="Write notes.txt", findings=[{"quote": "Name the file", "kind": "defect", "requirement": 1}])
    issue.work("brief")
    issue.tell("accept")
    assert issue.went("plan", "brief", "reply", "implement") == ["plan", "brief", "reply", "plan", "brief", "reply", "implement"]
    assert [plan["feedback"] for plan in issue.given("plan")] == [None, "Name the file"]
    assert issue.given("implement")[0]["plan"] == "Write notes.txt"


def test_corrections_of_a_human_become_one_commit_with_the_change(issue):
    issue.tell(*RUN, "--accept", "change")
    issue.work(*CODE, "brief")
    issue.tell("accept", "--changes", "Sort the notes")
    issue.work("revise", "brief")
    issue.tell("accept")
    issue.work("wrap-up")
    assert issue.went(*CODE, "reply", "revise", "wrap-up", "git.squash", "round") == [
        *CODE, "reply", "revise", "reply", "wrap-up", "git.squash", "round"]
    assert issue.given("revise")[0]["feedback"] == "Sort the notes"
    assert issue.given("wrap-up")[0]["since"] == BUILT
    assert issue.given("git.squash")[0]["message"] == SQUASH


def test_report_with_wrong_commit_fields_comes_back(issue):
    def judged(step):
        issue.reply("git", "commit-fields", {"status": "failure", "findings": [FINDING]})
        issue.refused(step, "git/commit-fields", FINDING["message"]["text"])
        issue.reply("git", "commit-fields", {"status": "success"})
        issue.work(step)

    issue.tell(*RUN, "--accept", "change")
    issue.work("plan")
    judged("implement")
    judged("simplify")
    issue.work("brief")
    issue.tell("accept", "--changes", "Sort the notes")
    judged("revise")
    issue.work("brief")
    issue.tell("accept")
    judged("wrap-up")
    issue.work("round", **CHANGES)
    judged("fix")
    issue.work("round", "verify")
    judged("ready")
    assert issue.waited()[-1] == "finish.merge-human"


def test_steps_without_a_change_need_no_commit_fields(issue):
    issue.tell(*RUN)
    issue.work("plan", "implement")
    issue.work("simplify", commit={})
    issue.work("round", "verify")
    issue.work("ready", commit={"type": "", "scope": "", "breaking": "", "summary": "", "body": ""})
    assert issue.waited() == ["finish.merge-human"]


def test_findings_are_fixed_and_the_approval_outlives_new_commits(issue):
    issue.tell(*RUN)
    issue.work(*CODE, "round", **CHANGES)
    issue.reply("tracker.fake", "get-issue", {"status": "success", "data": {**ISSUE, "body": "Keep notes sorted", "editedByHuman": True}})
    issue.work("fix", "round")
    issue.work("plan", requirements=[{**REQUIREMENT, "quote": "Keep notes sorted"}])
    issue.work("implement", "simplify", "verify", "ready")
    assert issue.went(*CODE, "round", "fix", "verify", "ready", "git.open-change") == [
        *CODE, "round", "fix", "round", *CODE, "verify", "ready", "git.open-change", "git.open-change"]
    assert issue.given("fix")[0]["findings"] == [FINDING]
    assert [review["verdicts"] for review in issue.given("round")] == [None, CHANGES["verdicts"]]
    assert "Keep notes sorted" in issue.given("plan")[1]["task"]


def test_verdict_of_the_round_in_ci_leads_the_run(issue_ci):
    finding = {**FINDING, "thread": "T1"}
    issue_ci.tell(*RUN, "--review", "ci", "--checks", "none")
    issue_ci.work(*CODE)
    assert issue_ci.waited() == ["review.wait-ci"]
    assert issue_ci.went("git.push", "git.open-change") == ["git.push", "git.open-change"]
    issue_ci.reply("git.fake", "get-review", {"status": "success", "data": {**REVIEW, "verdict": "changes", "findings": [finding]}})
    issue_ci.tell("next")
    issue_ci.reply("git.fake", "get-review", {"status": "success", "data": {**REVIEW, "verdict": "approve"}})
    issue_ci.refused("fix", "issue-dev.fix/findings-resolved", "T1")
    issue_ci.work("fix", findings=[{"id": "1", "resolution": "rejected", "reason": "A test keeps them", "thread": "T1", "body": "A test keeps them"}])
    issue_ci.work("verify", "ready")
    assert issue_ci.went("git.open-change", "round", "wait-ci", "fix", "git.reply-thread", "verify", "ready") == [
        "git.open-change", "wait-ci", "fix", "git.reply-thread", "wait-ci", "verify", "ready", "git.reply-thread", "git.open-change", "git.open-change"]
    assert [label["add"] for label in issue_ci.given("git.label")] == [[], ["run-review"]] * 2
    assert issue_ci.given("fix")[0]["findings"] == [finding]
    assert [change.get("number") for change in issue_ci.given("git.open-change")] == [None, 12, 12]


def test_red_ci_is_fixed_once_and_then_stops_the_run(issue_ci):
    issue_ci.reply("cicd.fake", "get-checks", {"status": "success", "data": {"state": "failure", "jobs": [
        {"name": "lint", "state": "success", "url": "https://x/1"}, {"name": "build", "state": "failure", "url": "https://x/2"}]}})
    issue_ci.tell(*RUN, "--skip", "review", "--checks", "ci")
    issue_ci.work(*CODE, "verify", "ready")
    told = issue_ci.given("ready")[1]["findings"]
    assert "build" in told and "lint" not in told
    issue_ci.work("ready", code=1)
    assert "build" in issue_ci.data("engine/run.blocked")[0]["reason"]
    assert not issue_ci.went("git.mark-ready")


def test_findings_without_end_stop_the_run_until_a_human_resumes_it(issue):
    issue.tell(*RUN, "--rounds", "2")
    issue.work(*CODE, "round", **CHANGES)
    issue.work("fix", "round", **CHANGES)
    issue.work("fix", code=1)
    [blocked] = issue.events("engine/run.blocked")
    assert (blocked["stage"], blocked["data"]["cause"]) == ("review", "maxIterations")
    issue.tell("next", code=1)
    assert issue.went("round", "fix", "verify") == ["round", "fix", "round", "fix"]
    issue.tell("resume")
    assert issue.went("round", "fix", "verify") == ["round", "fix", "round", "fix", "round"]


def test_review_on_its_own_takes_the_task_and_the_base_from_the_change(issue):
    issue.git("branch", "release/1")
    issue.change(base="release/1", issue="7", headSha=issue.git("rev-parse", "HEAD").strip())
    issue.tell("run", "issue-dev", "--stage", "review")
    issue.work("round", code=1, **CHANGES)
    [review] = issue.given("round")
    assert (review["base"], review["task"]) == ("release/1", "Notes\n\nKeep notes in a file")
    assert [stage["stage"] for stage in issue.events("engine/stage.started")] == ["review"]
    assert not issue.went("git.open-change", "git.label")
    assert issue.events("engine/run.failed")


# Задание CI стоит на ветке по умолчанию. CLI отчета не сдает: здесь смотрят, что он получил.
def test_review_in_ci_sees_the_change(issue):
    issue.git("switch", "-q", "main")
    issue.write("rule.md", "Notes are plain text\n")
    issue.write(".ah/registry.yaml", json.dumps({"schema": 2, "accepted": "#1", "rules": [
        {"id": "notes", "path": "rule.md", "paths": ["notes.py"], "hash": "0" * 12}]}))
    issue.commit("rule")
    head = issue.proposed("notes.py", "NOTES = []\n")
    issue.change(headSha=head, files=["notes.py"])
    issue.unattended("issue-dev", {"change": 12}, stage="review")
    [asked] = issue.requests("agents.fake", "run")
    for word in (BRANCH, head, "+NOTES = []", "rule.md"):
        assert word in asked["input"]["prompt"]
    assert issue.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    assert issue.data("engine/run.blocked")[0]["change"] == 12


def test_review_in_ci_without_the_head_of_the_change_is_blocked(issue):
    issue.git("switch", "-q", "main")
    issue.change(headSha="f" * 40, files=["notes.py"])
    issue.unattended("issue-dev", {"change": 12}, stage="review")
    assert not issue.requests("agents.fake", "run")
    [blocked] = issue.events("engine/run.blocked")
    assert blocked["step"] == "round" and "f" * 40 in blocked["data"]["reason"]


@pytest.mark.parametrize("args, deferred, links", [
    (("--link", "Refs"), None, ["Refs", "Refs"]),
    ((), "ready", ["Closes", "Closes", "Refs"]),
], ids=["flag", "deferred"])
def test_change_that_leaves_something_for_later_keeps_the_issue_open(issue, args, deferred, links):
    issue.tell(*RUN, "--skip", "review", *args)
    for step in (*CODE, "verify", "ready"):
        issue.work(step)
        if step == deferred:
            issue.tell("requirement", "defer", "1", "--reason", "next PR")
    issue.change(state="merged")
    issue.tell("next")
    assert [change["link"] for change in issue.given("git.open-change")] == links
    assert issue.went("tracker.set-status", "git.cleanup") == ["git.cleanup"]
    assert issue.events("engine/run.finished")
    assert (REQUIREMENT["text"] in issue.said.out) == (deferred is not None) and "Токены" not in issue.said.out


# Запись checks убирает пояснение, но не остановку.
@pytest.mark.parametrize("entry, told", [({}, True), ("off", False)])
def test_change_closed_without_a_merge_fails_the_run_until_it_is_open_again(issue, entry, told):
    issue.settle(checks={"issue-dev.finish/change-merged": entry})
    issue.tell(*RUN, "--skip", "review")
    issue.work(*CODE, "verify", "ready")
    issue.change(state="closed")
    issue.tell("next", code=1)
    assert all(word in issue.said.out for word in ("PR 12", BRANCH, "ah workflow run issue-dev --stage finish")) is told
    assert issue.events("engine/run.failed")
    assert not issue.went("tracker.set-status", "git.cleanup")
    issue.change(state="merged")
    issue.tell("run", "issue-dev", "--stage", "finish")
    assert issue.went("tracker.set-status", "git.cleanup") == ["tracker.set-status", "git.cleanup"]


@pytest.mark.parametrize("flags, named", [(("--skill", "nope"), ".ah/registry.yaml"), (("--plan", "superpowers"), "methodology")])
def test_skill_and_methodology_the_project_does_not_have_refuse_the_task_before_the_work(issue, flags, named):
    issue.tell(*RUN, *flags, code=2)
    assert flags[1] in issue.said.err and named in issue.said.err


# Ветку задачи начинают от базы: .ah/ в ней нет, и следующая команда не нашла бы проекта.
def test_base_without_the_kit_refuses_the_task_before_the_work(issue, tmp_path):
    first = issue.git("rev-list", "--max-parents=0", "HEAD").strip()
    issue.git("init", "-q", "--bare", str(tmp_path / "origin.git"))
    issue.git("remote", "add", "origin", str(tmp_path / "origin.git"))
    issue.git("push", "-q", "origin", f"{first}:refs/heads/old")
    issue.git("update-ref", "-d", "refs/remotes/origin/old")   # клон о базе еще не знает
    issue.tell(*RUN, "--base", "old", code=2)
    assert ".ah/" in issue.said.err and "--base" in issue.said.err
    issue.git("push", "-q", "origin", f"{first}:refs/heads/main")
    issue.git("update-ref", "-d", "refs/remotes/origin/main")
    issue.tell(*RUN, code=2)
    assert "push" in issue.said.err   # в локальной базе .ah/ есть
    issue.git("rm", "-rq", "--cached", ".ah")
    issue.git("commit", "-qm", "local")
    (issue.root / ".git" / "info" / "exclude").write_text(".ah/\n", encoding="utf-8")
    issue.tell(*RUN, "--base", "old")
    assert issue.went("git.start")


def test_threads_of_the_open_change_are_answered_before_it_is_ready(issue):
    thread = {"id": "T1", "resolved": False, "comments": [{"id": "1", "author": "ann", "body": "Why a file?"}]}
    issue.change(threads=[thread], base="release/1")
    issue.git("branch", "develop")
    # База этого PR другая, умолчание проекта ее не меняет.
    issue.settle(workflows={"issue-dev": {"inputs": {"base": "main"}}})
    issue.tell("run", "issue-dev", "--stage", "ready", "--change", "12", "--branch", BRANCH)
    assert issue.given("ready")[0]["threads"] == [thread]
    issue.settle(workflows={"issue-dev": {"inputs": {"base": "develop"}}})
    issue.work("ready", threads=[{"thread": "T1", "body": "It outlives the process"}], message=MESSAGE)
    assert issue.given("git.reply-thread") == [{"number": 12, "answers": [{"thread": "T1", "body": "It outlives the process"}]}]
    assert issue.went("git.reply-thread", "git.mark-ready", "git.open-change") == ["git.reply-thread", "git.mark-ready"]


def test_corrected_text_of_the_change_outlives_another_try(issue):
    corrected = {"title": "feat: Keep notes", "slots": {"summary": "Notes are kept in a file"}}
    issue.reply("git.fake", "mark-ready", {"status": "failure", "findings": [FINDING]})
    issue.tell(*RUN, "--skip", "review")
    issue.work(*CODE, "verify")
    issue.work("ready", message=corrected)
    assert issue.given("ready")[1]["message"] == corrected
    issue.refused("ready", "issue-dev.ready/findings-in-pr", corrected["title"])
    issue.reply("git.fake", "mark-ready", {"status": "success", "data": {}})
    issue.work("ready", message=corrected)
    assert [change["title"] for change in issue.given("git.open-change")] == [corrected["title"]] * 3


def test_corrected_text_of_the_change_outlives_a_new_flag(issue_ci):
    corrected = {"title": "feat: Keep notes", "slots": {"summary": "Notes are kept in a file. " * 100}}
    issue_ci.reply("cicd.fake", "get-checks", {"status": "success", "data": {"state": "pending", "jobs": []}})
    issue_ci.tell(*RUN, "--skip", "review", "--checks", "ci")
    issue_ci.work(*CODE, "verify")
    issue_ci.work("ready", message=corrected)
    assert issue_ci.waited() == ["ready.ci-started"]
    issue_ci.tell(*RUN, "--checks", "local")
    issue_ci.work("ready", code=1, message=MESSAGE)
    assert corrected["title"] in issue_ci.said.out and corrected["slots"]["summary"] in issue_ci.said.out
    issue_ci.work("ready", message=corrected)
    assert [change["title"] for change in issue_ci.given("git.open-change")] == [corrected["title"]] * 2


def test_agent_merges_itself_and_after_a_refusal_makes_the_change_ready_again(issue):
    issue.tell(*RUN, "--merge", "agent")
    issue.work(*CODE, "round", "verify")
    issue.reply("git.fake", "merge", {"status": "failure", "findings": [FINDING]})
    issue.reply("git", "sync-base", {"data": {"head": BUILT, "conflicts": ["notes.py"]}})
    issue.work("ready")
    issue.reply("git.fake", "merge", {"status": "success", "data": {"sha": "e" * 40}})
    issue.reply("git", "push", {"data": {"head": "f" * 40}})
    issue.work("ready")
    assert not issue.waited()
    assert issue.went("round", "ready", "git.merge", "git.cleanup") == ["round", "ready", "git.merge", "ready", "git.merge", "git.cleanup"]
    assert [ready["conflicts"] for ready in issue.given("ready")] == [[], ["notes.py"]]
    assert [change["number"] for change in issue.given("git.open-change")] == [None, 12, 12, 12]
    assert [merge["headSha"] for merge in issue.given("git.merge")] == [PUSHED, "f" * 40]
    assert issue.given("tracker.set-status") == [{"key": "7", "status": "closed"}]
    assert issue.events("engine/run.finished")


def test_remarks_from_the_stand_return_there_without_another_review(issue_stand):
    issue_stand.tell(*RUN, "-e", "demo")
    issue_stand.work(*CODE, "round", "verify", "brief")
    assert issue_stand.waited() == ["deploy-accept.reply"]
    issue_stand.tell("accept", "--changes", "Sort the notes")
    issue_stand.work("revise", "wrap-up", "verify", "brief")
    issue_stand.tell("accept")
    issue_stand.work("ready")
    assert issue_stand.went("round", "environments.deploy", "verify", "reply", "revise", "ready") == [
        "round", "environments.deploy", "verify", "reply", "revise", "environments.deploy", "verify", "reply", "ready"]
    assert issue_stand.given("environments.deploy")[0] == {"name": "demo", "mode": "change", "ref": BRANCH, "sha": PUSHED}


def test_stand_taken_by_another_branch_is_deployed_and_accepted_again(issue_stand):
    issue_stand.tell(*RUN, "-e", "demo")
    issue_stand.work(*CODE, "round", "verify", "brief")
    issue_stand.reply("environments", "get-deploy", {"status": "success", "data": {"state": "pending"}})
    issue_stand.tell("accept")
    assert issue_stand.waited()[-1] == "deploy.wait"
    issue_stand.reply("environments", "get-deploy", {"status": "success", "data": {"state": "success"}})
    issue_stand.tell("next")
    issue_stand.work("verify", "brief")
    assert not issue_stand.went("ready")
    assert issue_stand.waited()[-1] == "deploy-accept.reply"


def test_stand_closed_for_branches_refuses_the_task_before_the_work(issue_stand):
    issue_stand.reply("environments", "describe", {"status": "failure", "findings": [FINDING]})
    issue_stand.tell(*RUN, "-e", "demo", code=1)
    assert not issue_stand.went("git.start", "plan")


def test_failed_deploy_stops_the_run_until_a_human_resumes_it(issue_stand):
    issue_stand.reply("environments", "deploy", {"status": "failure", "findings": [FINDING]})
    issue_stand.tell(*RUN, "-e", "demo")
    issue_stand.work(*CODE)
    issue_stand.work("round", code=1)
    assert FINDING["message"]["text"] in issue_stand.said.out + issue_stand.said.err
    issue_stand.reply("environments", "deploy", {"status": "success"})
    issue_stand.tell("resume")
    issue_stand.work("verify")
    assert issue_stand.went("environments.deploy") == ["environments.deploy"] * 2


# С конфликтом хостинг не запускает заданий CI: база приходит в ветку до PR, а потом - когда заданий нет.
def test_neighbour_merged_into_the_same_files_reaches_the_agent_before_the_change_opens(issue_ci):
    issue_ci.reply("cicd.fake", "get-checks", {"status": "success", "data": {"state": "success", "jobs": []}})
    issue_ci.tell(*RUN, "--skip", "review", "--checks", "ci")
    issue_ci.work(*CODE)
    issue_ci.reply("git", "sync-base", {"data": {"head": BUILT, "conflicts": ["notes.py"]}})
    issue_ci.work("verify")
    assert issue_ci.given("ready")[0]["conflicts"] == ["notes.py"]
    assert not issue_ci.went("git.open-change")
    issue_ci.work("ready")
    assert issue_ci.waited() == ["ready.ci-started"]
