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
from ..lib import yaml
from ..lib.json_schema import Schemas, describe
from ..refusal import INVALID, UNAVAILABLE, Refusal

SOURCE = "https://github.com/antnkretv/agent-harness/releases"
SUM_FILE = "agent-harness.sha256"
_VERSION = r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?"
_TIMEOUT = 60


def _source() -> str:
    try:
        data = yaml.load(machine.config_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return SOURCE
    except yaml.YamlError as error:
        raise Refusal(INVALID, f"{machine.config_file()}: {error}") from None
    mirror = data.get("mirror") if isinstance(data, dict) else None
    return mirror.rstrip("/") if isinstance(mirror, str) and mirror else SOURCE


@contextmanager
def _open(url: str) -> Iterator[IO[bytes]]:
    # Импорт HTTP занимает десятую часть времени ah hook, а нужен только загрузке.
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
        cause = "the address is not valid" if wrong else getattr(error, "reason", error)
        raise Refusal(UNAVAILABLE, f"cannot download {machine.without_login(address)}: {cause}") from None


def latest() -> tuple[str, str]:
    """Returns the version and the archive checksum of the latest published release."""
    with _open(f"{_source()}/latest/download/{SUM_FILE}") as response:
        text = response.read(4096).decode("utf-8", "replace")
    found = re.fullmatch(rf"([0-9a-f]{{64}}) [ *]agent-harness-({_VERSION})\.tar\.gz\s*", text)
    if not found:
        raise Refusal(UNAVAILABLE, f"{SUM_FILE} of the latest release has no agent-harness archive")
    return found[2], found[1]


def cached(version: str) -> Path:
    """Returns the cache directory of a release, present or not."""
    return machine.cache() / "kit" / version


def checksum(release: Path) -> str:
    """Returns the archive checksum a cached release was installed with; empty when unknown."""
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
        raise Refusal(UNAVAILABLE, f"kit {version} is not installed. Run: ah install")
    try:
        kit = yaml.load((release / "kit.json").read_text(encoding="utf-8"))
        problems = Schemas(release / "core" / "schemas").check(kit, "kit")
    except (OSError, ValueError) as error:
        raise Refusal(UNAVAILABLE, f"kit {version} is damaged: {error}. Delete {release} and run: ah install") from None
    if problems:
        raise Refusal(UNAVAILABLE, f"kit {version}: kit.json: {describe(problems)}. "
                                   f"Delete {release} and run: ah install")
    needed = kit["python"].removeprefix(">=")
    if sys.version_info[:2] < tuple(map(int, needed.split("."))):
        raise Refusal(UNAVAILABLE, f"kit {version} needs Python {needed} or newer")
    system = {"linux": "linux", "darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)
    if system not in kit["platforms"]:
        raise Refusal(UNAVAILABLE, f"kit {version} does not support {system}")


def _unpack(archive: Path, target: Path) -> None:
    """Unpacks files of the single top directory; links and paths outside of it are refused."""
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or re.search(r"[\\:]", member.name) or \
                    not (member.isdir() or member.isreg()):
                raise Refusal(UNAVAILABLE, f"the release archive has an unsafe entry: {member.name}")
            inner = target.joinpath(*path.parts[1:])
            if member.isdir():
                inner.mkdir(parents=True, exist_ok=True)
                continue
            inner.parent.mkdir(parents=True, exist_ok=True)
            source = tar.extractfile(member)
            assert source is not None
            with source, inner.open("wb") as out:
                shutil.copyfileobj(source, out)


def install(version: str, expected: str) -> Path:
    """Puts a release into the cache unless it is there with the expected checksum."""
    release = cached(version)
    if release.is_dir() and checksum(release) == expected:
        return release
    release.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=release.parent, prefix=".download-") as temp:
        archive = Path(temp) / "archive.tar.gz"
        digest = hashlib.sha256()
        name = f"agent-harness-{version}.tar.gz"
        with _open(f"{_source()}/download/v{version}/{name}") as response, archive.open("wb") as out:
            while chunk := response.read(1 << 16):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != expected:
            raise Refusal(UNAVAILABLE, f"{name} has checksum {digest.hexdigest()}, expected {expected}")
        tree = Path(temp) / version
        try:
            _unpack(archive, tree)
        except (tarfile.TarError, OSError, EOFError) as error:
            raise Refusal(UNAVAILABLE, f"cannot unpack {name}: {error}") from None
        (tree / ".sha256").write_text(expected, encoding="utf-8")
        usable(tree)
        if release.exists():
            release.rename(Path(temp) / "old")
        os.rename(tree, release)
    return release
