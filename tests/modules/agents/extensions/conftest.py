"""Fixtures of the built-in agent extensions: their hook records, a session that leads a run and a program instead of their CLI."""

# Записи и транскрипты сняты с Claude Code 2.1.358 и Codex 0.180.0, у Cursor - по коду пакета @cursor/sdk 1.7.0.

import json
import re
import shlex
import sys
import textwrap
from dataclasses import dataclass
from typing import Any

import pytest

from tests.conftest import Project
from tests.engine.conftest import EngineProject, agent, begun

SESSION = "01a2b4e7-e10c-7910-b565-1122851c670f"
CALL = "call_1"


class Dialect:
    """Form of the hooks of an agent."""

    name: str
    cli: str
    key: str                 # переменная с ключом, которую читает CLI
    hooks_file: str
    versions: tuple[str, str]   # закрепленная в 1.x и версия старше нее
    start, prompt, before, after, stop = "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"
    failed = "PostToolUseFailure"

    def common(self, event: str) -> dict[str, Any]:
        """Fields of every hook."""
        return {"session_id": SESSION, "transcript_path": None, "hook_event_name": event}

    def says(self, text: str) -> tuple[str, dict[str, Any]]:
        """Message in the session."""
        return self.prompt, {"prompt": text}

    def ran(self, command: str, code: int, output: str) -> tuple[str, dict[str, Any]]:
        """Finished shell command."""
        raise NotImplementedError

    def edits(self, path: str) -> dict[str, Any]:
        """Edit of a file before it is done."""
        return {"tool_name": "Write", "tool_input": {"file_path": path, "content": "x\n"}}

    def reads(self, path: str) -> tuple[str, dict[str, Any]]:
        """Read of a file before the agent gets its content."""
        return self.before, {"tool_name": "Read", "tool_input": {"file_path": path}}

    # Общее решение, которое получил агент.
    def told(self, event: str, out: str) -> tuple[str, str] | None:
        """Reads a reply the way the agent does."""
        if not out.strip():
            return None
        reply = json.loads(out)
        own = reply.get("hookSpecificOutput", {})
        if own:
            assert own["hookEventName"] == event
        if own.get("permissionDecision") == "deny":
            return "deny", own["permissionDecisionReason"]
        if "additionalContext" in own:
            return "context", own["additionalContext"]
        assert reply["decision"] == "block"
        return ("continue" if event == self.stop else "deny"), reply["reason"]


class ClaudeCode(Dialect):
    name, cli, key = "claude-code", "claude", "ANTHROPIC_API_KEY"
    hooks_file = ".claude/settings.json"
    versions = ("2.1.280 (Claude Code)", "2.0.999 (Claude Code)")

    def ran(self, command, code, output):
        call = {"tool_name": "Bash", "tool_input": {"command": command, "description": "x"}, "tool_use_id": CALL}
        if code:
            return self.failed, {**call, "error": f"Exit code {code}\n{output}", "is_interrupt": False}
        return self.after, {**call, "tool_response": {"stdout": output, "stderr": "", "interrupted": False, "isImage": False}}


class Codex(Dialect):
    name, cli, key = "codex", "codex", "CODEX_API_KEY"
    hooks_file = ".codex/hooks.json"
    versions = ("codex-cli 0.162.1", "codex-cli 0.99.9")

    def ran(self, command, code, output):
        return self.after, {"tool_name": "Bash", "tool_input": {"command": command}, "tool_response": output, "tool_use_id": CALL}

    def edits(self, path):
        patch = f"*** Begin Patch\n*** Add File: {path}\n+x\n*** End Patch"
        return {"tool_name": "apply_patch", "tool_input": {"command": patch}}

    def reads(self, path):
        return self.before, {"tool_name": "view_image", "tool_input": {"path": path}}


class Cursor(Dialect):
    name, cli, key = "cursor", "cursor-agent", "CURSOR_API_KEY"
    hooks_file = ".cursor/hooks.json"
    versions = ("2026.10.22-27dcf5f", "2026.9.30-27dcf5f")
    start, prompt, before, after, stop = "sessionStart", "beforeSubmitPrompt", "preToolUse", "postToolUse", "stop"

    def common(self, event):
        return {"conversation_id": SESSION, "generation_id": "g1", "model": "auto", "hook_event_name": event, "transcript_path": None}

    def ran(self, command, code, output):
        done = json.dumps({"output": output, "exitCode": code})
        return self.after, {"tool_name": "Shell", "tool_input": {"command": command, "cwd": ""}, "tool_output": done}

    def reads(self, path):
        return "beforeReadFile", {"file_path": path, "content": "x", "attachments": []}

    def told(self, event, out):
        if not out.strip():
            return None
        reply = json.loads(out)
        if reply.get("permission") == "deny":
            assert event not in (self.prompt, self.start, self.stop)
            return "deny", reply["user_message"]
        if reply.get("continue") is False:
            assert event == self.prompt
            return "deny", reply["user_message"]
        if "additional_context" in reply:
            return "context", reply["additional_context"]
        return "continue", reply["followup_message"]


DIALECTS = {dialect.name: dialect for dialect in (ClaudeCode(), Codex(), Cursor())}


