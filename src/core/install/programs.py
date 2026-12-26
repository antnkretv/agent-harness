"""Installation of programs that extensions pin."""

import os
import re
import sys
import tarfile
import tempfile
import zipfile
from collections.abc import Container, Mapping
from pathlib import Path

from ..config import machine
from ..config.effective import Config
from ..config.programs import Program, pinned
from ..lib.process import TAIL, execute
from ..lib.refusal import UNAVAILABLE, Refusal
from ..messages import msg
from . import release

Failures = list[tuple[Program, str]]
"""Programs that were not installed, each with the text of the cause."""

_VERSION = r"[0-9A-Za-z][0-9A-Za-z.+-]*"


def install(config: Config) -> None:
    """Puts programs of enabled extensions into the cache unless they are there."""
    if failed := put(config):
        raise Refusal(UNAVAILABLE, "; ".join(cause for _, cause in failed))


# Отказ одной программы не мешает остальным.
def put(config: Config, owners: Container[str] | None = None) -> Failures:
    """Installs absent programs of enabled extensions, all or the named ones, and returns causes of failures."""
    # Сценарии чужих пакетов секретов расширений не получают.
    secrets = {setting.get("env") for setting in config.secret_paths().values()}
    environment = {name: value for name, value in os.environ.items() if name not in secrets}
    failed: Failures = []
    for program in pinned(config):
        if not program.ready and (owners is None or program.owner in owners):
            try:
                _install(program, environment)
            except (Refusal, OSError) as error:
                failed.append((program, msg("program_not_installed", program.name, program.owner, error)))
    return failed


# Каталог источника появляется переименованием готового, поэтому оборванной установки в кеше не видно.
def _install(program: Program, env: Mapping[str, str]) -> None:
    version = program.spec["version"]
    if not re.fullmatch(_VERSION, version):
        raise Refusal(UNAVAILABLE, msg("program_no_version", version))
    machine.tools().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=machine.tools(), prefix=".download-") as temp:
        tree = Path(temp) / "tree"
        tree.mkdir()
        if "install" in program.spec:
            done = execute(program.spec["install"].replace("{version}", version), cwd=str(tree), env=env)
            if done.code:
                raise Refusal(UNAVAILABLE, msg("program_command_failed", done.code, done.output.strip()[-TAIL:]))
        else:
            tree = _unpacked(program, Path(temp) / "archive", tree)
        _expose(program.name, tree)
        program.directory.parent.mkdir(parents=True, exist_ok=True)
        try:
            if program.directory.exists():
                program.directory.rename(Path(temp) / "old")
            os.rename(tree, program.directory)
        except OSError:
            # Ту же программу успел поставить соседний процесс.
            if not program.ready:
                raise


def _unpacked(program: Program, archive: Path, tree: Path) -> Path:
    """Downloads the archive for this machine and returns the directory with its files."""
    if "archives" not in program.spec:
        raise Refusal(UNAVAILABLE, msg("program_no_source"))
    if program.archive is None:
        raise Refusal(UNAVAILABLE, msg("program_no_archive", program.platform))
    version = program.spec["version"]
    url = program.archive["url"].replace("{version}", version)
    if mirror := release.mirror():
        url = f"{mirror}/tools/{program.name}/{version}/{url.rpartition('/')[2]}"
    release.fetch(url, archive, program.archive["sha256"])
    try:
        # Оглавление zip ищут с конца файла, поэтому tar с архивом zip внутри похож на zip.
        if tarfile.is_tarfile(archive):
            with tarfile.open(archive) as tar:
                # Python 3.11 до 3.11.4 фильтра не знает, а сумма архива уже сошлась.
                tar.extraction_filter = getattr(tarfile, "data_filter", lambda member, path: member)
                tar.extractall(tree)
        else:
            with zipfile.ZipFile(archive) as pack:
                for item in pack.infolist():
                    file = pack.extract(item, tree)
                    # Права из архива zip модуль zipfile не ставит.
                    if item.external_attr >> 16 & 0o111 and not item.is_dir():
                        os.chmod(file, 0o755)
    # Шифрование и битое сжатие модули архивов называют разными ошибками, например RuntimeError и zlib.error.
    except Exception as error:
        raise Refusal(UNAVAILABLE, msg("archive_unpack", archive.name, error)) from None
    inner = list(tree.iterdir())
    return inner[0] if len(inner) == 1 and inner[0].is_dir() else tree


def _expose(name: str, tree: Path) -> None:
    """Makes the directory for PATH."""
    suffixes = (".exe", ".cmd", ".bat") if sys.platform == "win32" else ("",)
    files = (tree / place / f"{name}{suffix}" for place in (".", "bin", "Scripts") for suffix in suffixes)
    found = next((file for file in files if file.is_file() and os.access(file, os.X_OK)), None)
    if found is None:
        raise Refusal(UNAVAILABLE, msg("program_not_in_package"))
    target = Path("..") / found.relative_to(tree)
    entry = tree / ".path"
    entry.mkdir()
    if sys.platform == "win32":
        # Символическая ссылка там требует прав администратора.
        (entry / f"{name}.cmd").write_text(f'@"%~dp0{target}" %*\n', encoding="utf-8")
    else:
        (entry / name).symlink_to(target)
