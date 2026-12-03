"""Загрузчик agent-harness: ставит в кеш архив версии из .harness/project/lock.json и передает команду утилите ah.

    python3 .harness/ah.py install [--archive <архив>]   # Windows: py -3 .harness/ah.py install
    python3 .harness/ah.py upgrade [--version <версия> | --new-archive <архив>]  # новая версия в текущей ветке
    python3 .harness/ah.py change                         # смена настроек в терминале: вопросы с прежними ответами, затем apply
    python3 .harness/ah.py apply                          # правка манифеста: слой и ответы по манифесту, без вопросов
    python3 .harness/ah.py doctor                         # зависимости комплекта против машины

Комплект версии лежит в кеше <имя>-<версия>/kit. Его нет - загрузчик скачивает архив выпуска kit.version
из kit.repository или берет архив флагом --archive и сверяет файлы с kit.tree. Сборку под манифест и
ссылку .harness/kit ставит install. Хуки агентов вызывают .harness/hooks/dispatch.py.
"""

from __future__ import annotations

import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWN_ARCHIVE = ("init", "apply", "review")
CACHE = Path(os.environ.get("AGENT_HARNESS_CACHE") or Path.home() / ".cache")
FAULTS = (OSError, ValueError, LookupError, TypeError, AttributeError, subprocess.SubprocessError)
LOCK = ".harness/project/lock.json"
MOVED_LOCK = ".harness/state/lock.json"
MSG_unpinned='ah: в .harness/project/lock.json нет kit.tree: комплект ставится командой apply --archive'
MSG_no_archive='ah: после --archive нужен путь к архиву'
MSG_shape='ah: архив %s - не комплект agent-harness: в нем нет одного каталога с ah.py'
MSG_built='ah: файлы архива %s не сходятся с kit.tree %s из lock.json'
MSG_uncached='ah: версии %s нет в кеше %s, а адреса выпуска в lock.json нет: передайте архив флагом --archive'
MSG_download='ah: архив выпуска %s не скачан: %s. Передайте архив флагом --archive'
MSG_offline='версии %s нет в кеше %s, а этот хук сеть не использует'
MSG_lock_unread='ah: .harness/project/lock.json не прочитан: %s'
MSG_lock_bom='ah: .harness/project/lock.json начинается с BOM: сохраните без BOM'
MSG_lock_broken='ah: .harness/project/lock.json - не JSON в UTF-8: %s'
MSG_lock_kit='ah: в .harness/project/lock.json поле kit - не объект'
MSG_old_python='ah: Python %s не распаковывает архив безопасно: нужен Python 3.11.4 или новее'
MSG_junction='ah: ссылка %s на версию в кеше не создана: %s'
MSG_link_busy='ah: файл блокировки %s не создан за 30 с: ссылку на версию меняет другой процесс или каталог кеша закрыт для записи'
MSG_failed='ah: %s'


def msg(key: str, *args: object) -> str:
    return globals()["MSG_" + key] % args


def tree_digest(files) -> str:
    return hashlib.sha256("".join(f"{name}\0{hashlib.sha256(data).hexdigest()}\n"
                                  for name, data in sorted(files)).encode("utf-8")).hexdigest()


def genuine(top: Path, tree: str) -> bool:
    return (top / "ah.py").is_file() and tree_digest(
        (path.relative_to(top).as_posix(), path.read_bytes()) for path in top.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts) == tree


def unpacked(archive: Path, home: Path, tree: str) -> Path:
    import tarfile

    if not hasattr(tarfile, "data_filter"):
        sys.exit(msg("old_python", ".".join(map(str, sys.version_info[:3]))))
    home.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".unpack-", dir=home.parent))
    try:
        with tarfile.open(archive) as tar:
            tar.extractall(work, filter="data")
        tops = [path for path in work.iterdir() if (path / "ah.py").is_file()]
        if len(tops) != 1:
            sys.exit(msg("shape", archive))
        if not genuine(tops[0], tree):
            sys.exit(msg("built", archive, tree))
        try:
            os.replace(tops[0], home)
        except OSError:
            if not genuine(home, tree):
                try:
                    os.replace(home, work / "stale")
                except FileNotFoundError:
                    pass
                try:
                    os.replace(tops[0], home)
                except OSError:
                    if not genuine(home, tree):
                        raise
        marked(home, tree)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return home


def marked(home: Path, tree: str) -> None:
    fresh = home.parent / f".kit.tree.{os.getpid()}"
    fresh.write_text(tree, encoding="utf-8")
    os.replace(fresh, home.parent / "kit.tree")


def cached(home: Path, tree: str) -> bool:
    if not (home / "ah.py").is_file():
        return False
    try:
        if (home.parent / "kit.tree").read_text(encoding="utf-8").strip() == tree:
            return True
    except OSError:
        pass
    if not genuine(home, tree):
        return False
    marked(home, tree)
    return True


