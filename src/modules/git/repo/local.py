"""Local git: commands, branches and working copies."""

import time
from pathlib import Path

from core.api import config, process
from core.api.types import ApiError

from ..messages import msg

# Предупреждения и подписи попали бы в разбираемый вывод, решенный rerere конфликт не назвал бы себя, а из подпапки diff не
# назвал бы файлы вне ее.
_OPTIONS = ("-c", "core.safecrlf=false", "-c", "log.showSignature=false", "-c", "rerere.autoUpdate=false", "-c", "diff.relative=false")
_FETCH = ("fetch", "--quiet", "--prune", "origin")
# Хостинг, который принял соединение и молчит, иначе держал бы запуск без конца.
_SECONDS = {"fetch": 600, "push": 600, "ls-remote": 60}


def attempt(*args: str, cwd: Path | None = None) -> tuple[bool, str]:
    """Runs git and returns whether it succeeded, with its output."""
    done = process.run(["git", *_OPTIONS, *args], cwd=str(cwd) if cwd else None, timeout=_SECONDS.get(args[0]))
    if done["timedOut"]:
        raise ApiError(msg("git_late", args[0], _SECONDS[args[0]]))
    return done["exitCode"] == 0, done["output"]


def raw(*args: str, cwd: Path | None = None) -> str:
    """Returns the output of git, which has to succeed, as it is."""
    ok, output = attempt(*args, cwd=cwd)
    if not ok:
        raise ApiError(msg("git_refused", args[0], output.strip()))
    return output


def git(*args: str, cwd: Path | None = None) -> str:
    """Returns the output of git, which has to succeed, without spaces around it."""
    return raw(*args, cwd=cwd).strip()


def names(*args: str, cwd: Path | None = None) -> list[str]:
    """Returns the names git separates by zero bytes."""
    return [name for name in raw(*args, cwd=cwd).split("\0") if name]


def commit(ref: str, cwd: Path | None = None) -> str:
    """Returns the commit of a ref, empty without the ref."""
    ok, output = attempt("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", cwd=cwd)
    return output.strip() if ok else ""


def local(branch: str) -> str:
    """Returns the head of a branch in the clone, empty without it."""
    return commit(f"refs/heads/{branch}")


def remote(branch: str) -> str:
    """Returns the head of a branch at origin as of the last fetch, empty without it."""
    return commit(f"refs/remotes/origin/{branch}")


def head_of(branch: str) -> str:
    """Returns the head of a branch that has to exist."""
    found = local(branch)
    if not found:
        raise ApiError(msg("branch_absent", branch))
    return found


