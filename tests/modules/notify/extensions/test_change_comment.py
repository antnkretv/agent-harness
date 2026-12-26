"""notify.change-comment: a journal event becomes a comment on the PR of the run."""

import json
import re
from typing import Any

import pytest

from tests.conftest import AGENTS_FAKE, Project, Result

EVENT = {"time": "2026-12-26T10:00:00.000Z", "run": "0b8e6c1e-6a52-4c1c-9d0f-2f6a4c1f7a11", "type": "engine/run.blocked",
         "version": 1, "source": "local", "workflow": "t-flow", "branch": "feature/7-discount",
         "data": {"cause": "error", "reason": "step a has failed", "resume": "ah workflow resume"}}
CHANGE = {"number": 7, "url": "https://git.example.com/7", "state": "open", "draft": True, "labels": [], "base": "main",
          "head": EVENT["branch"], "headSha": "a1", "files": [], "body": "", "comments": [], "reviews": [], "threads": []}


@pytest.fixture
def hosted(project: Project) -> Project:
    """Project whose hosting has PR 7 and takes comments."""
    project.manifest("git.fake", actions=["get-change", "comment"])
    project.reply("git.fake", "get-change", {"status": "success", "data": CHANGE})
    project.reply("git.fake", "comment", {"status": "success", "data": {"id": "c1", "url": "https://git.example.com/7#c1"}})
    project.manifest(AGENTS_FAKE["id"], requires=["notify.send"])
    project.config({"notify": {"change-comment": {}}})
    return project


def call(project: Project, **event: Any) -> Result:
    """Calls notify.send."""
    given = {"event": {**EVENT, **event}, "text": event.get("type", EVENT["type"])}
    return project.ah("call", "notify.send", input=json.dumps(given), env={"AH_EXTENSION": AGENTS_FAKE["id"]})


def send(project: Project, **event: Any) -> dict[str, Any]:
    """Result of notify.send."""
    result = call(project, **event)
    assert result.out, result.err
    answer: dict[str, Any] = json.loads(result.out)
    return answer


def asked(project: Project, action: str) -> list[dict[str, Any]]:
    """Inputs the hosting has got."""
    return [request["input"] for request in project.requests("git.fake", action)]


def test_comment_goes_to_the_pr_of_the_branch_and_tells_the_reason(hosted):
    assert send(hosted) == {"status": "success", "data": {"target": "c1"}}
    assert asked(hosted, "get-change") == [{"branch": EVENT["branch"]}]
    comment, = asked(hosted, "comment")
    template = hosted.ah("show", "template", comment["template"])
    assert template.code == 0, template.err
    assert comment["number"] == 7 and set(re.findall(r"\$\{(\w+)\}", template.out)) == set(comment["slots"])
    assert all(value in json.dumps(comment["slots"]) for value in (EVENT["type"], *EVENT["data"].values()))


# Длинную строку данных движок заменяет ссылкой на журнал с хвостом текста.
def test_long_reason_is_told_by_its_tail(hosted):
    send(hosted, data={"reason": {"sha256": "0" * 64, "tail": "exit code 1"}})
    comment, = asked(hosted, "comment")
    assert "exit code 1" in json.dumps(comment["slots"]) and "0" * 64 not in json.dumps(comment["slots"])


def test_pr_named_by_the_event_is_not_looked_for(hosted):
    assert send(hosted, type="release/release.finished", data={"change": 12})["status"] == "success"
    assert (asked(hosted, "get-change"), asked(hosted, "comment")[0]["number"]) == ([], 12)


# Запуск в CI стоит на базовой ветке: PR по ней не найти.
def test_pr_of_the_task_is_not_looked_for(hosted):
    assert send(hosted, branch="main", task={"change": 12, "comment": "5"})["status"] == "success"
    assert (asked(hosted, "get-change"), asked(hosted, "comment")[0]["number"]) == ([], 12)


@pytest.mark.parametrize("branch", ["feature/8-new", ""])
def test_event_without_a_pr_is_skipped(hosted, branch):
    hosted.reply("git.fake", "get-change", {"status": "failure", "findings": []})
    assert send(hosted, branch=branch) == {"status": "failure", "findings": []}
    assert not asked(hosted, "comment")


def test_event_that_says_there_is_no_pr_is_skipped(hosted):
    assert send(hosted, type="release/release.finished", data={"change": 0}) == {"status": "failure", "findings": []}
    assert not asked(hosted, "get-change")


# Обрыв после публикации: повтор того же события обновляет свой комментарий, а новое событие пишет новый.
def test_repeated_event_updates_its_comment(hosted):
    for time in (EVENT["time"], EVENT["time"], "2026-12-26T11:00:00.000Z"):
        send(hosted, time=time)
    comments = asked(hosted, "comment")
    first, repeated, later = (comment["marker"] for comment in comments)
    assert first == repeated != later and not any("place" in comment for comment in comments)


@pytest.mark.parametrize("action", ["get-change", "comment"])
def test_refusal_of_the_hosting_is_an_error_with_its_cause(hosted, action):
    hosted.reply("git.fake", action, {"status": "error", "cause": "no rights"})
    result = call(hosted)
    assert result.refused(3) and "no rights" in result.err


def test_description_keeps_one_block_of_an_event_type(hosted):
    hosted.config({"notify": {"change-comment": {"mode": "description"}}})
    for time in (EVENT["time"], "2026-12-26T11:00:00.000Z"):
        send(hosted, time=time)
    first, later = asked(hosted, "comment")
    assert first["place"] == "description" and first["marker"] == later["marker"]


def test_blocked_run_comments_by_default(hosted):
    hosted.write(".ah/workflows/t-flow/workflow.yaml", json.dumps({"name": "t-flow", "version": 1, "stages": [{"id": "main"}]}))
    hosted.write(".ah/workflows/t-flow/stages/main/stage.yaml", json.dumps(
        {"steps": [{"id": "a", "uses": "shell", "with": {"run": "no-such-program"}}]}))
    hosted.commit("t-flow")
    hosted.ah("workflow", "run", "t-flow")
    events = [json.loads(line) for line in hosted.ah("workflow", "log", "show").lines()]
    assert [event["data"] for event in events if event["type"] == "notify/notify.sent"] == \
        [{"event": "engine/run.blocked", "extension": "notify.change-comment", "target": "c1"}]
