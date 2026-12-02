"""Загрузчик agent-harness: ставит в кеш архив версии из .harness/state/lock.json и передает команду утилите ah.

    python3 .harness/ah.py install [--archive <архив>]   # Windows: py -3 .harness/ah.py install
    python3 .harness/ah.py upgrade [--version <версия> | --commit <ветка или коммит>]  # ветка, lock и PR
    python3 .harness/ah.py change                         # смена настроек в терминале: вопросы с прежними ответами, затем apply
    python3 .harness/ah.py apply                          # правка манифеста: слой и ответы по манифесту, без вопросов
    python3 .harness/ah.py doctor                         # зависимости комплекта против машины
    .harness/hooks/python.cmd .harness/ah.py hook [--fetch] <хук> [аргументы]  # хук агента: слой версии lock, затем .harness/hooks/<хук>

Кеш хранит версию под ее kit.tree. Версии нет в кеше - загрузчик собирает комплект из kit.commit репозитория
kit.repository, а без kit.commit скачивает архив выпуска; файлы любого источника сверяются с kit.tree.

Хук сессии вне конвейера загрузчик не передает и слой не ставит: ответ пустой, кроме отказа чтения
.harness/settings.env.
"""

from __future__ import annotations

from functools import lru_cache
import json
import os
import re
import runpy
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / ".harness" / "hooks"
RECORD = "harness/installed.json"
OWN_ARCHIVE = ("init", "apply", "review")
CACHE = Path(os.environ.get("AGENT_HARNESS_CACHE") or Path.home() / ".cache" / "agent-harness")
FAULTS = (OSError, ValueError, LookupError, TypeError, AttributeError, subprocess.SubprocessError)
START_HOOK = "session-start"
RELEASE_SKILL = "release"
PIPELINE_RUN = "pipeline-run.py"
AGENT_RUN = "HARNESS_AGENT_RUN"
EDITS = {"edit", "write", "multiedit", "notebookedit", "applypatch", "strreplace", "delete"}
SETTINGS = re.compile(r"\.harness[/\\\\]+settings\.env\b")
MSG_unpinned='ah: в .harness/state/lock.json нет kit.tree: комплект ставится командой apply --archive'
MSG_shape='ah: архив %s - не комплект agent-harness: в нем нет одного каталога с ah.py'
MSG_no_archive='ah: после --archive нужен путь к архиву'
MSG_built='ah: файлы архива %s не сходятся с kit.tree %s из lock.json'
MSG_unbuilt='ah: kit.py build в исходнике %s не собрал архив'
MSG_uncached='ah: версии %s нет в кеше %s или ее файлы там изменены: передайте архив флагом --archive'
MSG_download='ah: архив выпуска %s не скачан: %s. Передайте архив флагом --archive'
MSG_fetch='ah: коммит %s комплекта не получен из %s: %s. Передайте архив флагом --archive'
MSG_offline='версии %s нет в кеше %s, а этот хук сеть не использует'
MSG_hook_usage='ah: после hook нужно имя хука из .harness/hooks'
MSG_hook_unknown='в .harness/hooks нет хука %s'
MSG_hook_refused='выполните python3 .harness/ah.py install: %s'
MSG_hook_runner='ah: хук %s не запущен: %s'
MSG_start_unplaced='ah: слой комплекта не поставлен, сессия идет без него: %s'
MSG_settings_read='Чтение .harness/settings.env закрыто агентам: файл держит токены и личные настройки человека. Нужную настройку назовите человеку, значение он задает сам.'
MSG_no_git_dir='ah: в %s нет каталога .git'
MSG_lock_unread='ah: .harness/state/lock.json не прочитан: %s'
MSG_lock_bom='ah: .harness/state/lock.json начинается с BOM: сохраните без BOM'
MSG_lock_broken='ah: .harness/state/lock.json - не JSON в UTF-8: %s'
MSG_lock_kit='ah: в .harness/state/lock.json поле kit - не объект'
MSG_no_git='ah: git не найден в PATH: установите Git'
MSG_old_python='ah: Python %s не распаковывает архив безопасно: нужен Python 3.11.4 или новее'
MSG_junction='ah: ссылка %s на версию в кеше не создана: %s'
MSG_link_busy='ah: файл блокировки %s не создан за 30 с: ссылку на версию меняет другой процесс или каталог кеша закрыт для записи'
MSG_failed='ah: %s'


def msg(key: str, *args: object) -> str:
    return globals()["MSG_" + key] % args


def tree_digest(files) -> str:
    import hashlib

    return hashlib.sha256("".join(f"{name}\0{hashlib.sha256(data).hexdigest()}\n"
                                  for name, data in sorted(files)).encode("utf-8")).hexdigest()


def genuine(top: Path, tree: str) -> bool:
    return (top / "ah.py").is_file() and tree_digest(
        (path.relative_to(top).as_posix(), path.read_bytes()) for path in top.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts) == tree


def unpacked(archive: Path, home: Path, tree: str) -> Path:
    import shutil
    import tarfile
    import tempfile

    if not hasattr(tarfile, "data_filter"):
        sys.exit(msg("old_python", ".".join(map(str, sys.version_info[:3]))))
    CACHE.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".unpack-", dir=CACHE))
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
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return home


