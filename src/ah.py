"""Entry point ah: finds the release pinned by the project and hands the command over to it."""

import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.config.project import Project

_OWN = Path(__file__).resolve().parent


def _forget_core() -> None:
    for name in [name for name in sys.modules if name == "core" or name.startswith("core.")]:
        del sys.modules[name]


def _hand_over(release: Path, args: list[str]) -> int:
    """Runs the command by the code of a cached release in this process."""
    _forget_core()
    sys.path[:] = [str(release), *(path for path in sys.path if path != str(_OWN))]
    from core import cli

    code: int = cli.main(args, lambda: _silent(args))
    return code


def _silent(args: list[str]) -> bool:
    """Tells whether a module of the launcher package asks to hide refusals of the command."""
    word = args[0] if args else ""
    if not re.fullmatch(r"[a-z][a-z0-9-]*", word):
        return False
    try:
        # Объявление своего пакета: выпуска в кеше может не быть, или испорчен как раз он.
        module = json.loads((_OWN / "modules" / word / "module.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(data.get("silent") and args[1:1 + len(name.split())] == name.split()
               for name, data in module.get("commands", {}).items())


def _pinned(project: "Project | None") -> tuple[Path, str]:
    from core.config.project import read_lock
    from core.install import release
    from core.messages import msg
    from core.refusal import INVALID, Refusal

    if project is None:
        raise Refusal(INVALID, msg("no_project"))
    lock = read_lock(project, _OWN)
    return release.cached(lock["kit"]), lock["sha256"]


def _version(project: "Project | None") -> int:
    from core.messages import msg

    own = json.loads((_OWN / "kit.json").read_text(encoding="utf-8"))["version"]
    pinned = _pinned(project)[0].name if project and project.lock_file.exists() else "none"
    print(msg("version_line", own, pinned))
    return 0


def _install(project: "Project | None") -> int:
    from core.install import release
    from core.messages import msg

    target, checksum = _pinned(project)
    release.install(target.name, checksum)
    print(msg("release_installed", target.name))
    return 0


def _latest(command: str) -> Path:
    from core.install import release

    found = release.latest_cached() if command == "init" else None
    return found or release.install(*release.latest())


def _run(args: list[str]) -> int:
    from core.cli.usage import parse
    from core.config.project import find
    from core.install import release

    commands = json.loads((_OWN / "core" / "commands.json").read_text(encoding="utf-8"))["commands"]
    project = find(Path.cwd())
    pinned = project is not None and project.lock_file.exists()
    command = args[0] if args else ""
    runner = commands.get(command, {}).get("runner", "lock")
    if runner != "lock":
        if "--help" in args or "-h" in args:
            print(commands[command]["usage"])
            return 0
        parse(commands[command], args[1:])
    if runner == "launcher":
        return _version(project) if command == "version" else _install(project)
    if command in ("", "-h", "--help") and not pinned:
        return _hand_over(_OWN, args)
    # init ставит выпуск проекту без lock.json, upgrade - проекту с ним; остальное идет по закрепленному.
    if project and runner == "latest" and pinned == (command == "upgrade"):
        target = _latest(command)
        if command == "upgrade":
            # Зеркало бывает старше проекта, а sync исполняет только закрепленный или новый выпуск.
            target = max(_pinned(project)[0], target, key=lambda path: release.order(path.name))
    else:
        target = _pinned(project)[0]
    release.usable(target)
    return _hand_over(target, args)


def main() -> int:
    """Runs one ah command and returns its exit code."""
    args = sys.argv[1:]
    sys.path.insert(0, str(_OWN))
    from core.refusal import UNAVAILABLE, Refusal

    try:
        return _run(args)
    except Exception as error:
        if _silent(args):
            return 0
        if not isinstance(error, (Refusal, OSError)):
            raise
        print(f"ah: {error}", file=sys.stderr)
        return error.code if isinstance(error, Refusal) else UNAVAILABLE


if __name__ == "__main__":
    sys.exit(main())
