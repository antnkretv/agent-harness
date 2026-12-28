"""Acceptance gates of the agents module over the traces hooks and transcripts leave."""

import json
from datetime import datetime, timezone

import pytest

from tests.engine.conftest import agent
from tests.engine.test_hooks import bound, hook
from tests.modules.agents.conftest import BEFORE, LATER

COMMANDS, READ, PARALLEL = "agents/evidence-commands", "agents/evidence-read", "agents/parallel"


def ran(agents, command, code=0, **fields):
    told = {"output": ""} if code is None else {"exitCode": code}
    agents.tell("tool.after", tool="shell", input={"command": command}, **told, **fields)


def works(agents, *names):
    """Subagents start one after another, then all of them finish."""
    for event in ("subagent.start", "subagent.stop"):
        for name in names:
            agents.tell(event, subagent=name)


def edit(path, time=LATER, **fields):
    return {"tool": "edit", "input": {"path": path}, "time": time, **fields}


# Длинную команду журнал хранит ссылкой. Код None - команду прервали или она ушла в фон.
@pytest.mark.parametrize("command, code", [("make test", 1), (f"make {'x' * 3000}", 1), ("make test", None)], ids=["short", "long", "unknown code"])
def test_last_run_of_the_command_of_the_evidence_has_its_exit_code(agents, command, code):
    agents.step(COMMANDS)
    report = {"requirements": [{"id": 1, "status": "done", "evidence": [{"kind": "command", "command": command, "exitCode": 0}]}]}
    assert agents.rejected(**report)
    ran(agents, command)
    ran(agents, command, code)
    assert agents.rejected(**report)
    ran(agents, command)
    assert not agents.rejected(**report)


# Вызовы субагента расшифровка отдает после вызовов сессии, даже если он запускал команду раньше.
def test_last_run_in_a_transcript_is_the_latest_one(agents):
    agents.step(COMMANDS)
    agents.manifest("agents.fake", capabilities={"hooks": {"events": {"tool.after": None}}})
    call = {"tool": "Bash", "input": {"command": "make test"}}
    report = {"requirements": [{"id": 1, "status": "done", "evidence": [{"kind": "command", "command": "make test", "exitCode": 0}]}]}
    earlier = "2998-01-01T00:00:00Z"
    agents.transcript({**call, "exitCode": 1, "time": LATER}, {**call, "exitCode": 0, "time": earlier, "subagent": "a"})
    assert agents.rejected(**report)
    agents.transcript({**call, "exitCode": 0, "time": LATER}, {**call, "exitCode": 1, "time": earlier, "subagent": "a"})
    assert not agents.rejected(**report)


# Следующий круг ревью читает одну разницу с прошлым.
@pytest.mark.parametrize("gate, again", [(COMMANDS, True), (READ, False)])
def test_step_run_again_needs_new_commands_and_keeps_its_reads(agents, gate, again):
    agents.workflow("t-step", {"main": [agent("t-step.main/work", gate)],
                               "check": [{"id": "ready", "uses": "shell", "with": {"run": "test -f .ah/ready.txt"}}]},
                    [{"id": "main"}, {"id": "check", "onFailure": "main"}])
    agents.git("switch", "-qC", "task")
    bound(agents, "t-step")
    agents.write("notes.txt", "note\n")
    report = {"requirements": [{"id": 1, "status": "done", "evidence": [{"kind": "command", "command": "make test", "exitCode": 0}]}]}
    assert agents.rejected(**report)
    ran(agents, "make test")
    agents.tell("file.read", path="notes.txt")
    assert not agents.rejected(**report)
    assert bool(agents.rejected(**report)) == again


def test_changed_and_named_files_are_read(agents):
    agents.write("docs/a.md", "a\n")
    agents.commit("docs")
    agents.step({"gate": READ, "params": {"files": ["docs/*.md"]}})
    agents.write("notes.txt", "note\n")
    found = agents.rejected()
    assert "notes.txt" in found and "docs/a.md" in found and "README.md" not in found
    ran(agents, "git add notes.txt docs/a.md")
    assert agents.rejected() == found
    agents.tell("file.read", path=str(agents.root / "notes.txt"))
    agents.tell("file.read", path="docs/a.md", subagent="sub-1")
    assert not agents.rejected()


def test_step_that_changes_nothing_reads_the_change_of_the_task(agents):
    agents.git("switch", "-qc", "task")
    agents.write("notes.txt", "note\n")
    agents.commit("notes")
    agents.step(READ)
    assert "notes.txt" in agents.rejected()


def test_skill_of_the_run_is_read(agents):
    agents.write("tools/lint/SKILL.md", "lint\n")
    skill = {"id": "lint", "path": "tools/lint/SKILL.md", "hash": "0" * 64}
    agents.write(".ah/registry.yaml", json.dumps({"schema": 2, "accepted": None, "skills": [skill]}))
    agents.commit("skill")
    agents.step({"gate": READ, "params": {"skill": True}}, skill="lint")
    assert "tools/lint/SKILL.md" in agents.rejected()
    agents.tell("file.read", path="tools/lint/SKILL.md")
    assert not agents.rejected()


def test_agent_without_reads_shows_them_by_its_commands(agents):
    agents.manifest("agents.fake", capabilities={"hooks": {"events": {"file.read": None}}})
    agents.step(READ)
    agents.write("notes.txt", "note\n")
    assert "notes.txt" in agents.rejected()
    ran(agents, "cat notes.txt")
    assert not agents.rejected()