def git(*args: str, **options) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, **options)
    except FileNotFoundError:
        sys.exit(msg("no_git"))


def isolated() -> dict:
    local = set(git("rev-parse", "--local-env-vars").stdout.split())
    local -= {"GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"}
    return {key: value for key, value in os.environ.items() if key not in local}


def built(source: Path, commit: bool = False) -> Path:
    import shutil
    import tempfile

    CACHE.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix=".build-", dir=CACHE))
    if subprocess.run([sys.executable, str(source / "tools" / "kit.py"), "build", "--out", str(out), *(["--commit"] if commit else [])],
                      stdout=subprocess.DEVNULL, env=isolated()).returncode:
        shutil.rmtree(out, ignore_errors=True)
        sys.exit(msg("unbuilt", source))
    (found,) = out.glob("*.tar.gz")
    return found


def fetched(repository: str, ref: str) -> Path:
    import shutil
    import tempfile

    CACHE.mkdir(parents=True, exist_ok=True)
    work, env = Path(tempfile.mkdtemp(prefix=".fetch-", dir=CACHE)), isolated()
    for command in (["init", "-q"], ["fetch", "-q", "--depth", "1", repository, ref], ["checkout", "-q", "--detach", "FETCH_HEAD"]):
        try:
            done = git("-C", str(work), *command, timeout=300, env=env)
        except subprocess.TimeoutExpired as error:
            shutil.rmtree(work, ignore_errors=True)
            raise OSError(str(error)) from None
        if done.returncode:
            shutil.rmtree(work, ignore_errors=True)
            raise OSError(done.stderr.strip())
    return work


def from_source(source: Path, tree: str) -> Path:
    import shutil

    archive = built(source, True)
    try:
        return unpacked(archive, CACHE / tree, tree)
    finally:
        shutil.rmtree(archive.parent, ignore_errors=True)


def release(kit: dict) -> str:
    return f"{kit['repository']}/releases/download/v{kit['version']}/{kit['name']}-{kit['version']}.tar.gz"


def downloaded(kit: dict) -> Path:
    import shutil
    import tempfile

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


def place(kit: dict, archive: "Path | None", home: Path, tree: str, network: bool = True) -> None:
    import shutil

    if archive is None and not network:
        sys.exit(msg("offline", tree[:12], CACHE))
    if archive is not None:
        unpacked(archive, home, tree)
    elif kit.get("commit") and kit.get("repository"):
        try:
            source = fetched(kit["repository"], kit["commit"])
        except OSError as error:
            sys.exit(msg("fetch", kit["commit"][:12], kit["repository"], error))
        try:
            from_source(source, tree)
        finally:
            shutil.rmtree(source, ignore_errors=True)
    elif kit.get("repository"):
        try:
            downloaded_archive = downloaded(kit)
        except OSError as error:
            sys.exit(msg("download", release(kit), error))
        try:
            unpacked(downloaded_archive, home, tree)
        finally:
            downloaded_archive.unlink(missing_ok=True)
    else:
        sys.exit(msg("uncached", tree[:12], CACHE))


def locked() -> dict:
    try:
        raw = (ROOT / ".harness/state/lock.json").read_bytes()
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


def pinned() -> dict:
    kit = locked()
    if not kit.get("tree"):
        sys.exit(msg("unpinned"))
    return kit


def prepared(archive: "Path | None", network: bool = True) -> Path:
    kit = pinned()
    tree = kit["tree"]
    home = CACHE / tree
    if not genuine(home, tree):
        place(kit, archive, home, tree, network)
    link = ROOT / ".harness" / "kit"
    if os.path.realpath(link) != os.path.realpath(home):
        guard = claimed(CACHE / ".link.lock")
        try:
            if os.path.realpath(link) != os.path.realpath(home):
                relinked(link, home)
        finally:
            guard.unlink(missing_ok=True)
    return link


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


def git_dir(root: Path) -> Path:
    folder = root / ".git"
    if folder.is_file():
        folder = root / folder.read_text(encoding="utf-8").partition(":")[2].strip()
    if not folder.is_dir():
        raise FileNotFoundError(msg("no_git_dir", root))
    return folder


@lru_cache(maxsize=None)
def harness_root(root: Path) -> Path:
    folder = git_dir(root)
    common = folder / "commondir"
    if common.is_file():
        folder = folder / common.read_text(encoding="utf-8").strip()
    return folder.resolve() / "harness"


def sessions_dir(root: Path) -> Path:
    return harness_root(root) / "sessions"


