from __future__ import annotations

import subprocess
from collections.abc import Mapping

from manifest import root
from platform_messages import msg

NO_HOOKS = ("-c", "core.hooksPath=/dev/null")


class GitError(RuntimeError):
    pass


def git_run(*args: str, cwd: str | None = None, env: Mapping[str, str] | None = None, input: str | bytes | None = None,
            check: bool = True, hooks: bool = True, binary: bool = False,
            timeout: float | None = None) -> subprocess.CompletedProcess:
    text = {} if binary else {"text": True, "encoding": "utf-8", "errors": "replace"}
    done = subprocess.run(["git", "-c", "core.quotepath=false", *(() if hooks else NO_HOOKS), *args], cwd=cwd or root(),
                          env=env, input=input, capture_output=True, timeout=timeout, **text)
    if check and done.returncode:
        said = done.stderr.decode("utf-8", "replace") if binary else done.stderr
        raise GitError(msg("git_failed", " ".join(args), said.strip() or msg("exit_code", done.returncode)))
    return done


def git(*args: str, cwd: str | None = None, env: Mapping[str, str] | None = None, input: str | None = None,
        check: bool = True, hooks: bool = True) -> str:
    done = git_run(*args, cwd=cwd, env=env, input=input, check=check, hooks=hooks)
    return "" if done.returncode else done.stdout.rstrip("\n")
