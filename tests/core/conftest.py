"""Core test fixtures: an isolated machine, a git project and fake agents and git extensions.

The core is tested through its contracts only: the `ah` entry point in a separate process and `core.api` in
process. Modules are replaced by custom code extensions that speak the action protocol, so no module code runs.
Configs and workflows are written as JSON, which is valid YAML.
"""

import copy
import itertools
import json
import os
import shutil
import subprocess
import sys
import textwrap
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
KIT = json.loads((SRC / "kit.json").read_text(encoding="utf-8"))
# Archive sum of the cached release: kit/<version>/.sha256 and lock.json agree on it.
SHA256 = "0" * 64
VERSION: str = KIT["version"]
LAUNCHER = "import sys; sys.path.insert(0, {src!r}); from ah import main; sys.exit(main())"

# Fake extension with code: ActionRequest on stdin, ActionResult on stdout. Every request goes to
# <root>/.fake/<extension>.jsonl. A reply comes from <root>/.fake/<extension>.<action>.json if it exists.
# A reply with "ah" runs ah with those args and "input" on stdin, writes {code, out} to
# <root>/.fake/<extension>.ah.json and returns its "result".
FAKE_EXTENSION = textwrap.dedent('''\
    #!PYTHON
    import json
    import subprocess
    import sys
    from pathlib import Path

    request = json.load(sys.stdin)
    name = Path(__file__).resolve().parent.name
    log = Path(request["context"]["root"]) / ".fake"
    log.mkdir(exist_ok=True)
    with (log / f"{name}.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps(request) + "\\n")
    reply = log / f"{name}.{request['action']}.json"
    command = json.loads(reply.read_text(encoding="utf-8")) if reply.exists() else None
    if isinstance(command, dict) and "ah" in command:
        done = subprocess.run([sys.executable, "-c", LAUNCHER, *command["ah"]], input=json.dumps(command["input"]),
                              text=True, capture_output=True, cwd=request["context"]["root"])
        (log / f"{name}.ah.json").write_text(json.dumps({"code": done.returncode, "out": done.stdout}))
        print(json.dumps(command["result"]))
    elif reply.exists():
        print(reply.read_text(encoding="utf-8"))
    elif request["action"] == "parse-hook":
        print(json.dumps({"status": "success", "data": request["input"]["payload"]}))
    elif request["action"] == "render-hook":
        decision = request["input"]["decision"]
        print(json.dumps({"status": "success", "data": {"stdout": json.dumps(decision), "exitCode": 0}}))
    else:
        print(json.dumps({"status": "success", "data": {}}))
''').replace("PYTHON", sys.executable, 1).replace("LAUNCHER", repr(LAUNCHER.format(src=str(SRC))), 1)

# Every common hook event except file.read: gates that require file.read fall back or are skipped.
HOOK_EVENTS = ["session.start", "session.end", "prompt.submit", "tool.before", "tool.after", "stop",
               "subagent.start", "subagent.stop", "compact.before"]

AGENTS_FAKE: dict[str, Any] = {
    "id": "agents.fake",
    "implements": "agents",
    "description": "Fake agent for core tests",
    "run": "ext.py",
    "actions": ["parse-hook", "render-hook", "run", "transcript", "permissions", "capture-plan"],
    "capabilities": {
        "parallel": True,
        "hooks": {
            "events": {event: [event] for event in HOOK_EVENTS},
            "decisions": {event: ["allow", "deny", "rewrite", "context", "continue"] for event in HOOK_EVENTS},
            "userFile": "~/.fake/hooks.json",
            "sessionField": "session",
        },
        "dirs": {"native": ".fake-agent/", "skills": ".fake-agent/skills/", "readsAgentsDir": False},
        "formats": {"rule": {"file": "*.md", "frontMatter": []}, "skill": {"file": "SKILL.md", "frontMatter": ["name"]}},
        "cli": "fake-agent",
        "skillPrefix": "/",
        "mention": "@fake",
    },
}

GIT_FAKE: dict[str, Any] = {
    "id": "git.fake",
    "implements": "git",
    "description": "Fake git hosting for core tests",
    "run": "ext.py",
    "actions": ["get-change", "open-change", "file-url"],
    "settings": {
        "token": {"type": "string", "secret": True, "env": "AH_FAKE_TOKEN", "description": "Hosting token"},
        "host": {"type": "string", "default": "git.example.com", "description": "Hosting host"},
    },
}


