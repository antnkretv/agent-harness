"""notify.slack: a journal event becomes a message of the bot."""

import json
import time
from typing import Any

import pytest

from tests.conftest import AGENTS_FAKE, VERSION, Project, Result

API = "https://slack.com/api/"
TOKEN = {"SLACK_BOT_TOKEN": "xoxb-secret"}
EVENT = {"time": "2026-12-26T10:00:00.000Z", "run": "0b8e6c1e-6a52-4c1c-9d0f-2f6a4c1f7a11", "type": "release/release.failed",
         "version": 1, "source": "local", "branch": "release/2.0.0", "data": {"version": "2.0.0", "reason": "see [the **log**](https://ci.example.com/1) <!channel>"}}


# Адрес API - константа расширения, поэтому тест меняет его в копии выпуска своей машины.
@pytest.fixture
def slack(project: Project, product: Any) -> Any:
    """Connects the project to a Slack that gives the answer, returns the messages it has got."""
    def connect(answer: Any = None) -> list[tuple[dict[str, str], dict[str, Any]]]:
        messages: list[tuple[dict[str, str], dict[str, Any]]] = []

        def reply(method: str, path: str, headers: dict[str, str], body: bytes) -> tuple[int, dict[str, str], bytes]:
            assert (method, path) == ("POST", "/chat.postMessage")
            messages.append((headers, json.loads(body)))
            told = answer() if answer else {"ok": True, "ts": f"{len(messages)}.0"}
            return 200, {}, json.dumps(told).encode()

        url, _ = product(reply)
        code = project.machine.cache / "kit" / VERSION / "modules/notify/extensions/slack/notify_slack/__init__.py"
        text = code.read_text(encoding="utf-8")
        assert API in text
        code.write_text(text.replace(API, f"{url}/"), encoding="utf-8")
        return messages

    project.manifest(AGENTS_FAKE["id"], requires=["notify.send"])
    project.config({"notify": {"slack": {"channel": "#dev", "channels": {EVENT["type"]: "#releases"}}}})
    return connect


def call(project: Project, env: dict[str, str] = TOKEN, **event: Any) -> Result:
    """Calls notify.send."""
    given = {"event": {**EVENT, **event}, "text": event.get("type", EVENT["type"])}
    return project.ah("call", "notify.send", input=json.dumps(given), env={"AH_EXTENSION": AGENTS_FAKE["id"], **env})


def send(project: Project, **event: Any) -> dict[str, Any]:
    """Result of notify.send."""
    result = call(project, **event)
    assert result.out, result.err
    answer: dict[str, Any] = json.loads(result.out)
    return answer


def test_message_goes_to_the_channel_of_the_event_in_the_markup_of_slack(project, slack):
    messages = slack()
    assert send(project) == {"status": "success", "data": {"target": "1.0"}}
    send(project, type="engine/run.blocked")
    (headers, first), (_, second) = messages
    assert headers["Authorization"] == f"Bearer {TOKEN['SLACK_BOT_TOKEN']}"
    assert [first["channel"], second["channel"]] == ["#releases", "#dev"]
    assert first["text"].startswith(f"*:x: {EVENT['type']}*") and EVENT["branch"] in first["text"]
    assert "<https://ci.example.com/1|the *log*> &lt;!channel&gt;" in first["text"]


# Конфиг и содержимое файлов движок кладет в свои события для журнала. Те же имена в событии проекта - его данные.
def test_only_engine_events_lose_their_config_and_files(project, slack):
    messages = slack()
    data = {"config": "one", "snapshot": "two", "files": "three", "url": "four"}
    for type_ in ("engine/run.started", "t-flow/deployed"):
        send(project, type=type_, data=data)
    assert [[value in message["text"] for value in data.values()] for _, message in messages] == [[False, False, False, True], [True] * 4]


def test_refusal_of_slack_is_an_error_with_its_cause(project, slack):
    messages = slack(lambda: {"ok": False, "error": "not_in_channel"})
    result = call(project)
    assert result.refused(3) and "not_in_channel" in result.err
    assert len(messages) == 1


def test_without_a_token_the_event_is_skipped(project, slack):
    messages = slack()
    assert send(project, env={}) == {"status": "failure", "findings": []}
    assert not messages


# На все расширения маршрута у события 10 секунд: одно молчащее не должно занять их целиком.
def test_silent_slack_leaves_time_to_the_other_extensions(project, slack):
    slack(lambda: time.sleep(9))
    started = time.monotonic()
    assert call(project).refused(3)
    assert time.monotonic() - started < 8


def workflow(project: Project, *stages: str) -> None:
    """Workflow t-flow whose stages run the file of their name."""
    project.write(".ah/workflows/t-flow/workflow.yaml",
                  json.dumps({"name": "t-flow", "version": 1, "stages": [{"id": stage} for stage in stages]}))
    for stage in stages:
        project.write(f".ah/workflows/t-flow/stages/{stage}/stage.yaml",
                      json.dumps({"steps": [{"id": "a", "uses": "shell", "with": {"run": f"./{stage}"}}]}))
    project.commit("t-flow")


def allow(project: Project, stage: str) -> None:
    """Lets a stage pass."""
    project.write(stage, "#!/bin/sh\n").chmod(0o755)


def test_messages_of_a_run_go_to_the_thread_of_their_channel(project, slack):
    messages = slack()
    types = ("engine/run.started", "engine/stage.finished", "engine/run.finished")
    project.config({"notify": {"slack": {"channel": "#dev", "channels": {types[1]: "#stages"}}, **{type_: ["slack"] for type_ in types}}})
    allow(project, "one")
    workflow(project, "one")
    done = project.ah("workflow", "run", "t-flow", env=TOKEN)
    assert done.code == 0, done.err
    assert [(message["channel"], message.get("thread_ts")) for _, message in messages] == \
        [("#dev", None), ("#stages", None), ("#dev", "1.0")]


# Slack ждет корень треда, а не ответ в нем. Второй этап видит только ответ о снятии блокировки.
def test_reply_keeps_the_root_of_the_thread(project, slack):
    messages = slack()
    project.config({"notify": {"slack": {"channel": "#dev"}, "engine/run.blocked": ["slack"], "engine/run.unblocked": ["slack"]}})
    workflow(project, "one", "two")
    project.ah("workflow", "run", "t-flow", env=TOKEN)
    allow(project, "one")
    project.ah("workflow", "resume", env=TOKEN)
    assert [message.get("thread_ts") for _, message in messages] == [None, "1.0", "1.0"]
