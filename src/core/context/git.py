"""Facts from the git repository of the project."""

import subprocess
from pathlib import Path

from ..config.effective import Config
from ..lib.refusal import UNAVAILABLE, Refusal
from ..messages import msg


def git(workdir: Path, *args: str) -> str | None:
    """Returns the output of a git command."""
    output = _output(workdir, *args)
    return None if output is None else output.decode("utf-8", "replace")


def base_branch(config: Config) -> str:
    """Returns the development branch: setting base, otherwise the default branch of origin."""
    found = config.values.at(("base",)) or default_branch(config.project.workdir)
    if not found:
        raise Refusal(UNAVAILABLE, msg("base_unknown"))
    return str(found)


def default_branch(workdir: Path) -> str:
    """Returns the default branch of origin, or nothing when the clone does not know it."""
    remote = git(workdir, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or ""
    return remote.strip().removeprefix("origin/")


def base_refs(workdir: Path, base: str) -> list[str]:
    """Returns existing refs of the base branch, the remote one first."""
    return [ref for ref in (f"refs/remotes/origin/{base}", base)
            if git(workdir, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")]


def branch_point(workdir: Path, base: str) -> str:
    """Returns the commit where the current branch left the base."""
    refs = base_refs(workdir, base)
    if not refs:
        raise Refusal(UNAVAILABLE, msg("base_missing", base, base))
    # С двумя базами git берет ближайшую к HEAD точку: локальная ветка отстает от origin или опережает его.
    found = git(workdir, "merge-base", "HEAD", *refs)
    if not found:
        raise Refusal(UNAVAILABLE, msg("base_unrelated", base))
    # Слияние ждет коммита: вливаемая база уже в файлах, и от прежней точки ее правки вошли бы в дифф задачи.
    merged = git(workdir, "merge-base", "MERGE_HEAD", *refs)
    if merged and git(workdir, "merge-base", "--is-ancestor", found.strip(), merged.strip()) is not None:
        found = merged
    return found.strip()


def changed(workdir: Path, commit: str) -> list[str]:
    """Returns files that differ from a commit, uncommitted and untracked ones included."""
    return sorted(_files(workdir, "diff", "--name-only", "--no-renames", "-z", commit, "--")
                  | _files(workdir, "ls-files", "--others", "--exclude-standard", "-z"))


def files(workdir: Path) -> list[str]:
    """Returns all files of the working copy that git does not ignore."""
    return sorted(_files(workdir, "ls-files", "--cached", "--others", "--exclude-standard", "-z"))


def read_at(workdir: Path, ref: str, path: str) -> bytes | None:
    """Returns a file at a commit."""
    return _output(workdir, "cat-file", "blob", f"{ref}:{path}")


def _output(workdir: Path, *args: str) -> bytes | None:
    done = _run(workdir, *args)
    return done.stdout if done.returncode == 0 else None


# Сбой команды - отказ, а не пустой список.
def _files(workdir: Path, *args: str) -> set[str]:
    """Returns files that a git command lists."""
    done = _run(workdir, *args)
    if done.returncode:
        raise Refusal(UNAVAILABLE, msg("git_command_failed", args[0], done.stderr.decode("utf-8", "replace").strip()))
    return set(filter(None, done.stdout.decode("utf-8", "replace").split("\0")))


def _run(workdir: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(["git", *args], cwd=workdir, capture_output=True, check=False)
    except FileNotFoundError:
        text = msg("git_missing") if workdir.is_dir() else msg("workdir_gone", workdir)
        raise Refusal(UNAVAILABLE, text) from None