def merge(base: Mapping[str, Any], extra: Mapping[str, Any]) -> dict[str, Any]:
    """Deep merge of dicts; None removes a key."""
    result = copy.deepcopy(dict(base))
    for key, value in extra.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, Mapping) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def write_extension(directory: Path, manifest: Mapping[str, Any]) -> None:
    """Writes a fake code extension."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "extension.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    code = directory / "ext.py"
    code.write_text(FAKE_EXTENSION, encoding="utf-8")
    code.chmod(0o755)


@dataclass
class Result:
    code: int
    out: str
    err: str

    def lines(self) -> list[str]:
        return [line for line in self.out.splitlines() if line.strip()]

    def refused(self, code: int) -> bool:
        """Refusal form of commands.json: the exit code, nothing on stdout, one stderr line."""
        return self.code == code and self.out == "" and len(self.err.strip().splitlines()) == 1

    def findings(self) -> set[str]:
        """Check ids core/<name> named in ah doctor output lines."""
        return {word.strip(":,") for line in self.lines() for word in line.split() if word.startswith("core/")}


@dataclass
class Machine:
    """Machine with its own home: release cache and machine config."""

    home: Path

    @property
    def config(self) -> Path:
        return self.home / ".config" / "agent-harness" / "config.yaml"

    @property
    def cache(self) -> Path:
        return self.home / ".cache" / "agent-harness"

    def write_config(self, data: Mapping[str, Any]) -> None:
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(json.dumps({"schema": KIT["schema"], **data}), encoding="utf-8")

    def offline(self, tmp_path: Path) -> None:
        """Points releases and tools to a mirror that does not exist."""
        self.write_config({"mirror": (tmp_path / "no-mirror").as_uri()})

    def env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("AH_", "XDG_", "GIT_"))}
        # Only python3, git and system programs: an ah from the host or a venv would be core/version "other ah in PATH".
        bin_dir = self.home / "bin"
        if not bin_dir.exists():
            bin_dir.mkdir(parents=True)
            (bin_dir / "python3").symlink_to(sys.executable)
            (bin_dir / "git").symlink_to(shutil.which("git") or "/usr/bin/git")
        env["PATH"] = os.pathsep.join([str(bin_dir), os.defpath])
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), GIT_CONFIG_NOSYSTEM="1",
                   GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.com",
                   GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.com")
        return env

    def command(self, *args: str) -> list[str]:
        """Command line of the ah entry point the way the installed console script runs it."""
        return [sys.executable, "-c", LAUNCHER.format(src=str(SRC)), *args]

    def ah(self, *args: str, cwd: Path, input: str = "", env: Mapping[str, str] | None = None,
           timeout: float = 120) -> Result:
        proc = subprocess.run(self.command(*args), cwd=cwd, input=input, text=True,
                              capture_output=True, env={**self.env(), **(env or {})}, timeout=timeout)
        return Result(proc.returncode, proc.stdout, proc.stderr)


@dataclass
class Project:
    """Git repository with .ah/ set up by hand, agents.fake and git.fake enabled."""

    root: Path
    machine: Machine
    reports: Iterator[int] = field(default_factory=itertools.count)

    def write(self, path: str, text: str) -> Path:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(text), encoding="utf-8")
        return target

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.root, check=True, text=True, capture_output=True,
                              env=self.machine.env()).stdout

    def commit(self, message: str = "change") -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def ah(self, *args: str, **kwargs: Any) -> Result:
        return self.machine.ah(*args, cwd=self.root, **kwargs)

    def base_config(self) -> dict[str, Any]:
        return {
            "schema": KIT["schema"],
            "agents": [{"path": str(self.root / ".fake-ext" / "agents.fake")}],
            "git": {"path": str(self.root / ".fake-ext" / "git.fake"), "base": "main"},
        }

    def config(self, extra: Mapping[str, Any] | None = None) -> None:
        """Writes .ah/config.yaml: the fake extensions merged with extra."""
        self.write(".ah/config.yaml", json.dumps(merge(self.base_config(), extra or {}), indent=2))

    def local_config(self, data: Mapping[str, Any]) -> None:
        self.write(".ah/config.local.yaml", json.dumps({"schema": KIT["schema"], **data}))

    def lock(self, kit: str = VERSION, **fields: Any) -> None:
        self.write(".ah/lock.json", json.dumps({"kit": kit, "sha256": SHA256, "schema": KIT["schema"], **fields}))

    def workflow(self, name: str, data: Mapping[str, Any], contracts: Iterable[str] = (), commit: bool = True) -> None:
        """Writes a project workflow .ah/workflows/<name>/ with a report contract of common fields per named step."""
        self.write(f".ah/workflows/{name}/workflow.yaml", json.dumps({"name": name, **data}, indent=2))
        for step in contracts:
            self.write(f".ah/workflows/{name}/contracts/{step}.md",
                       f"---\nid: {name}/{step}\nreport:\n  common: [requirements, conflicts, commit]\n---\n\nDo the work.\n")
        if commit:
            self.commit(name)

    def shell_workflow(self, name: str, run: str, **step: Any) -> None:
        """Workflow of one shell step a."""
        self.workflow(name, {"steps": [{"id": "a", "uses": "shell", "with": {"run": run}, **step}]})

    def manifest(self, name: str, **changes: Any) -> None:
        """Changes fields of a fake extension manifest; None removes a field."""
        path = self.root / ".fake-ext" / name / "extension.json"
        path.write_text(json.dumps(merge(json.loads(path.read_text(encoding="utf-8")), changes)), encoding="utf-8")

    def reply(self, extension: str, action: str, result: Mapping[str, Any]) -> None:
        """Sets the ActionResult a fake extension returns for an action."""
        self.write(f".fake/{extension}.{action}.json", json.dumps(result))

    def requests(self, extension: str, action: str | None = None) -> list[dict[str, Any]]:
        log = self.root / ".fake" / f"{extension}.jsonl"
        if not log.exists():
            return []
        requests = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        return [r for r in requests if action in (None, r["action"])]

    def events(self, *types: str) -> list[dict[str, Any]]:
        """Journal events of the task from ah workflow log --format jsonl, filtered by type."""
        result = self.ah("workflow", "log", "--format", "jsonl")
        assert result.code == 0, result.err
        events = [json.loads(line) for line in result.lines()]
        return [e for e in events if not types or e["type"] in types]

    def data(self, type_: str) -> list[dict[str, Any]]:
        """Data of journal events of one type."""
        return [e["data"] for e in self.events(type_)]

    def attempt(self) -> str:
        """Attempt of the last assigned agent task."""
        assigned = self.data("core/agent.task.assigned")
        assert assigned, "no agent task assigned"
        attempt: str = assigned[-1]["attempt"]
        return attempt

    def start(self, workflow: str = "t-flow", *args: str) -> str:
        """ah workflow run executes steps up to the agent task; returns its attempt."""
        started = self.ah("workflow", "run", workflow, *args)
        assert started.code == 0, started.err
        return self.attempt()

    def report(self, attempt: str, **fields: Any) -> Result:
        """Sends a step report through ah workflow report --file."""
        path = self.write(f".reports/{next(self.reports)}.json", json.dumps({"attempt": attempt, **fields}))
        return self.ah("workflow", "report", attempt, "--file", str(path))

    def done(self) -> None:
        """Makes the t-flow acceptance gate pass."""
        self.write("done.txt", "ok")


@pytest.fixture(scope="session")
def release(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Copy of src/ that tests put into machine caches, so the core never touches the repository."""
    target = tmp_path_factory.mktemp("release") / VERSION
    shutil.copytree(SRC, target, ignore=shutil.ignore_patterns("__pycache__", ".mypy_cache"))
    return target


