"""Installation of Node from nodejs.org and of npm."""

import hashlib
import io
import os
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from core.api import http, process
from core.api.types import ApiError

from ..messages import msg, tail
from ..repo.files import nearest, text
from ..repo.packages import npm, place

_RELEASES = "https://nodejs.org/dist/v{0}/"
_SECONDS = 600


# Следующие команды этого процесса находят Node и npm по PATH.
def ensure(directory: str) -> list[str]:
    """Makes Node and npm of an app available, returns what is there."""
    file = nearest(directory, ".node-version")
    wanted = text(file).strip().removeprefix("v") if file else ""
    nvm = Path(os.environ.get("NVM_DIR") or Path.home() / ".nvm")
    alias = nvm / "alias" / "default"
    if not _fits(wanted):
        if not re.fullmatch(r"\d+\.\d+\.\d+", wanted):
            raise ApiError(msg("node_absent", directory))
        home = nvm / "versions" / "node" / f"v{wanted}" if alias.exists() else Path.home() / ".local" / "node" / f"v{wanted}"
        if not home.is_dir():
            _install(wanted, home)
        _prepend(home)
        # Оболочки агента в облачном образе берут Node из алиаса NVM.
        if alias.exists():
            alias.write_text(f"{wanted}\n", encoding="utf-8")
    current = _ensure_npm(npm(place(directory)))
    return [msg("node_step", _version("node"), shutil.which("node")), f"npm {current}"]


def call(*command: str, cwd: Path) -> str:
    """Runs a command that has to succeed, returns its output."""
    # На Windows npm - файл .cmd, по голому имени он не запускается.
    done = process.run([shutil.which(command[0]) or command[0], *command[1:]], cwd=str(cwd))
    if done["exitCode"]:
        raise ApiError(msg("node_failed", " ".join(command), tail(done["output"])))
    return done["output"]


def _fits(wanted: str) -> bool:
    current = _version("node")
    return bool(current) and (not wanted or f"{current}.".startswith(f"{wanted}."))


def _install(version: str, home: Path) -> None:
    system = {"linux": "linux", "darwin": "darwin"}.get(sys.platform, "win")
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    name = f"node-v{version}-{system}-{arch}"
    file = f"{name}.{'zip' if system == 'win' else 'tar.gz'}"
    base = _RELEASES.format(version)
    sums = _download(f"{base}SHASUMS256.txt").decode().splitlines()
    body = _download(base + file)
    if f"{hashlib.sha256(body).hexdigest()}  {file}" not in sums:
        raise ApiError(msg("node_sum", base + file))
    home.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home.parent) as unpacked:
        if system == "win":
            zipfile.ZipFile(io.BytesIO(body)).extractall(unpacked)
        else:
            with tarfile.open(fileobj=io.BytesIO(body)) as packed:
                packed.extractall(unpacked, filter="data")
        try:
            (Path(unpacked) / name).rename(home)
        except OSError:   # ту же версию мог поставить другой процесс
            if not home.is_dir():
                raise


def _prepend(prefix: Path) -> None:
    """Puts programs of an installation first in PATH."""
    directory = prefix if sys.platform == "win32" else prefix / "bin"
    os.environ["PATH"] = os.pathsep.join(dict.fromkeys([str(directory), *os.environ.get("PATH", "").split(os.pathsep)]))


# Соседние major npm по-разному пишут lock-файл, поэтому major один на все машины.
def _ensure_npm(wanted: str) -> str:
    """Installs npm of another major version, returns the version in PATH."""
    current = _version("npm")
    major = re.search(r"\d+", wanted)
    if not major or current.partition(".")[0] == major[0]:
        return current
    home = Path(shutil.which("npm") or "").parent
    prefix = home if sys.platform == "win32" else home.parent
    if not os.access(prefix, os.W_OK):
        prefix = Path.home() / ".local"
    call("npm", "install", "-g", "--no-audit", "--no-fund", "--prefix", str(prefix), f"npm@{wanted}", cwd=Path.home())
    _prepend(prefix)
    current = _version("npm")
    if current.partition(".")[0] != major[0]:
        raise ApiError(msg("node_npm_unfit", current, wanted))
    return current


# Из каталога проекта npm другой версии отказывает, если devEngines требует свою.
def _version(name: str) -> str:
    """Returns the version of a program in PATH, nothing without it."""
    program = shutil.which(name)
    done = process.run([program, "--version"], cwd=str(Path.home())) if program else None
    return done["output"].strip().removeprefix("v") if done and done["exitCode"] == 0 else ""


def _download(url: str) -> bytes:
    answer = http.request("GET", url, timeout=_SECONDS)
    if answer["status"] != 200:
        raise ApiError(msg("node_download", url, answer["status"]))
    return answer["body"]
