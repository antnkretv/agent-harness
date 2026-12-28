"""Fixtures of the git module: a project with a local origin whose actions other modules call through ah call."""

import json
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import SRC, Project, Result

BRANCH = "feature/7-notes"
COMMIT = {"type": "feat", "summary": "Add notes"}
START = {"issue": "7", "type": "feat", "summary": "Notes", "base": "", "worktree": False}
CALLER = "agents.fake"
OWN = [f"git.{name}" for name, action in json.loads((SRC / "modules/git/module.json").read_text(encoding="utf-8"))["actions"].items()
       if action["by"] == "module"]


class GitProject(Project):
    """Project whose origin is a bare repository next to it, with a clone of a colleague."""

    @property
    def colleague(self) -> Path:
        return self.root.parent / "colleague"

    def call(self, action: str, cwd: Path | None = None, **given: Any) -> Result:
        return self.machine.ah("call", f"git.{action}", cwd=cwd or self.root, input=json.dumps(given), env={"AH_EXTENSION": CALLER})

    def done(self, action: str, cwd: Path | None = None, **given: Any) -> dict[str, Any]:
        """Output of an action that has to succeed."""
        result = self.call(action, cwd, **given)
        assert result.code == 0, result.err or result.out
        data: dict[str, Any] = json.loads(result.out)["data"]
        return data

    def refuses(self, action: str, **given: Any) -> bool:
        return self.call(action, **given).code != 0

    def git_in(self, directory: Path, *args: str) -> str:
        return Project(directory, self.machine).git(*args).strip()

    def sha(self, ref: str = "HEAD") -> str:
        return self.git("rev-parse", ref).strip()

    def at_origin(self, branch: str) -> str:
        """Commit of a branch at origin, empty without the branch."""
        return self.git("ls-remote", "origin", f"refs/heads/{branch}").partition("\t")[0]

    def titles(self, revisions: str = f"origin/main..{BRANCH}") -> list[str]:
        """Titles of commits, the last one first."""
        return self.git("log", "--format=%s", revisions).splitlines()

    def here(self, directory: Path | None = None) -> str:
        """Branch that stands in a working copy, empty for a detached one."""
        return self.git_in(directory or self.root, "branch", "--show-current")

    def start(self, **given: Any) -> dict[str, Any]:
        """Starts the task of BRANCH with git.start."""
        return self.done("start", **{**START, **given})

    def work(self, path: str = "notes.txt", text: str = "note\n", branch: str = BRANCH, **message: Any) -> str:
        """Writes a file and commits it with git.commit."""
        self.write(path, text)
        sha: str = self.done("commit", branch=branch, issue="7", message={**COMMIT, **message})["commit"]
        return sha

    def other_line_ends(self, path: str) -> None:
        """Leaves a file that git status calls modified though only its line ends differ."""
        self.git("config", "core.autocrlf", "true")
        text = (self.root / path).read_bytes()
        (self.root / path).unlink()
        self.git("checkout", "-q", path)
        (self.root / path).write_bytes(text)
        assert self.git("status", "--porcelain")

    def colleague_at(self, branch: str) -> None:
        """Puts the clone of the colleague on a branch as origin has it."""
        self.git_in(self.colleague, "fetch", "-q", "origin")
        self.git_in(self.colleague, "checkout", "-q", "-B", branch, f"origin/{branch}")

    def pushed_by_colleague(self, branch: str, path: str, text: str = "theirs\n", message: str = "chore: Their change") -> str:
        """Commits a file on top of a branch of origin in the clone of the colleague and pushes it."""
        self.colleague_at(branch)
        (self.colleague / path).write_text(text, encoding="utf-8")
        self.git_in(self.colleague, "add", "-A")
        self.git_in(self.colleague, "commit", "-q", "-m", message)
        self.git_in(self.colleague, "push", "-q", "origin", branch)
        return self.git_in(self.colleague, "rev-parse", "HEAD")


@pytest.fixture
def repo(project: Project) -> GitProject:
    """Project on its base branch main, which origin has too."""
    found = GitProject(project.root, project.machine)
    found.manifest(CALLER, requires=OWN)
    found.reply("git.fake", "get-change", {"status": "failure", "findings": []})   # PR у ветки нет
    origin = found.root.parent / "origin.git"
    found.git("init", "-q", "--bare", "-b", "main", str(origin))
    found.git("remote", "add", "origin", str(origin))
    found.git("push", "-q", "origin", "main")
    found.git("clone", "-q", str(origin), str(found.colleague))
    return found


@pytest.fixture
def task(repo: GitProject) -> GitProject:
    """The same project on the branch of a task without commits."""
    repo.git("switch", "-qc", BRANCH)
    return repo