@pytest.fixture
def kit() -> dict[str, Any]:
    """src/kit.json of the release under test."""
    return dict(KIT)


@pytest.fixture
def second_git(bare: Project) -> Path:
    """Second fake git extension git.other next to git.fake."""
    path = bare.root / ".fake-ext" / "git.other"
    write_extension(path, {**GIT_FAKE, "id": "git.other"})
    return path


@pytest.fixture
def machine(tmp_path: Path, release: Path) -> Machine:
    m = Machine(tmp_path / "home")
    shutil.copytree(release, m.cache / "kit" / VERSION)
    (m.cache / "kit" / VERSION / ".sha256").write_text(SHA256, encoding="utf-8")
    return m


@pytest.fixture
def bare(tmp_path: Path, machine: Machine) -> Project:
    """Git repository with one commit, the fake extensions and no .ah/."""
    root = tmp_path / "repo"
    root.mkdir()
    project = Project(root, machine)
    project.git("init", "-q", "-b", "main")
    project.write("README.md", "# test\n")
    project.write(".gitignore", ".fake/\n.fake-ext/\n.reports/\n")
    project.commit("init")
    write_extension(root / ".fake-ext" / "agents.fake", AGENTS_FAKE)
    write_extension(root / ".fake-ext" / "git.fake", GIT_FAKE)
    return project


