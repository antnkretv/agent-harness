"""Installation of programs that extensions pin."""

import os
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from ..config.effective import Config
from ..config.programs import Program, pinned
from ..lib.process import TAIL, execute
from ..lib.refusal import UNAVAILABLE, Refusal
from ..messages import msg
from . import release

_VERSION = r"[0-9A-Za-z][0-9A-Za-z.+-]*"
_MACHINES = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64"}


# Отказ одной программы не мешает остальным.
def install(config: Config) -> None:
    """Puts programs of enabled extensions into the cache unless they are there."""
    failed = []
    for program in pinned(config):
        if not program.entry.is_dir():
            try:
                _install(program)
            except (Refusal, OSError) as error:
                failed.append(msg("program_not_installed", program.name, program.owner, error))
    if failed:
        raise Refusal(UNAVAILABLE, "; ".join(failed))


# Каталог версии появляется переименованием готового, поэтому оборванной установки в кеше не видно.
def _install(program: Program) -> None:
    version = program.spec["version"]
    if not re.fullmatch(_VERSION, version):
        raise Refusal(UNAVAILABLE, msg("program_no_version", version))
    parent = program.directory.parent
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix=".download-") as temp:
        tree = Path(temp) / "tree"
        tree.mkdir()
        if "install" in program.spec:
            done = execute(program.spec["install"].replace("{version}", version), cwd=str(tree))
            if done.code:
                raise Refusal(UNAVAILABLE, msg("program_command_failed", done.code, done.output.strip()[-TAIL:]))
        else:
            tree = _unpacked(program, Path(temp) / "archive", tree)
        _expose(program.name, tree)
        try:
            os.rename(tree, program.directory)
        except OSError:
            # Ту же программу успел поставить соседний процесс.
            if not program.entry.is_dir():
                raise


def _unpacked(program: Program, archive: Path, tree: Path) -> Path:
    """Downloads the archive for this machine and returns the directory with its files."""
    archives = program.spec.get("archives")
    if archives is None:
        raise Refusal(UNAVAILABLE, msg("program_no_source"))
    machine = platform.machine().lower()
    here = f"{release.system()}-{_MACHINES.get(machine, machine)}"
    if here not in archives:
        raise Refusal(UNAVAILABLE, msg("program_no_archive", here))
    version = program.spec["version"]
    url = archives[here]["url"].replace("{version}", version)
    if mirror := release.mirror():
        url = f"{mirror}/tools/{program.name}/{version}/{url.rpartition('/')[2]}"
    release.fetch(url, archive, archives[here]["sha256"])
    try:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as pack:
                for item in pack.infolist():
                    file = pack.extract(item, tree)
                    # Права из архива zip модуль zipfile не ставит.
                    if item.external_attr >> 16 & 0o111 and not item.is_dir():
                        os.chmod(file, 0o755)
        else:
            with tarfile.open(archive) as tar:
                # Python 3.11 до 3.11.4 фильтра не знает, а сумма архива уже сошлась.
                tar.extraction_filter = getattr(tarfile, "data_filter", lambda member, path: member)
                tar.extractall(tree)
    # Шифрование и битое сжатие модули архивов называют разными ошибками, например RuntimeError и zlib.error.
    except Exception as error:
        raise Refusal(UNAVAILABLE, msg("archive_unpack", archive.name, error)) from None
    inner = list(tree.iterdir())
    return inner[0] if len(inner) == 1 and inner[0].is_dir() else tree


def _expose(name: str, tree: Path) -> None:
    """Makes the directory for PATH."""
    found = shutil.which(name, path=os.pathsep.join(str(tree / place) for place in (".", "bin", "Scripts")))
    if found is None:
        raise Refusal(UNAVAILABLE, msg("program_not_in_package"))
    target = Path("..") / Path(found).relative_to(tree)
    entry = tree / ".path"
    entry.mkdir()
    if sys.platform == "win32":
        # Символическая ссылка там требует прав администратора.
        (entry / f"{name}.cmd").write_text(f'@"%~dp0{target}" %*\n', encoding="utf-8")
    else:
        (entry / name).symlink_to(target)