def session_file(root: Path, session: str) -> Path:
    import hashlib

    name = hashlib.sha256(json.dumps(session, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return sessions_dir(root) / (name[:32] + ".json")


def skill_call(prompt: str, root: Path) -> "re.Match | None":
    try:
        doc = json.loads((root / ".harness" / "methodology.json").read_text(encoding="utf-8"))["processes"]["develop"]["doc"]
    except (OSError, ValueError, LookupError, TypeError):
        return None
    names = "|".join(re.escape(name) for name in (Path(str(doc)).parent.name, RELEASE_SKILL) if name)
    return re.match(rf"\s*[/$](?P<skill>{names})(?=\s|$)", prompt) if doc else None


def tool(payload: dict) -> str:
    return re.sub(r"[^a-z]", "", str(payload.get("tool_name") or "").lower())


def secret_read(payload: dict) -> bool:
    inputs = payload.get("tool_input")
    if not isinstance(inputs, dict):
        inputs = {key: payload[key] for key in ("file_path", "command") if key in payload}
    return tool(payload) not in EDITS and bool(SETTINGS.search(json.dumps(inputs)))


def parsed(given: bytes) -> dict:
    try:
        payload = json.loads(given.decode("utf-8", "replace") or "{}")
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def piped(payload: dict) -> bool:
    if os.environ.get(AGENT_RUN):
        return True
    if payload.get("prompt") and skill_call(str(payload["prompt"]), ROOT):
        return True
    if PIPELINE_RUN in json.dumps(payload.get("tool_input")):
        return True
    session = str(payload.get("session_id") or payload.get("conversation_id") or "")
    try:
        return bool(session) and session_file(ROOT, session).is_file()
    except OSError:
        return False


def placed_tree() -> str:
    try:
        return json.loads((git_dir(ROOT) / RECORD).read_text(encoding="utf-8")).get("kit", "")
    except (OSError, ValueError, AttributeError):
        return ""


def hook_script(name: str) -> "Path | None":
    return next((HOOKS / (name + suffix) for suffix in (".py", ".sh", ".ps1") if (HOOKS / (name + suffix)).is_file()), None)


def installed(network: bool) -> str:
    done = utility(prepared(None, network), ["install"], stdout=sys.stderr, stderr=subprocess.PIPE, text=True)
    sys.stderr.write(done.stderr)
    said = [line for line in done.stderr.splitlines() if line.strip()]
    return "" if done.returncode == 0 else said[-1] if said else str(done.returncode)


def refused(said: str, name: str, rest: list[str]) -> int:
    if name == "cursor-relay" or rest[:1] == ["cursor"]:
        answer = {"continue": False, "user_message": said} if rest[1:2] == ["prompt"] else \
            {"permission": "deny", "user_message": said, "agent_message": said}
        print(json.dumps(answer, ensure_ascii=False))
        return 0
    print(said, file=sys.stderr)
    return 0 if "stop" in rest else 2


def hook_ready(name: str, network: bool) -> Path:
    script = hook_script(name)
    tree = locked().get("tree")
    if script is None or (tree and placed_tree() != tree):
        reason = installed(network)
        script = hook_script(name)
        if reason or script is None:
            sys.exit(reason or msg("hook_unknown", name))
    return script


def hook(script: Path, name: str, rest: list[str], given: "bytes | None") -> int:
    import io

    os.environ["AGENT_PROJECT_DIR"] = ROOT.as_posix()
    if script.suffix == ".py":
        if given is not None:
            sys.stdin = io.TextIOWrapper(io.BytesIO(given), encoding=sys.stdin.encoding, errors=sys.stdin.errors)
        sys.argv, sys.path[0] = [str(script), *rest], str(script.parent)
        runpy.run_path(str(script), run_name="__main__")
        return 0
    if script.suffix == ".sh":
        sys.path.insert(0, str(ROOT / ".harness" / "lib"))
        from executables import bash
        command = [bash(), str(script), *rest]
    else:
        command = ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *rest]
    try:
        return subprocess.run(command, cwd=ROOT, input=given).returncode
    except OSError as error:
        print(msg("hook_runner", name, error), file=sys.stderr)
        return 1


def main(args: list[str]) -> int:
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    hooked, archive, given = args[0] == "hook", None, None
    if hooked:
        network = args[1:2] == ["--fetch"]
        at = 2 if network else 1
        if at == len(args) or not args[at].replace("-", "").isalnum():
            sys.exit(msg("hook_usage"))
        name, rest = args[at], args[at + 1:]
        if name != START_HOOK:
            given = sys.stdin.buffer.read() if sys.stdin else b""
            payload = parsed(given)
            if secret_read(payload):
                return refused(msg("settings_read"), name, rest)
            if not piped(payload):
                return 0
    elif "--archive" in args and args[0] not in OWN_ARCHIVE:
        at = args.index("--archive")
        if at + 1 == len(args):
            sys.exit(msg("no_archive"))
        archive = Path(args[at + 1])
        del args[at:at + 2]
    try:
        found = hook_ready(name, network) if hooked else prepared(archive)
    except (SystemExit, *FAULTS) as error:
        reason = str(error.code) if isinstance(error, SystemExit) else msg("failed", str(error) or type(error).__name__)
        if hooked and name == START_HOOK:
            said = msg("start_unplaced", reason)
            if rest[:1] == ["claude"]:
                print(json.dumps({"systemMessage": said}, ensure_ascii=False))
            else:
                print(said, file=sys.stderr)
            return 0
        if hooked:
            return refused(msg("hook_refused", reason), name, rest)
        sys.exit(reason)
    return hook(found, name, rest, given) if hooked else utility(found, args).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
