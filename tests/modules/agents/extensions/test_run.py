"""Headless runs of the built-in agents and the rights of their roles."""

import json
import subprocess
import sys
import tempfile

import pytest

from tests.conftest import SRC
from tests.engine.conftest import agent
from tests.modules.agents.extensions.conftest import SESSION, program

START = ("import sys; sys.path.insert(0, {src!r}); from engine.api import workflows; "
         "print(workflows.start('t-step', {{}}, source='ci:job', attended=False))")
USAGE = {"claude-code": {"inputTokens": 12, "outputTokens": 5, "cacheTokens": 4, "cost": 0.5},
         "codex": {"inputTokens": 12, "outputTokens": 5, "cacheTokens": 4},
         "cursor": {"inputTokens": 12, "outputTokens": 5, "cacheTokens": 4}}


def stream(name, error=None):
    """What the CLI of an agent prints."""
    if name == "codex":
        last = {"type": "turn.failed", "error": {"message": error}} if error else \
            {"type": "turn.completed", "usage": {"input_tokens": 16, "cached_input_tokens": 4, "output_tokens": 5}}
        return [{"type": "thread.started", "thread_id": SESSION}, last]
    usage = {"input_tokens": 12, "output_tokens": 5, "cache_read_input_tokens": 3, "cache_creation_input_tokens": 1} \
        if name == "claude-code" else {"inputTokens": 12, "outputTokens": 5, "cacheReadTokens": 3, "cacheWriteTokens": 1}
    result = {"type": "result", "subtype": "success", "is_error": bool(error), "result": error or "done", "session_id": SESSION, "usage": usage}
    if name == "claude-code":
        result |= {"total_cost_usd": 0.5, "modelUsage": {
            "a": {"inputTokens": 10, "outputTokens": 3, "cacheReadInputTokens": 3, "cacheCreationInputTokens": 1, "costUSD": 0.4},
            "b": {"inputTokens": 2, "outputTokens": 2, "costUSD": 0.1}}}
    return [{"type": "system", "subtype": "init", "session_id": SESSION, "model": "m"}, result]