@dataclass
class AgentProject(EngineProject):
    """Project with one built-in agent whose session leads runs."""

    dialect: Dialect = DIALECTS["claude-code"]

    def base_config(self) -> dict[str, Any]:
        return {**super().base_config(), "agents": [self.dialect.name]}

    def rollout(self, *rows: dict[str, Any]) -> str:
        """Writes the log of a Codex session and returns its path."""
        path = self.machine.home / ".codex/sessions/2026/12/27" / f"rollout-2026-12-27T00-30-25-{SESSION}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return str(path)

    def send(self, event: str, payload: dict[str, Any]) -> tuple[str, str] | None:
        """Runs the hook ah sync has written for an event and returns the decision the agent gets."""
        hooks = json.loads((self.machine.home / self.dialect.hooks_file).read_text(encoding="utf-8"))["hooks"]
        [entry] = hooks[event]
        command = entry["command"] if "command" in entry else entry["hooks"][0]["command"]
        program, *args = shlex.split(command)
        assert program == "ah"
        given = {"cwd": str(self.root), **self.dialect.common(event), **payload}
        result = self.ah(*args, input=json.dumps(given))
        assert (result.code, result.err) == (0, "")
        return self.dialect.told(event, result.out)

    def says(self, text: str) -> tuple[str, str] | None:
        """Sends a message in the session."""
        return self.send(*self.dialect.says(text))

    def ran(self, command: str, code: int = 0, output: str = "", **fields: Any) -> tuple[str, str] | None:
        """Sends a finished shell command."""
        if self.dialect.name == "codex":
            item = {"type": "CommandExecution", "id": CALL, "command": ["/bin/bash", "-lc", command], "exit_code": code}
            fields["transcript_path"] = self.rollout(
                {"type": "event_msg", "payload": {"type": "item_completed", "item": item}},
                {"type": "event_msg", "payload": {"type": "token_count", "info": None}})
        event, payload = self.dialect.ran(command, code, output)
        return self.send(event, {**payload, **fields})

    def edits(self, path: Any, **fields: Any) -> tuple[str, str] | None:
        """Sends an edit before it is done."""
        return self.send(self.dialect.before, {**self.dialect.edits(str(path)), **fields})

    def leads(self, *gates: Any, **given: Any) -> str:
        """Starts a run of one agent step in the session and returns its id."""
        self.workflow("t-step", {"main": [agent("t-step.main/work", *gates, **given)]})
        result = self.ah("workflow", "run", "t-step")
        run = begun(result)
        self.ran("ah workflow run t-step", output=result.out)
        return run

    def call(self, action: str, given: dict[str, Any], **env: str) -> Any:
        """Calls an action of the agent through ah call."""
        self.manifest("git.fake", requires=[f"agents.{action}"])
        return self.ah("call", f"agents.{action}", input=json.dumps(given), env={"AH_EXTENSION": "git.fake", **env})


# Пишет свой вызов в .fake/cli.json, сдает отчет, если велено, и печатает заготовленный поток.
CLI = """\
    #!PYTHON
    import json, os, re, subprocess, sys
    from pathlib import Path

    home = Path(os.environ["HOME"])
    if "--version" in sys.argv:
        print(os.environ.get("FAKE_VERSION", "1.0.0"))
        sys.exit()
    plan = json.loads(Path("FAKE/plan.json").read_text())
    prompt = sys.stdin.read()
    files = {str(path.relative_to(home)): path.read_text() for name in (".cursor", ".codex") if (home / name).is_dir()
             for path in (home / name).rglob("*") if path.is_file()}
    Path("FAKE/cli.json").write_text(json.dumps({"argv": sys.argv[1:], "env": dict(os.environ), "prompt": prompt, "files": files}))
    if plan["report"]:
        attempt = re.search(r"ah workflow report ([0-9a-f-]{36})", prompt)[1]
        subprocess.run(AH + ["workflow", "report", attempt], input=json.dumps({"attempt": attempt}), text=True, check=True,
                       stdout=subprocess.DEVNULL)
    print("a line that is not JSON", file=sys.stderr)
    print("\\n".join(map(json.dumps, plan["stream"])))
    sys.exit(plan["code"])
    """


def program(project: Project, name: str) -> None:
    """Puts a program into PATH in place of the CLI of an agent."""
    project.machine.env()   # создает каталог программ
    fake = project.root / ".fake"
    fake.mkdir(exist_ok=True)
    text = textwrap.dedent(CLI).replace("PYTHON", sys.executable).replace("FAKE/", f"{fake}/")
    file = project.machine.home / "bin" / name
    file.write_text(re.sub(r"\bAH\b", lambda _: repr(project.machine.command()), text), encoding="utf-8")
    file.chmod(0o755)


@pytest.fixture(params=list(DIALECTS))
def dialect(request: pytest.FixtureRequest) -> Dialect:
    """Every built-in agent."""
    return DIALECTS[request.param]


@pytest.fixture
def built(project: Project, dialect: Dialect) -> AgentProject:
    """Project with a built-in agent whose hooks are not installed."""
    found = AgentProject(project.root, project.machine, dialect=dialect)
    found.config()
    found.commit("agent")
    return found


@pytest.fixture
def session(built: AgentProject) -> AgentProject:
    """Project with the hooks of a built-in agent installed."""
    result = built.ah("sync")
    assert result.code == 0, result.err or result.out
    return built
