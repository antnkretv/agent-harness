"""Session of an agent CLI that a headless step runs: the CLI of agents.fake calls the hooks and reports like a real one."""

import json

import pytest

from engine.api import workflows
from tests.conftest import AGENTS_FAKE, LAUNCHER, SRC, write_extension
from tests.engine.conftest import DENY_SECRET, DONE_GATE, agent

# Окружение каждого вызова CLI остается в файле: с ним тест шлет хук процесса, который пережил свой шаг.
CLI = f"""\
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

attempt, number = sys.argv[1], int(sys.argv[2])
Path(f".fake/env-{{number}}.json").write_text(json.dumps(dict(os.environ)))


def ah(*args, given, env=None):
    done = subprocess.run([sys.executable, "-c", {LAUNCHER.format(src=str(SRC))!r}, *args], input=json.dumps(given),
                          text=True, capture_output=True, env=env)
    with open(".fake/said.jsonl", "a") as out:
        out.write(json.dumps([given.get("session"), done.returncode, done.stdout]) + "\\n")
    return done


def hook(session, event, env=None, **fields):
    ah("agents", "hook", "fake", event, given={{"agent": "fake", "session": session, "event": event, **fields}}, env=env)


def read(session, env=None):
    hook(session, "tool.before", env, tool="Read", input={{"path": "secret.txt"}})


def report(attempt):
    ah("workflow", "report", attempt, given={{"attempt": attempt}})


def done():
    Path("done.txt").write_text("ok")


"""

RUN = """\
import json
import subprocess
import sys
from pathlib import Path

request = json.load(sys.stdin)
given = request["input"]
if request["action"] == "run":
    number = len(list(Path(".fake").glob("env-*.json"))) + 1
    done = subprocess.run([sys.executable, ".fake/cli.py", given["attempt"], str(number)], stdout=sys.stderr)
    data = {"exitCode": done.returncode, "session": f"s{number}"}
elif request["action"] == "parse-hook":
    data = given["payload"]
else:
    data = {"stdout": json.dumps(given["decision"]), "exitCode": 0}
print(json.dumps({"status": "success", "data": data}))
"""


@pytest.fixture
def ci(flow, in_project):
    """t-flow project of a CI job: agents.fake runs .fake/cli.py and denies reading secret.txt."""
    path = flow.fake("agents.fake")
    write_extension(path, {**AGENTS_FAKE, "hooks": {"deny-secret": {"event": "tool.before"}}})
    (path / "ext.py").write_text(RUN, encoding="utf-8")
    (path / "hooks").mkdir()
    (path / "hooks" / "deny_secret.py").write_text(DENY_SECRET, encoding="utf-8")
    return flow


def cli(project, text):
    """Sets what the CLI of the agent does."""
    project.write(".fake/cli.py", CLI + text)


def denied(project):
    """Sessions whose reading of secret.txt the hook has denied."""
    said = [json.loads(line) for line in (project.root / ".fake" / "said.jsonl").read_text(encoding="utf-8").splitlines()]
    return [session for session, _, out in said if '"deny"' in out]


def bound(project):
    return [data["session"] for data in project.data("engine/session.bound")]


def test_session_of_the_cli_leads_the_run_from_its_first_event(ci):
    cli(ci, "read('s1'); done(); report(attempt)")
    assert workflows.start("t-flow", {}, source="ci:job", attended=False) == "succeeded"
    assert denied(ci) == ["s1"]
    assert [event["type"] for event in ci.events("engine/session.bound", "engine/hook.denied", "engine/agent.report.accepted")] == [
        "engine/session.bound", "engine/hook.denied", "engine/agent.report.accepted"]
    assert bound(ci) == ["s1"]


# Отклоненный отчет дает той же сессии новое задание, а переменная у нее и у вложенного агента прежняя.
def test_agent_the_cli_starts_does_not_take_the_run(ci):
    cli(ci, """
read('s1'); read('nested'); report(attempt)
read('nested'); read('s1'); done()
events = map(json.loads, ah('workflow', 'log', 'show', given={}).stdout.splitlines())
report([event['data']['attempt'] for event in events if event['type'] == 'engine/agent.task.assigned'][-1])
""")
    assert workflows.start("t-flow", {}, source="ci:job", attended=False) == "succeeded"
    assert denied(ci) == ["s1", "s1"]
    assert len(ci.events("engine/agent.report.rejected")) == 1
    assert bound(ci) == ["s1"]


def test_one_of_the_sessions_that_begin_at_once_leads_the_run(ci):
    cli(ci, """
with ThreadPoolExecutor() as pool:
    list(pool.map(read, ['a', 'b', 'c']))
    done()
    parallel = [pool.submit(read, name) for name in 'abc']
    report(attempt)
""")
    assert workflows.start("t-flow", {}, source="ci:job", attended=False) == "succeeded"
    [leader] = bound(ci)
    assert set(denied(ci)) == {leader}


def test_run_goes_to_the_session_of_each_new_cli(ci):
    gate = {"done-file": {"run": DONE_GATE, "format": "exit-code"}}
    ci.workflow("t-two", {"main": {"gates": gate, "steps": [
        {**agent("t-two.main/first", "t-two.main/done-file"), "retry": 1}, agent("t-two.main/second", "t-two.main/done-file")]}})
    cli(ci, """
if number > 1:
    read('late', json.loads(Path(f'.fake/env-{number - 1}.json').read_text()))
read(f's{number}')
if number > 2:
    done()
    report(attempt)
""")
    assert workflows.start("t-two", {}, source="ci:job", attended=False) == "blocked"
    assert bound(ci) == ["s1", "s2"]
    assert ci.ah("workflow", "resume").code == 0
    assert ci.events("engine/run.finished")
    assert bound(ci) == denied(ci) == ["s1", "s2", "s3", "s4"]
    left = json.loads((ci.root / ".fake" / "env-4.json").read_text(encoding="utf-8"))
    late = {"agent": "fake", "session": "late", "event": "tool.before", "tool": "Read", "input": {"path": "secret.txt"}}
    assert ci.ah("agents", "hook", "fake", "tool.before", input=json.dumps(late), env=left).out == ""
    assert bound(ci) == ["s1", "s2", "s3", "s4"]
