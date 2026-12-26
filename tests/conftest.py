"""Shared test fixtures: an isolated machine, a git project and fake agents and git extensions."""

# Комплект проверяют только через контракты: вход ah отдельным процессом и core.api в своем процессе. Модули заменяют
# свои расширения, которые говорят на протоколе действий, поэтому код модулей не идет. Конфиг пишется как JSON, это
# годный YAML.

import copy
import json
import os
import shutil
import subprocess
import sys
import textwrap
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
KIT = json.loads((SRC / "kit.json").read_text(encoding="utf-8"))
PARTS = tuple(f"{part}/" for part in ("core", *KIT["parts"]))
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
HOOK_EVENTS = ["session.start", "prompt.submit", "tool.before", "tool.after", "stop", "subagent.start", "subagent.stop"]

AGENTS_FAKE: dict[str, Any] = {
    "id": "agents.fake",
    "implements": "agents",
    "run": "ext.py",
    "actions": ["parse-hook", "render-hook", "run", "transcript", "permissions"],
    "capabilities": {
        "parallel": True,
        "hooks": {
            "events": {event: [event] for event in HOOK_EVENTS},
            "decisions": {event: ["allow", "deny", "context", "continue"] for event in HOOK_EVENTS},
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
    "run": "ext.py",
    "actions": ["get-change", "open-change", "file-url"],
    "settings": {
        "token": {"type": "string", "secret": True, "env": "AH_FAKE_TOKEN"},
        "host": {"type": "string", "default": "git.example.com"},
    },
}


def commands(part: str) -> dict[str, Any]:
    """Commands a part of the kit declares, by name."""
    found: dict[str, Any] = json.loads((SRC / part / "commands.json").read_text(encoding="utf-8"))["commands"]
    return found


# None удаляет ключ.
def merge(base: Mapping[str, Any], extra: Mapping[str, Any]) -> dict[str, Any]:
    """Deep merge of dicts."""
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
        """Check ids <part>/<name> of kit parts named in ah doctor output lines."""
        return {word.strip(":,") for line in self.lines() for word in line.split() if word.startswith(PARTS)}


@dataclass
class Machine:
    """Machine with its own home: release cache and machine config."""

    home: Path
    launcher: Path = SRC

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
        return [sys.executable, "-c", LAUNCHER.format(src=str(self.launcher)), *args]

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
    fakes: ClassVar[dict[str, dict[str, Any]]] = {"agents": AGENTS_FAKE, "git": GIT_FAKE}

    def create(self) -> None:
        """Makes the repository with one commit and the fake extensions next to it, without .ah/."""
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write("README.md", "# test\n")
        self.write(".gitignore", ".fake/\n.fake-ext/\n.reports/\n")
        self.commit("init")
        for manifest in self.fakes.values():
            write_extension(self.fake(manifest["id"]), manifest)

    def fake(self, name: str) -> Path:
        """Directory of a fake extension."""
        return self.root / ".fake-ext" / name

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
            **{module: {"path": str(self.fake(manifest["id"]))} for module, manifest in self.fakes.items()},
            "base": "main",
        }

    def config(self, extra: Mapping[str, Any] | None = None) -> None:
        """Writes .ah/config.yaml: the fake extensions merged with extra."""
        self.write(".ah/config.yaml", json.dumps(merge(self.base_config(), extra or {}), indent=2))

    def local_config(self, data: Mapping[str, Any]) -> None:
        self.write(".ah/config.local.yaml", json.dumps({"schema": KIT["schema"], **data}))

    def lock(self, kit: str = VERSION, **fields: Any) -> None:
        self.write(".ah/lock.json", json.dumps({"kit": kit, "sha256": SHA256, "schema": KIT["schema"], **fields}))

    # None удаляет поле.
    def manifest(self, name: str, **changes: Any) -> None:
        """Changes fields of a fake extension manifest."""
        path = self.fake(name) / "extension.json"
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
def machine(tmp_path: Path, release: Path) -> Machine:
    m = Machine(tmp_path / "home")
    shutil.copytree(release, m.cache / "kit" / VERSION)
    (m.cache / "kit" / VERSION / ".sha256").write_text(SHA256, encoding="utf-8")
    return m


@pytest.fixture
def bare(tmp_path: Path, machine: Machine) -> Project:
    """Git repository with one commit, the fake extensions and no .ah/."""
    project = Project(tmp_path / "repo", machine)
    project.create()
    return project


@pytest.fixture
def project(bare: Project) -> Project:
    """Project in project mode: .ah/ in git, lock.json pinned to the cached release."""
    bare.config()
    bare.lock()
    bare.write(".ah/.gitignore", "config.local.yaml\n")
    bare.commit("ah")
    return bare


# Кода действий в выпуске еще нет, поэтому раскладку пишет заглушка на его месте.
@pytest.fixture
def agent_files(project: Project) -> Path:
    """File the sync action of the agents module writes the enabled extensions to."""
    laid = project.machine.home / "agent-files"
    code = project.machine.cache / "kit" / VERSION / "modules" / "agents" / "actions" / "sync.py"
    code.parent.mkdir(exist_ok=True)
    code.write_text(textwrap.dedent(f"""\
        from pathlib import Path
        from core.api import config

        def sync(input):
            Path({str(laid)!r}).write_text("\\n".join(config.extensions("agents")), encoding="utf-8")
            return {{"status": "success", "data": {{"records": [], "findings": []}}}}
        """), encoding="utf-8")
    return laid


@pytest.fixture
def in_project(project: Project, monkeypatch: pytest.MonkeyPatch) -> Project:
    """The test process works inside the project: core.api calls see it as the current repository."""
    for key in [k for k in os.environ if k.startswith(("AH_", "XDG_", "GIT_"))]:
        monkeypatch.delenv(key)
    for key, value in project.machine.env().items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir(project.root)
    return project


# answer(method, path, headers, body) возвращает код, заголовки и тело; по адресу сервера ходит и ah отдельным процессом.
@pytest.fixture
def product(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., tuple[str, list[tuple[Any, ...]]]]]:
    """Starts a server in place of the API of a product, returns its address and the list of requests."""
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(name, "*")
    started = []

    def start(answer: Callable[..., tuple[int, Mapping[str, str], bytes]]) -> tuple[str, list[tuple[Any, ...]]]:
        requests: list[tuple[Any, ...]] = []

        class Handler(BaseHTTPRequestHandler):
            def reply(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                requests.append((self.command, self.path, dict(self.headers), body))
                status, headers, text = answer(*requests[-1])
                self.send_response(status)
                for name, value in {**headers, "Content-Length": str(len(text))}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(text)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = reply

            def log_message(self, *args: Any) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        started.append(server)
        return f"http://127.0.0.1:{server.server_port}", requests

    yield start
    for server in started:
        server.shutdown()
        server.server_close()