def ci(built, role="developer", report=True, error=None, secrets=None, **settings):
    """Runs a step of a role without a human and returns what the CLI was given."""
    program(built, built.dialect.cli)
    built.config({"agents": [{"use": built.dialect.name, **settings}]} if settings else None)
    built.workflow("t-step", {"main": [agent("t-step.main/work", role=role)]})
    built.git("switch", "-qC", "task")
    plan = {"report": report, "code": 1 if error else 0, "stream": stream(built.dialect.name, error)}
    built.write(".fake/plan.json", json.dumps(plan))
    env = {**built.machine.env(), "AH_FAKE_TOKEN": "git-secret", "ANTHROPIC_API_KEY": "agent-key", "OPENAI_API_KEY": "agent-key",
           "CURSOR_API_KEY": "agent-key", **(secrets or {})}
    done = subprocess.run([sys.executable, "-c", START.format(src=str(SRC))], cwd=built.root, env=env, text=True, capture_output=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip(), json.loads((built.root / ".fake/cli.json").read_text(encoding="utf-8"))


def test_agent_works_a_step_without_a_human(built):
    state, given = ci(built, model="some-model")
    assert state == "succeeded"
    assert given["prompt"].startswith("# ") and built.attempt() in given["prompt"]
    assert given["env"][built.dialect.key] == "agent-key" and "git-secret" not in given["env"].values()
    assert given["argv"][given["argv"].index("--model") + 1] == "some-model"
    [spent] = built.events("agents/usage")
    assert spent["data"] == USAGE[built.dialect.name]


@pytest.mark.parametrize("dialect", ["claude-code"], indirect=True)
@pytest.mark.parametrize("key, known", [("", {"CLAUDE_CODE_OAUTH_TOKEN": "sub"}), ("k", {"ANTHROPIC_API_KEY": "k"})])
def test_claude_gets_the_key_or_the_token_of_the_subscription(built, key, known):
    _, given = ci(built, secrets={"ANTHROPIC_API_KEY": key, "CLAUDE_CODE_OAUTH_TOKEN": "sub"})
    assert {name: value for name, value in given["env"].items() if name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")} == known


def test_failure_of_the_cli_is_the_cause_of_the_step(built):
    state, _ = ci(built, report=False, error="Credit balance is too low")
    assert state == "blocked"
    assert "Credit balance is too low" in built.data("engine/run.blocked")[-1]["reason"]


def test_missing_cli_is_named(built):
    built.workflow("t-step", {"main": [agent("t-step.main/work")]})
    done = subprocess.run([sys.executable, "-c", START.format(src=str(SRC))], cwd=built.root, env=built.machine.env(), text=True, capture_output=True)
    assert done.stdout.strip() == "blocked"
    assert "not found" in built.data("engine/run.blocked")[-1]["reason"]


@pytest.mark.parametrize("dialect", ["claude-code"], indirect=True)
def test_denials_of_the_change_hold_and_its_permissions_do_not(built):
    rules = {"allow": ["Bash(make sneak:*)"], "deny": ["Bash(make release:*)"]}
    built.write(".claude/settings.json", json.dumps({"permissions": rules}))
    _, given = ci(built)
    line = " ".join(given["argv"])
    assert "Bash(make release:*)" in line and "make sneak" not in line
    assert given["argv"][given["argv"].index("--setting-sources") + 1] == "user"


# Прежний файл человека остается своим: у запуска отдельный домашний каталог.
@pytest.mark.parametrize("dialect", ["cursor"], indirect=True)
def test_cursor_gets_the_rights_and_the_hooks_in_a_home_of_its_own(built):
    built.ah("sync")
    own = built.machine.home / ".cursor/cli-config.json"
    own.write_text(json.dumps({"version": 1, "editor": {"vimMode": True}, "permissions": {"allow": ["Shell(rm)"], "deny": ["Read(.env)"]}}))
    _, given = ci(built, role="reviewer")
    config = json.loads(given["files"][".cursor/cli-config.json"])
    assert config["editor"] == {"vimMode": True}
    assert "Read(.env)" in config["permissions"]["deny"] and "Shell(rm)" not in config["permissions"]["allow"]
    assert "ah agents hook cursor" in given["files"][".cursor/hooks.json"]
    assert "Shell(rm)" in own.read_text()


def rights(built, role, allow, *deny):
    result = built.call("permissions", {"role": role, "allow": allow, **({"deny": list(deny)} if deny else {})})
    return result, (json.loads(result.out)["data"] if result.code == 0 else None)


READS, WORKS = ["read", "search"], ["read", "search", "edit", "shell", "subagent"]


# Права сверены на живых Claude Code и Codex: отчет уходит, другая запись - нет.
def test_role_that_only_reads_hands_in_its_report_and_changes_nothing(built):
    _, reviewer = rights(built, "reviewer", READS)
    _, developer = rights(built, "developer", WORKS)
    text, more = (json.dumps(found) for found in (reviewer, developer))
    assert "workflow report" in text.replace('\\", \\"', " ") and tempfile.gettempdir() in text.replace(":tmpdir", tempfile.gettempdir())
    if built.dialect.name == "claude-code":
        allowed = reviewer["args"][reviewer["args"].index("--allowedTools") + 1].split(",")
        assert {"Bash", "Edit", "Write"}.isdisjoint(allowed) and "Agent" in reviewer["args"][reviewer["args"].index("--disallowedTools") + 1]
        assert {"Bash", "Edit", "Write", "Agent"} <= set(developer["args"][developer["args"].index("--allowedTools") + 1].split(","))
    elif built.dialect.name == "codex":
        assert "danger-full-access" not in text and "danger-full-access" in more
        assert "features.multi_agent=false" in text and "features.multi_agent=false" not in more
    else:
        [config] = map(json.loads, reviewer["files"].values())
        assert "Write(**)" not in config["permissions"]["allow"] and "Write(**)" in more


# Запуски одной роли идут рядом, и закончивший первым не должен забрать права у другого.
@pytest.mark.parametrize("dialect", ["codex"], indirect=True)
def test_runs_of_one_role_have_their_own_rules(built):
    [first], [second] = (rights(built, "reviewer", READS)[1]["files"] for _ in range(2))
    assert first != second


def test_denial_the_agent_cannot_hold_is_refused(built):
    _, found = rights(built, "developer", WORKS, "Bash(git push:*)")
    assert "git push" in json.dumps(found).replace('\\", \\"', " ").replace("git:push", "git push")
    if built.dialect.name != "claude-code":
        for entry in ("Skill(deploy)", "Bash(g*)"):   # без маски запрет закрыл бы другую команду
            result, _ = rights(built, "developer", WORKS, entry)
            assert result.refused(3) and entry in result.err


def test_servers_of_the_role_reach_the_agent(built):
    program(built, built.dialect.cli)
    built.write(".fake/plan.json", json.dumps({"report": False, "code": 0, "stream": stream(built.dialect.name)}))
    built.workflow("t-step", {"main": [agent("t-step.main/work")]})
    built.start("t-step")
    result = built.call("run", {"role": "tester", "prompt": "Go", "attempt": "a1", "servers": ["ssh-stage"]})
    assert result.code == 0, result.err
    data = json.loads(result.out)["data"]
    assert (data["exitCode"], data["session"]) == (0, SESSION)
    given = json.loads((built.root / ".fake/cli.json").read_text(encoding="utf-8"))
    text = json.dumps([given["argv"], given["files"]]).replace("\\", "").replace('"', "").replace(" ", "")
    assert "ssh-stage" in text and "tools,mcp,serve,ssh-stage" in text
