"""Kit releases: the download source and the machine cache."""

import base64
import hashlib
import os
import re
import shutil
import sys
import tarfile
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import IO, Any
from urllib.parse import unquote

from ..config import machine
from ..config.project import Project, read_lock
from ..lib import yaml
from ..lib.json_schema import Schemas, describe
from ..lib.refusal import INVALID, UNAVAILABLE, Refusal, damaged
from ..messages import msg

_SUM_FILE = "agent-harness.sha256"
_FILES_SUM = ".files.sha256"
_VERSION = r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?"
_TIMEOUT = 60


def latest() -> tuple[str, str]:
    """Returns the version and the archive checksum of the latest published release."""
    with _open(f"{_source()}/latest/download/{_SUM_FILE}") as response:
        text = response.read(4096).decode("utf-8", "replace")
    found = re.fullmatch(rf"([0-9a-f]{{64}}) [ *]agent-harness-({_VERSION})\.tar\.gz\s*", text)
    if not found:
        raise Refusal(UNAVAILABLE, msg("latest_no_archive", _SUM_FILE))
    return found[2], found[1]


def cached(version: str) -> Path:
    """Returns the cache directory of a release, present or not."""
    return machine.cache() / "kit" / version


def pinned(project: Project | None) -> tuple[Path, str]:
    """Returns the cache directory of the release pinned by lock.json and the checksum of its archive."""
    if project is None:
        raise Refusal(INVALID, msg("no_project"))
    lock = read_lock(project, machine.RELEASE)
    return cached(lock["kit"]), lock["sha256"]


def checksum(release: Path) -> str:
    """Returns the archive checksum a cached release was installed with."""
    try:
        return (release / ".sha256").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def order(version: str) -> tuple[Any, ...]:
    """Returns the SemVer sort key."""
    core, _, pre = version.partition("-")
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")) if pre else ()
    return *map(int, core.split(".")), not pre, parts


def latest_cached() -> Path | None:
    """Returns the newest release in the cache."""
    try:
        found = [path for path in (machine.cache() / "kit").iterdir() if re.fullmatch(_VERSION, path.name)]
    except FileNotFoundError:
        return None
    return max(found, key=lambda path: order(path.name), default=None)


def usable(release: Path) -> None:
    """Refuses a release that is missing, damaged or does not support this machine."""
    version = release.name
    if not release.is_dir():
        raise Refusal(UNAVAILABLE, msg("release_missing", version))
    try:
        kit = yaml.load((release / "kit.json").read_text(encoding="utf-8"))
        problems = Schemas(release).check(kit, "kit")
    except (OSError, ValueError) as error:
        raise damaged(release, "kit.json", error) from None
    if problems:
        raise damaged(release, "kit.json", describe(problems))
    needed = kit["python"].removeprefix(">=")
    if sys.version_info[:2] < tuple(map(int, needed.split("."))):
        raise Refusal(UNAVAILABLE, msg("release_needs_python", version, needed))
    if system() not in kit["platforms"]:
        raise Refusal(UNAVAILABLE, msg("release_wrong_system", version, system()))


def install(version: str, expected: str) -> Path:
    """Puts a release into the cache unless it is there intact."""
    release = cached(version)
    if _intact(release, expected):
        return release
    release.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=release.parent, prefix=".download-") as temp:
        archive = Path(temp) / "archive.tar.gz"
        name = f"agent-harness-{version}.tar.gz"
        fetch(f"{_source()}/download/v{version}/{name}", archive, expected)
        tree = Path(temp) / version
        try:
            _unpack(archive, tree)
        except (tarfile.TarError, OSError, EOFError) as error:
            raise Refusal(UNAVAILABLE, msg("archive_unpack", name, error)) from None
        (tree / ".sha256").write_text(expected, encoding="utf-8")
        (tree / _FILES_SUM).write_text(_files_sum(tree), encoding="utf-8")
        usable(tree)
        try:
            if release.exists():
                release.rename(Path(temp) / "old")
            os.rename(tree, release)
        except OSError:
            # Тот же выпуск успел поставить соседний процесс, например сборка с общим кешем.
            if not _intact(release, expected):
                raise
    return release


def fetch(url: str, archive: Path, expected: str) -> None:
    """Downloads an archive and refuses another checksum."""
    digest = hashlib.sha256()
    with _open(url) as response, archive.open("wb") as out:
        while chunk := response.read(1 << 16):
            digest.update(chunk)
            out.write(chunk)
    if digest.hexdigest() != expected:
        raise Refusal(UNAVAILABLE, msg("archive_sum", url.rpartition("/")[2], digest.hexdigest(), expected))


def system() -> str:
    """Returns the name of this system in declarations."""
    return {"linux": "linux", "darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)


def mirror() -> str | None:
    """Returns the mirror of the machine config."""
    try:
        data = yaml.load(machine.config_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise Refusal(INVALID, f"{machine.config_file()}: {error}") from None
    found = data.get("mirror") if isinstance(data, dict) else None
    return found.rstrip("/") if isinstance(found, str) and found else None


@contextmanager
def _open(url: str) -> Iterator[IO[bytes]]:
    # Импорт HTTP занимает десятую часть времени короткой команды, а нужен только загрузке.
    import http.client
    import urllib.request

    # В адресе зеркала бывает пароль: urllib его не понимает, в сообщение и на другой хост он не попадает.
    found = re.fullmatch(r"([^:/]+://)([^/]*)@(.*)", url)
    address, login = (found[1] + found[3], unquote(found[2])) if found else (url, "")
    try:
        request = urllib.request.Request(address)
        if login:
            request.add_unredirected_header("Authorization", f"Basic {base64.b64encode(login.encode()).decode()}")
        with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
            yield response
    except (OSError, ValueError, http.client.HTTPException) as error:
        # Отказ разбора адреса повторяет его кусками, в том числе пароль.
        wrong = isinstance(error, (ValueError, http.client.InvalidURL))
        cause = msg("address_invalid") if wrong else getattr(error, "reason", error)
        raise Refusal(UNAVAILABLE, msg("download_failed", machine.without_login(address), cause)) from None


def _source() -> str:
    default: str = machine.kit()["releases"]
    return mirror() or default


def _intact(release: Path, expected: str) -> bool:
    """Tells whether a cached release has the expected archive checksum and the files it was installed with."""
    try:
        return checksum(release) == expected and _files_sum(release) == (release / _FILES_SUM).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False


# Ссылки и пути вне каталога - отказ.
def _unpack(archive: Path, target: Path) -> None:
    """Unpacks files of the single top directory."""
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or re.search(r"[\\:]", member.name) or \
                    not (member.isdir() or member.isreg()):
                raise Refusal(UNAVAILABLE, msg("archive_unsafe", member.name))
            inner = target.joinpath(*path.parts[1:])
            if member.isdir():
                inner.mkdir(parents=True, exist_ok=True)
                continue
            inner.parent.mkdir(parents=True, exist_ok=True)
            source = tar.extractfile(member)
            assert source is not None
            with source, inner.open("wb") as out:
                shutil.copyfileobj(source, out)


def _files_sum(release: Path) -> str:
    """Returns the checksum of the release files."""
    digest = hashlib.sha256()
    for path in sorted(release.rglob("*")):
        # Байткод Python пишет в кеш сам.
        if path.is_file() and path.parent.name != "__pycache__" and path.name not in (".sha256", _FILES_SUM):
            digest.update(f"{path.relative_to(release).as_posix()}\0".encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()
