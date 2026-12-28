"""Actions over jobs of the CI system: checks, runs, dispatch, journals and secrets."""

import tempfile
from pathlib import Path

import pytest

from .conftest import HEAD

ROW = {"on": "event", "event": "t-note/noted", "workflow": "t-talk"}


def state(ci, **given):
    found = ci.ask("get-checks", {"headSha": HEAD, **given})
    return found["state"], {job["name"]: job["state"] for job in found["jobs"]}


# Повтор задания заменяет прежний итог, а запуски комплекта - не проверки проекта.
def test_checks_are_the_last_results_of_the_jobs_of_the_project(ci):
    ci.server.checks(("build", "failure"), ("build", "success"), ("docs", "skipped"), ah=(("row", "failure"),))
    assert state(ci) == ("success", {"build": "success", "docs": "success"})
    ci.server.checks(("build", None), ("docs", "success"))
    assert state(ci) == ("pending", {"build": "pending", "docs": "success"})
    ci.server.checks(("build", None), ("docs", "failure"))
    assert state(ci)[0] == "failure"


# У fine-grained токена GitHub права на check-runs нет.
def test_token_without_check_runs_sees_the_same_checks(github):
    github.server.checks(("build", "failure"), ("build", "success"), ("docs", "skipped"), ah=(("row", "failure"),))
    github.server.routes["GET", f"commits/{HEAD}/status"] = {"statuses": [{"context": "lint", "state": "success", "target_url": None}]}
    whole = github.ask("get-checks", {"headSha": HEAD})
    github.server.routes["GET", f"commits/{HEAD}/check-runs"] = 403, {"message": "Resource not accessible by personal access token"}
    assert github.ask("get-checks", {"headSha": HEAD}) == whole


# Иначе упавшая проверка стороннего приложения на время пропала бы из итога.
def test_request_limit_does_not_hide_checks(github):
    github.server.checks(("build", "success"))
    github.server.routes["GET", f"commits/{HEAD}/check-runs"] = 403, {"message": "You have exceeded a secondary rate limit"}
    assert github.tried("get-checks", {"headSha": HEAD}).refused(3)


def test_checks_are_waited_for_until_the_deadline(ci):
    ci.server.checks(("build", None))
    assert ci.tried("get-checks", {"headSha": HEAD, "wait": 1}).refused(3)
    ci.server.checks()
    assert state(ci, wait=1) == ("success", {})


# Сразу после push у MR еще стоит pipeline прежнего коммита.
def test_pipeline_of_another_commit_says_nothing_about_the_head(gitlab):
    gitlab.server.checks(("build", "success"))
    [pipeline] = gitlab.server.pipelines
    pipeline["sha"] = "b" * 40
    for parents, found in ((["c" * 40], "pending"), (["c" * 40, HEAD], "success")):   # второй - коммит слияния головы с базой
        gitlab.server.routes["GET", f"repository/commits/{pipeline['sha']}"] = {"parent_ids": parents}
        assert state(gitlab)[0] == found


DEPLOY = {"job": "deploy.yml", "ref": "release/1.0.0", "inputs": {"mode": "release", "version": "1.0.0"}}


def test_job_is_started_with_its_inputs_and_followed(ci):
    started = ci.ask("run-job", DEPLOY)
    assert started["url"].startswith("https://ci/")
    [body] = ci.server.bodies("deploy.yml/dispatches") or ci.server.bodies("/pipeline")
    assert (body["ref"], body["inputs"]) == (DEPLOY["ref"], DEPLOY["inputs"])
    states = []
    for ended in (None, "success", "failure"):
        ci.server.job(ended)
        states.append(ci.ask("get-job", {"id": started["id"]})["state"])
    assert states == ["pending", "success", "failure"]
    ci.server.job(None)
    assert ci.tried("get-job", {"id": started["id"], "wait": 1}).refused(3)


# Сервер мог начать задание до обрыва: второй запрос начал бы второй деплой.
def test_job_is_not_started_twice_after_a_break(ci):
    for route in [route for route in ci.server.routes if route[0] == "POST"]:
        ci.server.routes[route] = (502, {"message": "bad gateway"})
    assert ci.tried("run-job", DEPLOY).refused(3)
    assert len(ci.server.sent("POST")) == 1


def test_dispatched_job_runs_only_its_row_with_its_inputs(ci):
    ci.configure({"row": ROW, "other": ROW})
    items = [{"alert": "a1", "status": "firing"}, {"alert": "a1", "status": "resolved"}, {"alert": "a $b"}]
    urls = ci.ask("dispatch", {"workflow": "t-talk", "row": "row", "items": items, "inputs": {"issue": "7"}})["jobs"]
    jobs = ci.server.dispatched()
    assert len(urls) == len(jobs) == 2
    for (row, job), alert in zip(jobs, ("a1", "a $b"), strict=True):
        event = ci.ask("context", job=job)["event"]
        assert row == "row"
        assert {key: event[key] for key in ("on", "row", "inputs")} == {
            "on": "dispatch", "row": "row", "inputs": {"issue": "7", "alert": alert}}
    assert "$" not in "".join(str(body.get("variables")) for body in ci.server.bodies("/pipeline"))


