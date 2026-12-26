"""Commits: what a ref of origin has and what stands on an environment."""

from core.api import process, secrets
from core.api.types import ApiError, ProcessResult

from ..messages import msg
from .settings import filled, of

_SECONDS = 60
_TAIL = 2000


def at_origin(ref: str) -> str:
    """Returns the commit of a branch or a tag at origin."""
    # У тега с сообщением коммит стоит под именем с ^{}.
    wanted = [f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}", f"refs/heads/{ref}"]
    done = process.run(["git", "ls-remote", "origin", *wanted], timeout=_SECONDS)
    if done["timedOut"]:
        raise ApiError(msg("command_late", "git ls-remote", _SECONDS))
    if done["exitCode"]:
        raise ApiError(msg("origin_refused", tail(done)))
    found = {name: sha for sha, _, name in (line.partition("\t") for line in done["output"].splitlines())}
    commit = next((found[name] for name in wanted if name in found), None)
    if commit is None:
        raise ApiError(msg("origin_ref_absent", ref))
    return commit


def stands(name: str, ref: str, sha: str) -> bool:
    """Tells whether the revision of an environment is a commit."""
    done = run(filled(of(name)["revision"], ref), timeout=_SECONDS)
    if done["timedOut"]:
        raise ApiError(msg("command_late", f"environments.{name}.revision", _SECONDS))
    if done["exitCode"]:
        raise ApiError(msg("revision_failed", name, done["exitCode"], tail(done)))
    return sha in done["output"].split()   # рядом бывают предупреждения из stderr


def run(command: str, *, env: dict[str, str] | None = None, timeout: float | None = None) -> ProcessResult:
    """Runs a command of the settings from the root of the working copy."""
    top = process.run(["git", "rev-parse", "--show-toplevel"])["output"].strip()
    return process.run(command, cwd=top, env=env, timeout=timeout)


def tail(done: ProcessResult) -> str:
    """Returns the end of the output of a command without secrets."""
    # Маска ищет значение целиком: обрезанный секрет она не узнает.
    return secrets.mask(done["output"]).strip()[-_TAIL:]
