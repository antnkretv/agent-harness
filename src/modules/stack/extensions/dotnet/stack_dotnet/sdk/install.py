"""Installation of the .NET SDK and runtimes from the releases of .NET."""

import hashlib
import io
import json
import os
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from core.api import http, process
from core.api.types import ApiError

from ..messages import msg
from ..repo.files import folder, inside, listed, root, text
from .pin import pin

_RELEASES = "https://builds.dotnet.microsoft.com/dotnet/release-metadata/{}/releases.json"
_FRAMEWORKS = re.compile(r"<TargetFrameworks?>([^<]+)<")
_SECONDS = 600


# Следующие команды этого процесса находят SDK по PATH и DOTNET_ROOT.
def ensure(directory: str) -> list[str]:
    """Makes the SDK of an app and the runtimes of its frameworks available, returns what is there."""
    home, current = _fitting(root() / directory) or _pinned(directory)
    missing = _majors(directory) - {current.partition(".")[0], *_runtimes(home)}
    # В SDK системы обычный пользователь не пишет, а среды исполнения dotnet ищет рядом с собой.
    if missing and not os.access(home, os.W_OK):
        home = _own()
        if _number(_version(home, root() / directory) or "") < _number(current):
            _install("sdk", current, home)
        current = _version(home, root() / directory) or current
        missing = _majors(directory) - {current.partition(".")[0], *_runtimes(home)}
    os.environ["PATH"] = os.pathsep.join(dict.fromkeys([str(home), *os.environ.get("PATH", "").split(os.pathsep)]))
    if (home / "shared").is_dir():
        os.environ["DOTNET_ROOT"] = str(home)
    steps = [msg("dotnet_step_sdk", current, home)]
    for major in sorted(missing):
        steps.append(msg("dotnet_step_runtime", _install("aspnetcore-runtime", f"{major}.0", home)))
    return steps


def _fitting(place: Path) -> tuple[Path, str] | None:
    """Returns the directory of dotnet with an SDK that global.json takes and the version of the SDK."""
    found = shutil.which("dotnet")
    places = [Path(found).resolve().parent if found else None, os.environ.get("DOTNET_ROOT"), _own()]
    return next(((Path(home), version) for home in places if home and (version := _version(Path(home), place))), None)


def _pinned(directory: str) -> tuple[Path, str]:
    """Installs the SDK that global.json names, returns its directory and version."""
    wanted = pin(directory)[1]
    if not wanted:
        raise ApiError(msg("dotnet_no_sdk", directory))
    home = _own()
    _install("sdk", wanted, home)
    version = _version(home, root() / directory)
    if version is None:
        raise ApiError(msg("dotnet_sdk_unfit", wanted, directory))
    return home, version


# SDK новой версии среду исполнения прежних не несет.
def _majors(directory: str) -> set[str]:
    """Returns major versions of .NET among the target frameworks of an app."""
    files = [path for path in listed("**/*.{csproj,fsproj,vbproj,props,targets}") if inside(path, directory) or inside(directory, folder(path))]
    names = ";".join(found for path in files for found in _FRAMEWORKS.findall(text(path)))
    return {found[1] for name in names.split(";") if (found := re.fullmatch(r"net(\d+)\.0", name.strip()))}


# Предварительная среда исполнения выпущенную не заменяет.
def _runtimes(home: Path) -> set[str]:
    """Returns major versions of installed runtimes."""
    program = shutil.which("dotnet", path=home)
    output = process.run([program, "--list-runtimes"])["output"] if program else ""
    return set(re.findall(r"^Microsoft\.AspNetCore\.App (\d+)\.[\d.]+ ", output, re.MULTILINE))


def _own() -> Path:
    """Returns the directory of the SDK of the user."""
    return Path.home() / ".dotnet"


def _number(version: str) -> list[int]:
    """Returns the parts of a version for comparison."""
    return [int(part) for part in version.partition("-")[0].split(".") if part.isdigit()]


def _version(home: Path, place: Path) -> str | None:
    """Returns the version of the SDK that works in a directory."""
    program = shutil.which("dotnet", path=home)
    if program is None:
        return None
    done = process.run([program, "--version"], cwd=str(place))
    return done["output"].strip() if done["exitCode"] == 0 else None


# Релиз ищется по точной версии, у среды исполнения - последний в своем канале.
def _install(kind: str, version: str, home: Path) -> str:
    """Installs a release, returns its version."""
    system = {"linux": "linux" if platform.libc_ver()[0] else "linux-musl", "darwin": "osx"}.get(sys.platform, "win")
    rid = f"{system}-{'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'}"
    channel = ".".join(version.split(".")[:2])
    name = f"{'dotnet-sdk' if kind == 'sdk' else kind}-{rid}.{'zip' if system == 'win' else 'tar.gz'}"
    for release in json.loads(_download(_RELEASES.format(channel)))["releases"]:
        products: list[dict[str, Any]] = list(filter(None, [release.get(kind), *(release.get("sdks") or [] if kind == "sdk" else [])]))
        for product in products:
            file = next((file for file in product["files"] if file["name"] == name), None)
            if file and (kind != "sdk" or product["version"] == version):
                _unpack(file, home)
                return str(product["version"])
    raise ApiError(msg("dotnet_not_released", kind, version, rid))


def _download(url: str) -> bytes:
    answer = http.request("GET", url, timeout=_SECONDS)
    if answer["status"] != 200:
        raise ApiError(msg("dotnet_download", url, answer["status"]))
    return answer["body"]


def _unpack(file: dict[str, Any], home: Path) -> None:
    body = _download(file["url"])
    if hashlib.sha512(body).hexdigest() != file["hash"].lower():
        raise ApiError(msg("dotnet_sum", file["url"]))
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home) as place:
        if file["name"].endswith(".zip"):
            zipfile.ZipFile(io.BytesIO(body)).extractall(place)
        else:
            with tarfile.open(fileobj=io.BytesIO(body)) as packed:
                packed.extractall(place, filter="data")
        _merge(Path(place), home)


# Каталог версии появляется целиком: прерванную установку dotnet принял бы за готовую. SDK - последним по той же причине.
def _merge(source: Path, target: Path) -> None:
    """Moves what the target does not have."""
    for item in sorted(source.iterdir(), key=lambda item: item.name == "sdk"):
        place = target / item.name
        if not place.exists():
            try:
                item.rename(place)
            except OSError:   # каталог мог создать процесс, который ставит эту же или другую версию
                if not (item.is_dir() and place.is_dir()):
                    raise
                _merge(item, place)
        elif item.is_dir():
            _merge(item, place)