# Без ключа алерта задание diagnose раздало бы те же алерты снова, и так без конца.
def test_item_that_gives_no_input_is_refused(ci):
    ci.configure({"row": ROW})
    given = {"workflow": "t-talk", "row": "row", "inputs": {"issue": "7"}}
    assert ci.tried("dispatch", {**given, "items": [{"alert": "a1"}, {"fingerprint": "f1"}]}).refused(3)
    assert not ci.server.sent("POST")
    assert len(ci.ask("dispatch", {**given, "items": [{}]})["jobs"]) == 1


def test_dispatch_takes_the_row_of_its_job(ci):
    ci.configure({"row": {"on": "schedule", "workflow": "t-talk"}})
    given = {"workflow": "t-talk", "items": [{"alert": "a1"}], "inputs": {}}
    by_hand = ci.tried("dispatch", given)
    assert by_hand.refused(3) and "--alert" in by_hand.err
    assert ci.tried("dispatch", {**given, "workflow": "t-other"}, ci.server.scheduled()).refused(3)
    assert not ci.server.sent("POST")
    ci.ask("dispatch", given, ci.server.scheduled())
    assert [row for row, _ in ci.server.dispatched()] == ["row"]


def test_journals_are_those_of_the_pr_and_of_its_issue(ci):
    ci.configure({"row": ROW})
    ci.server.keep("row", 12, "of the pr")
    ci.server.keep("row", 7, "of the issue", issue=True)
    ci.server.keep("row", 13, "of another pr")
    for given in ({"change": 12}, {"branch": "feature/7-x"}):
        states = ci.ask("logs", given)["states"]
        assert {Path(item["path"], "run").read_text(encoding="utf-8") for item in states} == {"of the pr", "of the issue"}
        assert all(item["source"].startswith("ci:") for item in states)
        assert {Path(item["path"]).parent for item in states} == {Path(tempfile.gettempdir())}   # движок удалит path целиком
    assert ci.ask("logs", {})["states"] == []


# Артефакт с таким именем может оставить и задание из PR.
@pytest.mark.parametrize("run", [{"event": "pull_request"}, {"event": "pull_request_review"}, {"event": "workflow_dispatch", "head_branch": "x"}, {"event": "release"}])
def test_journal_of_a_job_with_the_code_of_a_pr_is_not_taken(github, run):
    github.configure({"row": ROW})
    github.server.keep("row", 12, "forged")
    github.server.routes["GET", "actions/runs/1"] = {"path": github.server.run_file, **run}
    assert github.ask("logs", {"change": 12})["states"] == []


# У шага, который печатает журнал в лог задания, токена нет.
def test_job_of_the_kit_prints_only_its_own_journal(github):
    assert github.ask("logs", {"change": 12}, github.server.labeled("go"), token=False)["states"] == []


# Закрытый репозиторий GitHub от токена без доступа скрывает ответом 404.
def test_hidden_repository_names_the_token(github):
    refused = github.tried("logs", {"change": 99})
    assert refused.refused(3) and "GH_TOKEN" in refused.err


def test_secrets_are_named(ci):
    assert ci.server.env in ci.ask("get-secrets")["names"]


@pytest.mark.parametrize("action, given", [
    ("get-checks", {"headSha": HEAD}), ("run-job", DEPLOY), ("get-job", {"id": "1"}), ("logs", {"change": 12}), ("get-secrets", {}),
])
def test_refusal_of_the_server_is_an_error(ci, action, given):
    assert ci.tried(action, given, token=False).refused(3)


# Токен своего сервера ушел бы на общий.
def test_server_that_is_not_the_one_of_origin_gets_no_request(ci):
    ci.git("remote", "add", "origin", "git@hub.example.com:team/app.git")
    ci.server.checks(("build", "success"))
    assert state(ci)[0] == "success"   # сервер и репозиторий назвал человек
    ci.server.requests.clear()
    [setting] = ci.server.git
    ci.config({"git": {"path": None, "use": ci.server.name, "url": ci.url}, "cicd": ci.server.use,
               "stack": [{"path": str(ci.fake("stack.caller")), "dir": "."}]})
    refused = ci.tried("get-checks", {"headSha": HEAD})
    assert refused.refused(3) and "git.url" in refused.err and f"git.{setting}" in refused.err
    assert not ci.server.requests


def test_secrets_of_environments_and_of_the_organization_are_named(github):
    github.configure({"row": {**ROW, "environment": "prod"}}, environments={"prod": {"use": "web", "protection": "production"}})
    github.server.routes["GET", "environments/production/secrets"] = {"secrets": [{"name": "DEPLOY_KEY"}]}
    assert {"GH_TOKEN", "SHARED", "DEPLOY_KEY"} <= set(github.ask("get-secrets")["names"])
    del github.server.routes["GET", "actions/organization-secrets"]   # у личного репозитория организации нет
    assert "GH_TOKEN" in github.ask("get-secrets")["names"]
