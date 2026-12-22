"""Facts from the git repository of the project."""

import subprocess
from pathlib import Path

from ..config.effective import Config
from ..names import BASE
from ..refusal import UNAVAILABLE, Refusal


def _output(workdir: Path, *args: str) -> bytes | None:
    try:
        done = subprocess.run(["git", *args], cwd=workdir, capture_output=True, check=False)
    except FileNotFoundError:
        raise Refusal(UNAVAILABLE, "git is not in PATH") from None
    return done.stdout if done.returncode == 0 else None


def git(workdir: Path, *args: str) -> str | None:
    """Returns the output of a git command; None when it fails."""
    output = _output(workdir, *args)
    return None if output is None else output.decode("utf-8", "replace")


def _files(text: str | None) -> set[str]:
    return set(filter(None, (text or "").split("\0")))


def default_branch(workdir: Path) -> str:
    """Returns the default branch of origin, otherwise the current branch."""
    remote = git(workdir, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if remote:
        return remote.strip().removeprefix("origin/")
    return (git(workdir, "symbolic-ref", "--short", "HEAD") or "HEAD").strip()


def base_branch(config: Config) -> str:
    """Returns the development branch: setting git.base, otherwise the default branch."""
    return config.values.at(tuple(BASE.split("."))) or default_branch(config.project.workdir)


def base_refs(workdir: Path, base: str) -> list[str]:
    """Returns existing refs of the base branch, the remote one first."""
    return [ref for ref in (f"refs/remotes/origin/{base}", base)
            if git(workdir, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")]


def branch_point(workdir: Path, base: str) -> str:
    """Returns the commit where the current branch left the base."""
    refs = base_refs(workdir, base)
    if not refs:
        raise Refusal(UNAVAILABLE, f"base branch {base} does not exist. Run: git fetch origin {base}")
    # С двумя базами git берет ближайшую к HEAD точку: локальная ветка отстает от origin или опережает его.
    found = git(workdir, "merge-base", "HEAD", *refs)
    if not found:
        raise Refusal(UNAVAILABLE, f"the current branch has no common commit with {base}. Run: git fetch --unshallow")
    return found.strip()


def changed(workdir: Path, commit: str) -> list[str]:
    """Returns files that differ from a commit, uncommitted and untracked ones included."""
    tracked = git(workdir, "diff", "--name-only", "--no-renames", "-z", commit, "--")
    return sorted(_files(tracked) | _files(git(workdir, "ls-files", "--others", "--exclude-standard", "-z")))


def files(workdir: Path) -> list[str]:
    """Returns all files of the working copy that git does not ignore."""
    return sorted(_files(git(workdir, "ls-files", "--cached", "--others", "--exclude-standard", "-z")))


def read_at(workdir: Path, ref: str, path: str) -> bytes | None:
    """Returns a file at a commit; None when it is not there."""
    return _output(workdir, "cat-file", "blob", f"{ref}:{path}")