def known_base() -> str:
    """Returns the base branch of the project, empty when nothing names it."""
    if found := config.get("base"):
        return str(found)
    ok, output = attempt("symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return output.strip().removeprefix("origin/") if ok else ""


def base_branch() -> str:
    """Returns the base branch of the project."""
    found = known_base()
    if not found:
        raise ApiError(msg("base_unset"))
    return found


def at_origin(base: str) -> str:
    """Returns the head of a base that origin has to have."""
    found = remote(base)
    if not found:
        raise ApiError(msg("base_absent", base))
    return found


def fetch() -> None:
    """Reads the branches of origin."""
    # Параллельная задача этого же клона держит блокировку тех же ссылок недолго.
    for pause in (0.2, 0.4, 0.8):
        ok, output = attempt(*_FETCH)
        if ok:
            return
        if "refs/remotes/" not in output:
            break
        time.sleep(pause)
    git(*_FETCH)


def push(branch: str) -> None:
    """Pushes a branch to the same name at origin."""
    git("push", "--quiet", "origin", f"refs/heads/{branch}:refs/heads/{branch}")


def replace(branch: str, there: str, made: str) -> None:
    """Puts a commit into a branch at origin in place of its head, empty for a new branch."""
    git("push", "--quiet", f"--force-with-lease=refs/heads/{branch}:{there}", "origin", f"{made}:refs/heads/{branch}")


def contains(commit_: str, part: str) -> bool:
    """Tells whether the history of a commit has another commit."""
    return attempt("merge-base", "--is-ancestor", part, commit_)[0]


def current() -> str:
    """Returns the branch that stands in this working copy, empty for a detached one."""
    return attempt("symbolic-ref", "--quiet", "--short", "HEAD")[1].strip()


def require_here(branch: str) -> None:
    """Refuses a working copy where another branch stands."""
    here = current()
    if here != branch:
        raise ApiError(msg("branch_not_here", here or commit("HEAD"), branch))


def edited(cwd: Path | None = None) -> bool:
    """Tells whether a working copy has uncommitted changes and refreshes the index when only line ends differ."""
    # status называет правкой и файл, у которого сменились одни концы строк: содержимое сверяет diff. Новый файл в подмодуле
    # diff без ключа не видит.
    listed = names("status", "--porcelain", "--untracked-files=normal", "-z", cwd=cwd)
    if any(not line.startswith(" M ") for line in listed) or listed and not attempt(
            "diff", "--quiet", "--ignore-submodules=none", cwd=cwd)[0]:
        return True
    if listed:   # иначе git не вольет и не переключит ветку, где такой файл другой: add обновит о нем запись индекса
        attempt("add", "--update", cwd=cwd)
    return False


def require_clean(copy: Path) -> None:
    """Refuses a working copy with uncommitted changes."""
    if edited(copy):
        raise ApiError(msg("copy_edited", copy))


def top() -> Path:
    """Returns the root of the current working copy."""
    return Path(git("rev-parse", "--show-toplevel"))


def main_clone() -> Path:
    """Returns the main clone, which holds .ah/."""
    shared = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    return shared.parent if shared.name == ".git" else top()


def copies() -> dict[Path, str]:
    """Returns the branches of working copies, empty for a detached one."""
    found: dict[Path, str] = {}
    for record in git("worktree", "list", "--porcelain", "-z").split("\0\0"):
        fields = dict(field.partition(" ")[::2] for field in record.split("\0") if field)
        path = Path(fields.get("worktree", ""))
        if "worktree" in fields and path.is_dir():
            found[path.resolve()] = fields.get("branch", "").removeprefix("refs/heads/")
    return found


def copy_of(branch: str) -> Path | None:
    """Returns the working copy where a branch stands."""
    return next((path for path, name in copies().items() if name == branch), None)


def leave(clone: Path, base: str) -> None:
    """Puts the base into the main clone, without its branch if that stands elsewhere."""
    if not attempt("switch", "--quiet", base, cwd=clone)[0]:
        git("switch", "--quiet", "--detach", at_origin(base), cwd=clone)


def note_shared(branch: str, head: str) -> None:
    """Remembers that a head of a branch has commits of others."""
    git("update-ref", _shared(branch), head)


def shared(branch: str) -> bool:
    """Tells whether origin has got commits of others in a branch."""
    return bool(commit(_shared(branch)))


def note_pushed(branch: str, head: str) -> None:
    """Remembers the head of a branch at origin that the kit knows."""
    git("update-ref", _pushed(branch), head)


def pushed(branch: str) -> str:
    """Returns the head the kit has pushed last."""
    return commit(_pushed(branch))


def note_base(branch: str, base: str) -> None:
    """Remembers the base of a task branch."""
    git("symbolic-ref", _base(branch), f"refs/remotes/origin/{base}")


def base_of(branch: str) -> str:
    """Returns the base of a task branch, empty when it is not known."""
    ok, output = attempt("symbolic-ref", "--quiet", _base(branch))
    base = output.strip().removeprefix("refs/remotes/origin/") if ok else ""
    return base if base and (remote(base) or local(base)) else known_base()


def forget(branch: str) -> None:
    """Deletes a branch and what is remembered about it."""
    if local(branch):
        git("branch", "--quiet", "-D", branch)
    # После ветки: оборванной уборке нужна база.
    for ref in (_pushed(branch), _shared(branch), _base(branch)):
        git("update-ref", "--no-deref", "-d", ref)


def _shared(branch: str) -> str:
    return f"refs/ah/shared/{branch}"


# Ссылки, а не git config: файл настроек у параллельных задач один, и запись в него падает на чужой блокировке.
def _pushed(branch: str) -> str:
    return f"refs/ah/pushed/{branch}"


def _base(branch: str) -> str:
    return f"refs/ah/base/{branch}"
