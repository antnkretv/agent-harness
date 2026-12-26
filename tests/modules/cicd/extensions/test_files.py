"""Files of the kit in CI: init, sync and what ah doctor says about them."""

import json
import os
import shutil
import subprocess

import pytest

from core.lib import yaml

REVIEW = {"on": "label", "label": "run-review", "workflow": "issue-dev", "stage": "review"}
MENTION = {"on": "mention", "workflow": "issue-dev"}
ROWS = {
    "review": REVIEW, "talk": MENTION, "nightly": {"on": "schedule", "workflow": "t-talk", "cron": "0 1 * * *"},
    "hand": {"on": "manual", "workflow": "t-talk"}, "fix": {"on": "event", "event": "release.checks/fix.requested", "workflow": "issue-dev"},
    "ship": {"on": "release", "workflow": "release", "stage": "deploy", "environment": "prod"},
}
ENVIRONMENTS = {"prod": {"use": "web", "protection": "production"}}
INIT = {"mode": "project", "answers": {}, "detected": {}}
SYNC = {"remove": False, "previous": []}


@pytest.fixture
def rows(ci):
    ci.configure(ROWS, environments=ENVIRONMENTS)
    return ci


def run_file(ci):
    return yaml.load((ci.root / ci.server.run_file).read_text(encoding="utf-8"))


def job(ci, row):
    """Job of a row as text."""
    found = run_file(ci)
    return json.dumps(found["jobs"][row] if ci.server.name == "github" else found[f"ah-{row}"], ensure_ascii=False)


def env_of_run(ci, row):
    """Variables of the step of a GitHub job that runs the row."""
    return next(step["env"] for step in run_file(ci)["jobs"][row]["steps"] if "ah cicd ci" in step.get("run", ""))


def test_project_without_ci_gets_a_check(ci):
    [advice] = ci.ask("init", INIT, token=False)["findings"]
    assert advice["level"] == "note" and "notify: {}" in advice["message"]["text"]
    ci.configure(notify={})
    out = ci.ask("init", INIT, token=False)
    [file] = out["files"]
    assert (file["path"], out["findings"], out["questions"]) == (ci.server.check_file, [], [])
    assert yaml.load(file["content"]) and "ah cicd check" in file["content"]
    assert "{{" not in file["content"].replace("${{", "") and "secrets." not in file["content"]


def test_setup_offers_a_check_to_a_project_without_ci(ci):
    shutil.rmtree(ci.root / ".ah")
    ci.manifest("git.fake", detect={"remote": "git.example.com"})
    for name in ("agents.fake", "git.fake"):
        target = ci.root / ".ah" / "extensions" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        ci.fake(name).rename(target)
    ci.git("remote", "add", "origin", "https://git.example.com/x.git")
    given = [arg for pair in ("mode=project", "agents=fake", f"cicd={ci.server.use}") for arg in ("--answer", pair)]
    result = ci.ah("init", *given)
    assert result.code in (0, 1), result.err
    assert "ah cicd check" in (ci.root / ci.server.check_file).read_text(encoding="utf-8")
    config = yaml.load((ci.root / ".ah/config.yaml").read_text(encoding="utf-8"))
    assert config["cicd"] == ci.server.use and config["checks"]["git/commit-format"] == {"on": ["ci"]}
    assert not ci.doctor("ci-step")