@pytest.fixture
def project(bare: Project) -> Project:
    """Project in project mode: .ah/ in git, lock.json pinned to the cached release."""
    bare.config()
    bare.lock()
    bare.write(".ah/.gitignore", "config.local.yaml\nworktrees/\n")
    bare.commit("ah")
    return bare


@pytest.fixture
def in_project(project: Project, monkeypatch: pytest.MonkeyPatch) -> Project:
    """The test process works inside the project: core.api calls see it as the current repository."""
    for key in [k for k in os.environ if k.startswith(("AH_", "XDG_", "GIT_"))]:
        monkeypatch.delenv(key)
    for key, value in project.machine.env().items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir(project.root)
    return project


DONE_GATE = "python3 -c \"import os, sys; sys.exit(0 if os.path.exists('done.txt') else 1)\""

# Smallest workflow: a shell step, an agent step accepted by a workflow gate and checks, an event step.
FLOW: dict[str, Any] = {
    "inputs": {"note": {"type": "string", "default": ""}},
    "events": {"noted": {"version": 1, "data": {"text": "string"}}},
    "gates": {"done-file": {"run": DONE_GATE, "format": "exit-code"}},
    "steps": [
        {"id": "prepare", "uses": "shell", "with": {"run": "python3 -c \"print('prepared')\""}},
        {"id": "work", "uses": "agent", "report": "t-flow/work", "acceptance": ["t-flow/done-file", "checks"],
         "with": {"role": "developer", "prompt": "t-flow/work"}},
        {"id": "announce", "uses": "emit", "with": {"type": "t-flow/noted", "data": {"text": "done"}}},
    ],
}

ACCEPT: dict[str, Any] = {
    "steps": [
        {"id": "confirm", "uses": "wait", "with": {"event": "core/human.reply"}},
        {"id": "route", "switch": [{"if": "${{ .steps.confirm.output.accepted }}", "next": "end"},
                                   {"next": "confirm"}]},
    ],
}


@pytest.fixture
def flow(project: Project) -> Project:
    """Project with workflow t-flow committed."""
    project.workflow("t-flow", FLOW, ["work"])
    return project


@pytest.fixture
def accepting(flow: Project) -> Project:
    """Project with t-flow and t-accept, a workflow that waits for core/human.reply."""
    flow.workflow("t-accept", ACCEPT)
    return flow


@pytest.fixture
def reads_gate(project: Project) -> Project:
    """Workflow t-reads whose acceptance gate requires file.read, which agents.fake does not send."""
    project.workflow("t-reads", {
        "gates": {"reads": {"run": "true", "format": "exit-code", "requires": ["file.read"]}},
        "steps": [{"id": "work", "uses": "agent", "report": "t-reads/work", "acceptance": ["t-reads/reads"],
                   "with": {"role": "developer", "prompt": "t-reads/work"}}],
    }, ["work"])
    return project


DENY_SECRET = """\
def rule(event, run):
    if event["event"] == "tool.before" and event["input"].get("path") == "secret.txt":
        return {"decision": "deny", "reason": "secret file"}
    return None
"""

REWRITE_OLD = """\
def rule(event, run):
    if event["event"] == "tool.before" and event["input"].get("path") == "old.txt":
        return {"decision": "rewrite", "input": {**event["input"], "path": "new.txt"}}
    return None
"""


@pytest.fixture
def ruled(flow: Project) -> Project:
    """t-flow project whose agents.fake declares hook rules deny-secret and rewrite-old."""
    path = flow.root / ".fake-ext" / "agents.fake"
    write_extension(path, {**AGENTS_FAKE, "hooks": {
        "deny-secret": {"event": "tool.before", "description": "Deny reading secret.txt"},
        "rewrite-old": {"event": "tool.before", "description": "Point old.txt to new.txt"},
    }})
    (path / "hooks").mkdir()
    (path / "hooks" / "deny_secret.py").write_text(DENY_SECRET, encoding="utf-8")
    (path / "hooks" / "rewrite_old.py").write_text(REWRITE_OLD, encoding="utf-8")
    return flow
