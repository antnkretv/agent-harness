"""The context action: the event, the PR and the trust of a CI job."""

import json

import pytest

from .conftest import HEAD, NEW

DEFINED = {"row": {"on": "manual", "workflow": "t-talk"}}


# Код PR исполняет только эта проверка, и токена у нее нет.
def test_check_of_a_pr_is_not_trusted_and_needs_no_token(ci):
    found = ci.ask("context", job=ci.server.check_job(), token=False)
    assert (found["trusted"], found["change"], found["base"], found["headSha"]) == (False, 12, "main", HEAD)
    assert "ah" in found["labels"] and "event" not in found
    assert not ci.server.requests


# Заданию ревью токен записи не дают.
def test_label_is_an_event_without_a_token(ci):
    ci.configure({"row": {"on": "label", "label": "run-review", "workflow": "t-talk"}})
    found = ci.ask("context", job=ci.server.labeled("run-review"), token=False)
    assert (found["trusted"], found["change"], found["base"], found["headSha"]) == (True, 12, "main", HEAD)
    assert "ah" in found["labels"]
    assert found["event"] == {"on": "label", "label": "run-review", "author": "ann", "issue": "7"}


@pytest.mark.parametrize("issue", [True, False])
def test_mention_by_a_member_is_an_event(ci, issue):
    ci.configure({"row": {"on": "mention", "workflow": "t-talk"}})
    found = ci.ask("context", job=ci.server.comment("Please\n@fake fix it", issue=issue))
    assert found["event"] == {"on": "mention", "mention": "@fake", "comment": "55", "author": "ann", "issue": "7"}
    assert found["trusted"]
    if issue:
        assert "change" not in found
    else:
        assert (found["change"], found["base"], found["headSha"], found["labels"]) == (12, "main", HEAD, ["ah"])


@pytest.mark.parametrize("text, given", [
    ("@fake fix it", {"member": False}),
    ("@fake fix it", {"bot": True}),
    ("> @fake fix it", {}),
    ("@faker fix it", {}),
])
def test_foreign_mention_starts_nothing(ci, text, given):
    ci.configure({"row": {"on": "mention", "workflow": "t-talk"}})
    assert "event" not in ci.ask("context", job=ci.server.comment(text, **given))


def test_jobs_without_a_pr_have_their_events(ci):
    ci.configure(DEFINED)
    for job, event in ((ci.server.scheduled(), {"on": "schedule"}), (ci.server.released(), {"on": "release"}),
                       (ci.server.by_hand("row", alert="a1"), {"on": "manual", "inputs": {"alert": "a1"}})):
        found = ci.ask("context", job=job)
        assert {key: value for key, value in found["event"].items() if key != "author"} == event
        assert (found["trusted"], found["base"], "change" in found) == (True, "main", False)


def test_job_of_the_project_is_not_trusted(ci):
    ci.configure(DEFINED)
    assert not ci.ask("context", job=ci.server.foreign_job())["trusted"]


# На отзыв GitHub исполняет файл из PR.
def test_job_with_the_file_of_a_pr_is_not_trusted(github):
    github.configure(DEFINED)
    job = github.server.labeled("go") | {"GITHUB_EVENT_NAME": "pull_request_review"}
    assert not github.ask("context", job=job)["trusted"]


def test_check_on_another_event_of_a_pr_has_no_event(github):
    job = github.server.foreign_job()
    job["PAYLOAD"] = json.dumps({"action": "opened", "pull_request": github.server.pull()})
    found = github.ask("context", job=job)
    assert found["change"] == 12 and "event" not in found


# Файл запусков в чужой ветке правит ее автор.
def test_manual_job_of_another_branch_is_not_trusted(github):
    github.configure(DEFINED)
    job = github.server.by_hand("row")
    job |= {"GITHUB_REF": "refs/heads/x", "GITHUB_WORKFLOW_REF": job["GITHUB_WORKFLOW_REF"].replace("main", "x")}
    assert not github.ask("context", job=job)["trusted"]


# GitLab шлет вебхук снова, если ответ опоздал.
def test_repeated_delivery_of_a_comment_starts_nothing(gitlab):
    gitlab.configure({"row": {"on": "mention", "workflow": "t-talk"}})
    job = gitlab.server.comment("@fake fix it")
    gitlab.server.pipelines = [{"id": 50, "source": "trigger", "status": "running", "created_at": NEW},
                               {"id": 40, "source": "trigger", "status": "running", "created_at": NEW}]
    other = gitlab.server.comment("@fake fix it")["PAYLOAD"].replace("55", "54")
    for payload, repeated in ((other, False), (job["PAYLOAD"], True)):
        gitlab.server.routes["GET", "pipelines/40/variables"] = [{"key": "TRIGGER_PAYLOAD", "value": payload}]
        assert ("event" not in gitlab.ask("context", job=job)) == repeated


def test_findings_are_shown_in_the_job(ci, tmp_path):
    finding = {"ruleId": "project/lint", "message": {"text": "50% bad\nline"}, "locations": [
        {"physicalLocation": {"artifactLocation": {"uri": "a,b.py"}, "region": {"startLine": 3}}}]}
    summary = tmp_path / "summary.md"
    job = {**ci.server.check_job(), "GITHUB_STEP_SUMMARY": str(summary)}
    result = ci.tried("annotate", {"findings": [finding], "summary": "- project/lint: failure"}, job, token=False)
    assert result.code == 0 and json.loads(result.out)["status"] == "success"
    if ci.server.name == "github":
        assert "::error file=a%2Cb.py,line=3,title=project/lint::50%25 bad%0Aline" in result.err
        assert "project/lint: failure" in summary.read_text(encoding="utf-8")
    else:
        assert "a,b.py:3" in result.err and "project/lint: failure" in result.err