def test_project_with_ci_gets_a_ready_step(ci):
    path, text = ci.server.own_ci
    ci.write(path, text)
    ci.configure(notify={})
    out = ci.ask("init", INIT, token=False)
    [finding] = out["findings"]
    assert out["files"] == [] and "ah cicd check" in finding["message"]["text"]
    assert finding["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == path
    ci.write(path, text + "\n# ah cicd check\n")
    assert len(ci.ask("init", INIT, token=False)["findings"]) == 1   # комментарий - не шаг
    ci.write(path, text.replace("- make", "- ah cicd check").replace("run: make", "run: ah cicd check"))
    assert ci.ask("init", INIT, token=False)["findings"] == []


def test_every_row_has_a_job(rows):
    out = rows.ask("sync", SYNC, token=False)
    assert [record["path"] for record in out["records"]] == [rows.server.run_file]
    for row in ROWS:
        assert f"ah cicd ci {row}" in job(rows, row)
    assert "production" in job(rows, "ship") and "environment" not in job(rows, "talk")


# Модель доверия: проверяющий токенов записи не получает, задачу он читает токеном задания или комментариев, код PR доверенное задание не берет.
def test_review_job_has_no_write_token_and_no_job_takes_the_code_of_the_pr(rows):
    rows.ask("sync", SYNC, token=False)
    token = rows.server.env
    if rows.server.name == "github":
        steps = {row: run_file(rows)["jobs"][row] for row in ROWS}
        review = env_of_run(rows, "review")
        assert review[token] == "${{ github.token }}" and env_of_run(rows, "talk")[token] == "${{ secrets.GH_TOKEN }}"
        assert "AH_GIT_COMMENT_TOKEN" in review
        for item in steps.values():
            assert item["steps"][0]["with"]["ref"] == "${{ github.event.repository.default_branch }}"
            assert "contents" in item["permissions"]
        assert steps["review"]["permissions"] == {"contents": "read", "issues": "read", "pull-requests": "read"}
        assert run_file(rows)["permissions"] == {}
    else:
        assert run_file(rows)["ah-review"]["script"] == [f'env {token}="$AH_GIT_COMMENT_TOKEN" ah cicd ci review']
        assert run_file(rows)["ah-talk"]["script"] == ["ah cicd ci talk"]
        for row in ROWS:
            assert all("$CI_COMMIT_REF_PROTECTED" in rule["if"] for rule in run_file(rows)[f"ah-{row}"]["rules"])


def git_of_job(ci, row, *args, **given):
    """Output of git in the job of a row, on a machine without settings of git."""
    server = "https://hub.example.com"
    env = {"PATH": os.environ["PATH"], "HOME": str(ci.root.parent / "empty"), "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", **given}
    lines = []
    if ci.server.name == "github":
        env |= {name: value.replace("${{ github.server_url }}", server) for name, value in env_of_run(ci, row).items() if name.startswith("GIT_")}
    else:
        env |= {"CI_SERVER_URL": server, "CI_PROJECT_URL": f"{server}/team/app", "GITLAB_USER_NAME": "Ann", "GITLAB_USER_EMAIL": "ann@example.com"}
        lines = [line for line in run_file(ci)[".ah-run"]["before_script"] if line.startswith("export ")]
    script = "\n".join([*lines, 'git "$@"'])
    return subprocess.run(["sh", "-c", script, "sh", *args], cwd=ci.root, env=env, text=True, capture_output=True,
                          input="protocol=https\nhost=hub.example.com\n\n").stdout


def test_git_of_a_job_has_an_author(rows):
    rows.ask("sync", SYNC, token=False)
    for ident in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        assert "@" in git_of_job(rows, "talk", "var", ident)


# Агент получает среду задания без токена записи, поэтому входа у его git нет.
def test_git_of_a_job_has_a_login(rows):
    rows.ask("sync", SYNC, token=False)
    rows.git("remote", "add", "origin", "https://job:short@hub.example.com/team/app.git")
    assert "password=t0ken\n" in git_of_job(rows, "talk", "credential", "fill", **{rows.server.env: "t0ken"})
    assert "password=\n" in git_of_job(rows, "talk", "credential", "fill")
    assert "t0ken" not in git_of_job(rows, "talk", "config", "--list", **{rows.server.env: "t0ken"})
    if rows.server.name == "gitlab":   # адрес origin хранит токен задания, а ему push по умолчанию закрыт
        assert git_of_job(rows, "talk", "remote", "get-url", "--push", "origin") == "https://hub.example.com/team/app.git\n"


# Гейты агента судят по его хукам, а на чистой машине задания их нет. Сервер задание не меняет.
def test_job_puts_the_hooks_of_the_agent_without_a_token(rows):
    rows.ask("sync", SYNC, token=False)
    if rows.server.name == "github":
        for row in ROWS:
            steps = run_file(rows)["jobs"][row]["steps"]
            assert steps.index({"run": "ah sync"}) == steps.index({"run": "ah install"}) + 1
    else:
        assert run_file(rows)[".ah-run"]["before_script"][-2:] == ["ah install", "env -u GITLAB_TOKEN ah sync"]


# Задание dispatch и задание по расписанию исполняют только свою строку.
def test_events_choose_their_rows(github):
    github.configure(ROWS, environments=ENVIRONMENTS)
    github.ask("sync", SYNC, token=False)
    found = run_file(github)
    assert found["on"].keys() == {"pull_request_target", "issue_comment", "issues", "schedule", "workflow_dispatch", "release"}
    assert found["on"]["schedule"] == [{"cron": "0 1 * * *"}]
    assert found["on"]["workflow_dispatch"]["inputs"].keys() >= {"ah-dispatch", "ah-row", "alert"}
    assert "github.event.schedule == '0 1 * * *'" in found["jobs"]["nightly"]["if"]
    assert "'run-review'" in found["jobs"]["review"]["if"] and "'@fake'" in found["jobs"]["talk"]["if"]
    for row in ROWS:
        assert f"row == '{row}'" in found["jobs"][row]["if"]


def test_pipelines_choose_their_rows(gitlab):
    gitlab.configure(ROWS, environments=ENVIRONMENTS)
    gitlab.ask("sync", SYNC, token=False)
    for row, source in (("review", "trigger"), ("talk", "trigger"), ("nightly", "schedule"), ("hand", "web"), ("ship", "push")):
        assert f'"{source}"'.replace('"', '\\"') in job(gitlab, row)
    for row in ROWS:
        assert f'$AH_ROW == "{row}"' in json.loads(job(gitlab, row))["rules"][-1]["if"]


def test_row_that_cannot_name_a_job_is_refused(ci):
    ci.configure({"a b; id": MENTION})
    assert ci.tried("sync", SYNC, token=False).refused(3)
    assert not (ci.root / ci.server.run_file).exists()


# Токена записи у задания ревью нет, поэтому обращение его не начинает.
def test_review_by_a_mention_is_refused(ci):
    ci.configure({"row": {key: value for key, value in {**REVIEW, "on": "mention"}.items() if key != "label"}})
    result = ci.tried("sync", SYNC, token=False)
    assert result.refused(3) and "row" in result.err


def test_file_of_runs_goes_away_with_the_rows(rows, agent_files):
    assert rows.ah("sync", env=rows.env()).code in (0, 1)
    assert (rows.root / rows.server.run_file).is_file()
    rows.configure()
    rows.ah("sync", env=rows.env())
    assert not (rows.root / rows.server.run_file).exists()


def test_doctor_names_a_missing_check(ci):
    assert len(ci.doctor("ci-step")) == 1
    ci.write(ci.server.check_file, ci.ask("init", INIT)["files"][0]["content"])
    assert not ci.doctor("ci-step")


def test_doctor_names_a_file_of_runs_that_differs_from_the_rows(rows):
    assert len(rows.doctor("run-drift")) == 1
    rows.ask("sync", SYNC, token=False)
    assert not rows.doctor("run-drift")
    rows.configure({**ROWS, "more": MENTION}, environments=ENVIRONMENTS)
    assert len(rows.doctor("run-drift")) == 1
    rows.configure()
    assert len(rows.doctor("run-drift")) == 1


# --- GitHub ---

def test_doctor_compares_the_default_branch_with_the_base(github):
    github.configure(ROWS, environments=ENVIRONMENTS)
    assert not github.doctor("default-branch")
    github.server.routes["GET", ""] = {"default_branch": "develop"}
    [line] = github.doctor("default-branch")
    assert "develop" in line and "main" in line


# У токена с точными правами заголовка нет, и судить о нем нельзя.
@pytest.mark.parametrize("scopes, found", [("repo, workflow", 0), ("repo", 1), (None, 0)])
def test_doctor_names_a_token_that_may_not_write_workflows(github, scopes, found):
    github.configure(ROWS, environments=ENVIRONMENTS)
    github.server.routes["GET", ""] = (200, {"default_branch": "main"}, {"X-OAuth-Scopes": scopes} if scopes else {})
    assert len(github.doctor("actions-workflows-token")) == found


# --- GitLab ---

def writes(ci):
    return [path.rpartition("/")[2] for _, path in ci.server.sent()]


@pytest.fixture
def served(gitlab):
    """Project whose rows need a webhook, a schedule and protected branches."""
    gitlab.configure(ROWS, environments=ENVIRONMENTS)
    gitlab.write(".gitlab-ci.yml", "include:\n  - local: .gitlab/ci/ah-run.yml\n")
    return gitlab


def test_sync_makes_what_the_rows_need_once(served):
    assert served.ask("sync", SYNC)["findings"] == []
    kept = served.server.kept
    [hook], [schedule] = kept["hooks"], kept["pipeline_schedules"]
    assert "/ref/main/trigger/pipeline?token=" in hook["url"]
    assert (hook["merge_requests_events"], hook["note_events"], hook["issues_events"], hook["push_events"]) == (True, True, True, False)
    assert (schedule["cron"], schedule["ref"]) == ("0 1 * * *", "main")
    assert [(item["key"], item["value"]) for item in schedule["variables"]] == [("AH_ROW", "nightly")]
    assert {item["name"] for item in kept["protected_branches"]} == {"release/*", "hotfix/*"}
    before = writes(served)
    assert served.ask("sync", SYNC)["findings"] == []
    assert writes(served) == before


def left(ci):
    """What the kit has at the server for events and schedules."""
    kept = ci.server.kept
    return len(kept["hooks"]), len(kept["triggers"]), [item["description"] for item in kept["pipeline_schedules"]]


@pytest.fixture
def dropped(served):
    """Project whose base branch has given up its rows after a sync, with a schedule of its own."""
    served.ask("sync", SYNC)
    served.server.kept["pipeline_schedules"].append({"id": 1, "description": "ah-own", "active": True, "cron": "0 0 * * *", "ref": "main"})
    served.server.routes["GET", "pipeline_schedules/1"] = {"id": 1, "variables": []}
    served.configure()
    return served


# Расписание снятой строки запускало бы pipeline дальше.
def test_sync_takes_away_what_no_row_needs(dropped):
    assert len(dropped.doctor("leftovers")) == 1
    assert dropped.ask("sync", SYNC)["findings"] == []
    assert left(dropped) == (0, 0, ["ah-own"])
    assert not dropped.doctor("leftovers")


# Файл запусков убирает и разработчик без токена, и команда, которой сервер отказал.
def test_what_is_left_at_the_server_goes_with_the_next_sync(dropped):
    routes = dropped.server.routes
    assert len(dropped.ask("sync", SYNC, token=False)["findings"]) == 1
    [hook] = dropped.server.kept["hooks"]
    remove = routes["DELETE", f"hooks/{hook['id']}"]
    routes["DELETE", f"hooks/{hook['id']}"] = (502, {})
    assert len(dropped.ask("sync", SYNC)["findings"]) == 1
    routes["DELETE", f"hooks/{hook['id']}"] = remove
    assert dropped.ask("sync", SYNC)["findings"] == []
    assert left(dropped) == (0, 0, ["ah-own"])


# Вебхук и расписания одни на команду, их строки - в базовой ветке.
def test_only_the_base_branch_takes_away(dropped):
    dropped.git("switch", "-qc", "feature/x")
    dropped.commit("work")
    before = left(dropped)
    dropped.ask("sync", SYNC)
    assert left(dropped) == before and not dropped.doctor("leftovers")


# Строки уже влиты, а рабочая копия о них еще не знает.
def test_stale_base_branch_takes_nothing_away(dropped):
    before = left(dropped)
    dropped.server.routes["GET", "repository/branches/main"] = {"commit": {"id": "f" * 40}}
    assert len(dropped.ask("sync", SYNC)["findings"]) == 1
    dropped.server.routes["GET", "repository/branches/main"] = {"commit": {"id": dropped.git("rev-parse", "HEAD").strip()}}
    dropped.write(".ah/config.yaml", (dropped.root / ".ah" / "config.yaml").read_text(encoding="utf-8") + "\n")
    dropped.ask("sync", SYNC)
    assert left(dropped) == before


# Проекту без строк от сервера ничего не нужно, а у снявшего строки остается вебхук.
@pytest.mark.parametrize("route", ["triggers", "repository/branches/main"])
def test_refusal_is_named_only_when_rows_go_away(dropped, route):
    dropped.server.routes["GET", route] = (403, {"message": "forbidden"})
    assert ["403" in finding["message"]["text"] for finding in dropped.ask("sync", SYNC)["findings"]] == [True]
    assert dropped.ask("sync", SYNC)["findings"] == [] and not dropped.doctor("leftovers")


# О сбое сервера говорится и тогда, когда файла запусков уже нет.
def test_failure_of_the_server_is_not_an_empty_server(dropped):
    dropped.server.routes["GET", "triggers"] = (502, {})
    for _ in range(2):
        assert len(dropped.ask("sync", SYNC)["findings"]) == 1
    assert len(dropped.doctor("leftovers")) == 1


# Конфиг берется из основного клона, поэтому с базой сверяется он, а не рабочая копия рядом.
def test_fresh_copy_beside_a_stale_clone_takes_nothing_away(dropped):
    copy = dropped.root.parent / "copy"
    dropped.git("worktree", "add", "-q", "-b", "feature/y", str(copy))
    dropped.git("-C", str(copy), "commit", "-q", "--allow-empty", "-m", "rows")
    dropped.server.routes["GET", "repository/branches/main"] = {"commit": {"id": dropped.git("-C", str(copy), "rev-parse", "HEAD").strip()}}
    before = left(dropped)
    result = dropped.machine.ah("call", "cicd.sync", cwd=copy, input=json.dumps(SYNC), env=dropped.env())
    assert result.code == 0 and left(dropped) == before


def test_removal_of_files_leaves_the_server_to_the_team(served):
    served.ask("sync", SYNC)
    before = left(served)
    served.ask("sync", {**SYNC, "remove": True})
    assert left(served) == before


# Чужой токен GitLab отдает обрезанным, и вебхук по нему не узнать.
def test_webhook_of_another_maintainer_is_named(dropped):
    dropped.server.kept["triggers"][0]["token"] = "ffff"
    [finding] = dropped.ask("sync", SYNC)["findings"]
    assert "robot" in finding["message"]["text"] and left(dropped)[0] == 1


# Вебхук проекта на тот же адрес - чужой.
def test_sync_leaves_the_webhook_of_the_project(served):
    own = {"id": 1, "url": f"{served.url}/api/v4/projects/3/ref/main/trigger/pipeline?token=own", "push_events": True}
    served.server.kept["hooks"].append(own)
    assert served.ask("sync", SYNC)["findings"] == []
    assert len(served.server.kept["hooks"]) == 2 and not [path for method, path in served.server.sent("PUT") if "hooks" in path]


# Обрыв после первого запроса: повтор доводит начатое и второго объекта не заводит.
@pytest.mark.parametrize("broken", ["hooks", "pipeline_schedules", "variables"])
def test_sync_after_a_break_goes_on(served, broken):
    routes = served.server.routes
    if broken == "variables":
        keep = routes["POST", "pipeline_schedules"]

        def lost(query, body):
            answer = keep(query, body)
            routes["LATER", ""] = routes["POST", f"pipeline_schedules/{answer[1]['id']}/variables"]
            routes["POST", f"pipeline_schedules/{answer[1]['id']}/variables"] = (502, {})
            return answer
        routes["POST", "pipeline_schedules"] = lost
    else:
        keep = routes["POST", broken]
        routes["POST", broken] = lambda query, body: (keep(query, body), (502, {}))[1]
    assert served.ask("sync", SYNC)["findings"]
    if broken == "variables":
        [schedule] = served.server.kept["pipeline_schedules"]
        routes["POST", f"pipeline_schedules/{schedule['id']}/variables"] = routes["LATER", ""]
    else:
        routes["POST", broken] = keep
    assert served.ask("sync", SYNC)["findings"] == []
    assert [len(served.server.kept[kind]) for kind in ("hooks", "triggers", "pipeline_schedules", "protected_branches")] == [1, 1, 1, 2]
    assert len(served.server.kept["pipeline_schedules"][0]["variables"]) == 1


# ah sync запускает и разработчик без токена, о сервере ему скажет ah doctor.
def test_sync_without_a_token_says_nothing_and_without_rights_names_what_is_left(served):
    assert served.ask("sync", SYNC, token=False)["findings"] == []
    assert not served.server.requests
    served.server.routes["GET", "hooks"] = (403, {"message": "forbidden"})
    [finding] = served.ask("sync", SYNC)["findings"]
    assert "403" in finding["message"]["text"]
    assert served.server.kept["pipeline_schedules"]


def test_file_of_the_project_has_to_include_the_runs(gitlab):
    gitlab.configure(ROWS, environments=ENVIRONMENTS)
    gitlab.write(".gitlab-ci.yml", "build:\n  script: [make]\n")
    [found] = gitlab.ask("sync", SYNC, token=False)["findings"]
    # Подключение маской проверка не видит, и находка остановила бы задание самого ah-run.yml.
    assert found["level"] == "note" and len(gitlab.doctor("include")) == 1
    gitlab.write(".gitlab-ci.yml", "include: [{local: /.gitlab/ci/ah-run.yml}]\n")
    assert not gitlab.ask("sync", SYNC, token=False)["findings"] and not gitlab.doctor("include")


def test_doctor_names_what_the_server_lacks(served):
    assert [len(served.doctor(check)) for check in ("protected-branches", "schedule", "webhook")] == [2, 1, 1]
    served.ask("sync", SYNC)
    for check in ("protected-branches", "schedule", "webhook"):
        assert not served.doctor(check)
        [line] = served.doctor(check, token=False)
        assert "GITLAB_TOKEN" in line
    served.server.kept["pipeline_schedules"][0]["active"] = False
    assert len(served.doctor("schedule")) == 1


def test_server_is_not_asked_without_rows(ci):
    for check in ("default-branch", "actions-workflows-token", "protected-branches", "schedule", "webhook", "leftovers", "include", "run-drift"):
        assert not ci.doctor(check, token=False)
    own = {"github": "/rules/branches/main", "gitlab": ""}[ci.server.name]   # защиту ветки проверяет расширение git
    assert {path for _, path, _, _ in ci.server.requests} <= {ci.server.prefix + own}
