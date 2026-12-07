from __future__ import annotations

import functools
import os
import subprocess
from collections.abc import Mapping

from manifest import root
from platform_messages import msg

# Для команд, которые меняют refs или дерево разбираемого PR: его хуки не исполняются.
NO_HOOKS = ("-c", "core.hooksPath=/dev/null")


class GitError(RuntimeError):
    pass


def token_env(env: Mapping[str, str] | None) -> Mapping[str, str] | None:
    import forge

    if not any(os.environ.get(name) for name in forge.token_names):
        return env
    return own_token_env() if env is None else forge.git_env(env)


@functools.cache
def own_token_env() -> dict[str, str]:
    import forge

    return forge.git_env()


def git_run(*args: str, cwd: str | None = None, env: Mapping[str, str] | None = None, input: str | bytes | None = None,
            check: bool = True, hooks: bool = True, auth: bool = False, binary: bool = False,
            timeout: float | None = None) -> subprocess.CompletedProcess:
    # Без quotepath=false путь с не-ASCII символами идет восьмеричными кодами, и гейт по измененным файлам
    # пропустит файл. Тот же флаг ставят installer/resources.py и hooks/code-cleanup.ps1.
    text = {} if binary else {"text": True, "encoding": "utf-8", "errors": "replace"}
    done = subprocess.run(["git", "-c", "core.quotepath=false", *(() if hooks else NO_HOOKS), *args], cwd=cwd or root(),
                          env=token_env(env) if auth else env, input=input, capture_output=True, timeout=timeout, **text)
    if check and done.returncode:
        said = done.stderr.decode("utf-8", "replace") if binary else done.stderr
        raise GitError(msg("git_failed", " ".join(args), said.strip() or msg("exit_code", done.returncode)))
    return done


# check=False - только у команды, чей ненулевой код - ответ, и у необязательной уборки и подкачки: пустой список
# вместо ошибки молча пропустил бы гейт. auth=True передают и worktree, merge, merge-tree и bundle: в частичном
# клоне они догружают объекты.
def git(*args: str, **options) -> str:
    done = git_run(*args, **options)
    return "" if done.returncode else done.stdout.rstrip("\n")