# Инструмент чтения агент называет по-своему.
def test_agent_without_hooks_of_its_tools_shows_reads_by_its_transcript(agents):
    agents.step(READ)
    agents.write("notes.txt", "note\n")
    agents.manifest("agents.fake", capabilities={"hooks": {"events": {"file.read": None, "tool.after": None}}})
    assert "notes.txt" in agents.rejected()
    agents.transcript({"tool": "Read", "input": {"file_path": str(agents.root / "notes.txt")}, "time": LATER})
    assert not agents.rejected()


def test_parallel_step_needs_a_subagent(agents):
    agents.step(PARALLEL, parallel="2")
    assert PARALLEL in agents.rejected()
    works(agents, "a", "b")
    assert not agents.rejected()


def test_files_of_a_parallel_step_are_edited_by_subagents(agents):
    agents.step(PARALLEL, parallel="max")
    works(agents, "a")
    agents.transcript(edit("notes.txt"))
    assert "notes.txt" in agents.rejected()
    agents.transcript(edit("notes.txt", subagent="a"), edit("notes.txt", BEFORE), edit("/tmp/report.json"))
    assert not agents.rejected()


def test_new_value_does_not_judge_the_work_before_it(agents):
    value = "${{ .inputs.parallel }}"
    given = {"parallel": {"type": "string", "default": "0"}}
    agents.workflow("t-step", {"main": {"inputs": given, "steps": [agent("t-step.main/work", PARALLEL, parallel=value)]}},
                    [{"id": "main", "with": {"parallel": value}}], inputs=given)
    bound(agents, "t-step")
    agents.transcript(edit("notes.txt", datetime.now(timezone.utc).isoformat()))
    assert agents.ah("workflow", "run", "t-step", "--parallel", "2").code == 0
    works(agents, "a")
    assert not agents.rejected()


def test_work_of_a_session_without_a_transcript_is_not_accepted(agents):
    code = agents.fake("agents.fake") / "ext.py"
    path = "{request['action']}"
    code.write_text(code.read_text(encoding="utf-8").replace(path, path + "{request['input'].get('session', '')}"), encoding="utf-8")
    agents.reply("agents.fake", "transcripts1", {"status": "success", "data": {"calls": [], "subagents": []}})
    agents.reply("agents.fake", "transcripts2", {"status": "error", "cause": "no transcript of s2"})
    agents.step(PARALLEL, parallel="2")
    bound(agents, "t-step", "s2")
    for event in ("subagent.start", "subagent.stop"):
        hook(agents, {"event": event, "subagent": "a"}, "s2")
    agents.report(agents.attempt())
    assert "no transcript of s2" in agents.data("engine/run.blocked")[-1]["reason"]


# Агент запрет запуска не исполнил, и субагент отработал.
def test_more_subagents_at_once_than_the_limit(agents):
    agents.step(PARALLEL, parallel="1")
    works(agents, "a")
    works(agents, "b", "c")
    assert PARALLEL in agents.rejected()


# Запуск из терминала: хуки о нем молчат.
def test_run_without_a_session_is_judged_by_the_transcript(agents):
    agents.workflow("t-step", {"main": [agent("t-step.main/work", PARALLEL, parallel="2")]})
    agents.start("t-step")
    assert PARALLEL in agents.rejected()
    agents.reply("agents.fake", "transcript", {"status": "failure", "findings": [{"ruleId": "t/none", "message": {"text": "none"}}]})
    assert not agents.rejected()
    assert [skipped["gate"] for skipped in agents.data("engine/gate.skipped")] == [PARALLEL]   # транскрипта нет


# Команду, которая продолжает запуск после обрыва, зовет и живая сессия.
def test_subagent_that_outlived_a_new_call_of_the_run_counts(agents):
    agents.step(PARALLEL, parallel="1")
    agents.tell("subagent.start", subagent="a")
    bound(agents, "t-step")
    works(agents, "b")
    agents.tell("subagent.stop", subagent="a")
    assert PARALLEL in agents.rejected()


def test_denied_start_is_not_work_after_a_break(agents):
    agents.step(PARALLEL, parallel="1")
    for event, name in (("start", "a"), ("start", "b"), ("stop", "a"), ("start", "c")):
        agents.tell(f"subagent.{event}", subagent=name)
    bound(agents, "t-step")
    works(agents, "d")
    assert not agents.rejected()


def test_step_without_parallel_work_has_no_subagents(agents):
    agents.step(PARALLEL, parallel="0")
    works(agents, "a")
    assert PARALLEL in agents.rejected()


@pytest.mark.parametrize("given, parallel", [({}, True), ({"parallel": "2"}, False)])
def test_parallel_work_is_not_judged_without_the_parameter_or_the_capability(agents, given, parallel):
    agents.manifest("agents.fake", capabilities={"parallel": parallel})
    agents.step(PARALLEL, **given)
    assert not agents.rejected()


@pytest.mark.parametrize("gate", [COMMANDS, READ, PARALLEL])
def test_outside_a_run_there_is_nothing_to_judge(agents, gate):
    agents.write("notes.txt", "note\n")
    assert agents.ah("gate", gate).code == 0
