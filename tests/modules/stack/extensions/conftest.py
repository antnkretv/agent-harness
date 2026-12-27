"""Fixtures of the stack extensions: a project with apps and programs in PATH in place of the tools of a stack."""

import io
import json
import shutil
import sys
import tarfile
import textwrap
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import Machine, Project

CALLER = "agents.fake"
PROGRAM = "#!{python}\nimport json, os, sys\nfrom pathlib import Path\nargs = sys.argv[1:]\n" \
          "with open({log!r}, 'a') as log:\n    print(json.dumps([os.getcwd(), *args]), file=log)\n{code}"
PLATFORMS = [f"{system}-{arch}" for system in ("linux", "linux-musl", "darwin", "osx") for arch in ("x64", "arm64")]


class Apps(Project):
    """Project whose apps use one stack."""

    stack = ""

    def apps(self, *directories: str, checks: dict[str, Any] | None = None, **settings: Any) -> None:
        """Lists the apps in the config."""
        self.manifest(CALLER, requires=[f"stack.{name}" for name in ("find-apps", "prepare", "facts")])
        entries = [{"use": self.stack, "dir": directory, **settings} for directory in directories]
        self.config({"stack": entries, "checks": checks or {}})

    def call(self, action: str, **given: Any) -> Any:
        """Calls an action of the stack, returns its data or the cause of an error."""
        result = self.ah("call", f"stack.{action}", input=json.dumps(given), env={"AH_EXTENSION": CALLER})
        return json.loads(result.out)["data"] if result.code == 0 else result.err

    def found(self) -> list[str]:
        """Directories of the apps the stack finds."""
        self.apps(".")
        return [app["dir"] for app in self.call("find-apps", root=str(self.root))["apps"]]

    def prepare(self, directory: str, ci: bool = True) -> Any:
        return self.call("prepare", app={"dir": directory, "use": self.stack}, ci=ci)

    def init(self) -> tuple[dict[str, Any], str]:
        """Sets the project up by ah init, returns the stack section and the findings of the stack."""
        from core.lib import yaml

        shutil.rmtree(self.root / ".ah")
        self.manifest("git.fake", detect={"remote": "git.example.com"})
        for name in ("agents.fake", "git.fake"):
            target = self.root / ".ah" / "extensions" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            self.fake(name).rename(target)
        self.git("remote", "add", "origin", "https://git.example.com/x.git")
        answers = {"mode": "project", "agents": "fake"}
        result = self.ah("init", *(arg for key, value in answers.items() for arg in ("--answer", f"{key}={value}")))
        assert result.code in (0, 1), result.err
        config = yaml.load((self.root / ".ah" / "config.yaml").read_text(encoding="utf-8"))
        return config["stack"], "\n".join(line for line in result.lines() if line.startswith(f"stack.{self.stack}/init"))

    def refused(self, name: str, *directories: str, **settings: Any) -> str:
        """Why a gate of the stack cannot check."""
        gate = f"stack.{self.stack}/{name}"
        self.apps(*directories, checks={gate: {}}, **settings)
        result = self.ah("gate", gate)
        assert result.code == 3, result.out
        return result.out

    def gate(self, name: str, *directories: str, **settings: Any) -> list[str]:
        """Finding lines of a gate of the stack."""
        gate = f"stack.{self.stack}/{name}"
        self.apps(*directories, checks={gate: {}}, **settings)
        result = self.ah("gate", gate)
        assert result.code == (1 if result.lines() else 0), result.err or result.out
        return result.lines()

    def program(self, name: str, code: str = "") -> None:
        """Puts a program into PATH that writes its calls down."""
        put(self.machine, self.machine.home / "bin" / name, code)

    def calls(self, name: str) -> list[list[str]]:
        """Calls of a program: the directory from the root and the arguments."""
        log = self.machine.home / f"{name}.log"
        lines = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
        return [[Path(directory).relative_to(self.root).as_posix() if Path(directory).is_relative_to(self.root) else "", *args]
                for directory, *args in lines]


def put(machine: Machine, path: Path, code: str) -> None:
    """Writes a program, its log is <home>/<name>.log."""
    machine.env()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(PROGRAM.format(python=sys.executable, log=str(machine.home / f"{path.name}.log"), code=textwrap.dedent(code)),
                    encoding="utf-8")
    path.chmod(0o755)


def archive(machine: Machine, *files: tuple[str, str]) -> bytes:
    """Release archive with programs, given as path and code."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as tar:
        for path, code in files:
            put(machine, machine.home / "packed" / Path(path).name, code)
            tar.add(machine.home / "packed" / Path(path).name, path)
    return packed.getvalue()


@pytest.fixture
def dotnet(project: Project) -> Apps:
    """Project of the stack dotnet."""
    return _apps(project, "dotnet")


@pytest.fixture
def node(project: Project) -> Apps:
    """Project of the stack node."""
    return _apps(project, "node")


def _apps(project: Project, stack: str) -> Apps:
    found = Apps(project.root, project.machine)
    found.stack = stack
    return found