def release(kit: dict) -> str:
    return f"{kit['repository']}/releases/download/v{kit['version']}/{kit['name']}-{kit['version']}.tar.gz"


def downloaded(kit: dict) -> Path:
    import urllib.request

    url = release(kit)
    CACHE.mkdir(parents=True, exist_ok=True)
    handle, path = tempfile.mkstemp(prefix=".download-", suffix=".tar.gz", dir=CACHE)
    try:
        with os.fdopen(handle, "wb") as out, urllib.request.urlopen(url, timeout=120) as response:
            shutil.copyfileobj(response, out)
    except OSError:
        Path(path).unlink(missing_ok=True)
        raise
    return Path(path)


def locked() -> dict:
    try:
        raw = (ROOT / (LOCK if (ROOT / LOCK).is_file() or not (ROOT / MOVED_LOCK).is_file() else MOVED_LOCK)).read_bytes()
    except OSError as error:
        sys.exit(msg("lock_unread", error))
    if raw.startswith(b"\xef\xbb\xbf"):
        sys.exit(msg("lock_bom"))
    try:
        lock = json.loads(raw.decode("utf-8"))
    except ValueError as error:
        sys.exit(msg("lock_broken", error))
    kit = lock.get("kit") if isinstance(lock, dict) else None
    if not isinstance(kit, dict):
        sys.exit(msg("lock_kit"))
    return kit


def home_of(kit: dict) -> Path:
    base = CACHE / f"{kit.get('name') or 'agent-harness'}-{kit['version']}"
    try:
        other = (base / "kit.tree").read_text(encoding="utf-8").strip() not in ("", kit.get("tree") or "")
    except OSError:
        other = False
    return (base.with_name(f"{base.name}-{kit['tree'][:12]}") if other and kit.get("tree") else base) / "kit"


def prepared(archive: "Path | None", network: bool = True) -> Path:
    kit = locked()
    tree = kit.get("tree") or sys.exit(msg("unpinned"))
    if not kit.get("version"):
        sys.exit(msg("uncached", tree[:12], CACHE))
    home = home_of(kit)
    if not cached(home, tree):
        if archive is None:
            if not network:
                sys.exit(msg("offline", kit["version"], home))
            if not all(kit.get(key) for key in ("repository", "name")):
                sys.exit(msg("uncached", kit["version"], home))
            try:
                archive = downloaded(kit)
            except OSError as error:
                sys.exit(msg("download", release(kit), error))
            try:
                unpacked(archive, home, tree)
            finally:
                archive.unlink(missing_ok=True)
        else:
            unpacked(archive, home, tree)
    return home


def linked(link: Path, target: Path) -> None:
    if os.path.realpath(link) != os.path.realpath(target):
        guard = claimed(target.parent / ".link.lock")
        try:
            if os.path.realpath(link) != os.path.realpath(target):
                relinked(link, target)
        finally:
            guard.unlink(missing_ok=True)


def claimed(guard: Path) -> Path:
    import time

    deadline = time.monotonic() + 30
    while True:
        try:
            os.close(os.open(guard, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            return guard
        except (FileExistsError, PermissionError):
            try:
                if time.time() - guard.stat().st_mtime > 10:
                    guard.unlink()
            except FileNotFoundError:
                pass
            if time.monotonic() > deadline:
                sys.exit(msg("link_busy", guard))
            time.sleep(0.05)


def relinked(link: Path, home: Path) -> None:
    if os.name == "nt":
        if link.is_symlink() or link.is_file():
            link.unlink()
        elif os.path.lexists(link):
            os.rmdir(link)
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(home)], capture_output=True, text=True)
        if done.returncode:
            sys.exit(msg("junction", link, (done.stderr or done.stdout).strip() or done.returncode))
        return
    if os.path.lexists(link) and not link.is_symlink():
        os.rmdir(link) if link.is_dir() else link.unlink()
    fresh = link.with_name(f".kit.{os.getpid()}.harness-new")
    fresh.unlink(missing_ok=True)
    fresh.symlink_to(home, target_is_directory=True)
    os.replace(fresh, link)


def utility(link: Path, args: list[str], **streams) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(link / "ah.py"), *args, "--target", str(ROOT)],
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, **streams)


def main(args: list[str]) -> int:
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "hook":
        sys.argv = [str(ROOT / ".harness" / "hooks" / "dispatch.py"), *args[1:]]
        runpy.run_path(sys.argv[0], run_name="__main__")
        return 0
    archive = None
    if "--archive" in args and args[0] not in OWN_ARCHIVE:
        at = args.index("--archive")
        if at + 1 == len(args):
            sys.exit(msg("no_archive"))
        archive = Path(args.pop(at + 1))
        del args[at]
    try:
        return utility(prepared(archive), args).returncode
    except FAULTS as error:
        sys.exit(msg("failed", str(error) or type(error).__name__))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
