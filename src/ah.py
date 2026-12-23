"""Entry point ah: finds the release pinned by the project and hands the command over to it."""

import importlib
import json
import re
import sys
from pathlib import Path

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


def _latest(command: str) -> Path:
    from core.install import release

    found = release.latest_cached() if command == "init" else None
    return found or release.install(*release.latest())


def _run(args: list[str]) -> int:
    from core.config.project import find
    from core.install import release

    commands = json.loads((_OWN / "core" / "commands.json").read_text(encoding="utf-8"))["commands"]
    project = find(Path.cwd())
    pinned = project is not None and project.lock_file.exists()
    command = args[0] if args else ""
    runner = commands.get(command, {}).get("runner", "lock")
    if runner != "lock":
        from core.cli.console.usage import parse

        if "--help" in args or "-h" in args:
            print(commands[command]["usage"])
            return 0
        invocation = parse(commands[command], args[1:])
        if runner == "launcher":
            code: int = importlib.import_module(f"core.cli.{command}").run(invocation)
            return code
    if command in ("", "-h", "--help") and not pinned:
        return _hand_over(_OWN, args)
    # init ставит выпуск проекту без lock.json, upgrade - проекту с ним; остальное идет по закрепленному.
    if project and runner == "latest" and pinned == (command == "upgrade"):
        target = _latest(command)
        if command == "upgrade":
            # Зеркало бывает старше проекта, а sync исполняет только закрепленный или новый выпуск.
            target = max(release.pinned(project)[0], target, key=lambda path: release.order(path.name))
    else:
        target = release.pinned(project)[0]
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
