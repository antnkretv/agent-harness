from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from installer.archive import archive
from installer.resources import CATALOG, KIT_MANIFEST, METHODOLOGY, STACKS_WITH_ADAPTER, Refusal, sha256

from .comment_checks import comment_problems
from .composition import composition
from .install_scripts import POWERSHELL, script_problems
from .context import KIT, manifest, msg
from installer.resources import unpack

from .packaging import build, stage
from .prompt_checks import override_problems
from .smoke import smoke
from .source import leak_rules, leaks, source_files, syntax_problems
from .vendor import vendor
from .wrapper_checks import wrapper_problems


SHORT_NAMES = {PurePosixPath(path).name: path for path in
               (KIT_MANIFEST, CATALOG, "installer/messages.env", f"installer/{POWERSHELL}", f"payload/{METHODOLOGY}")}


def files_summary(problems: list[str], shipped: Iterable[str]) -> list[str]:
    """Проверки называют один файл по-разному: от корня репозитория, путем внутри payload (ключ shipped) или коротким
    именем. Ключи каталога тоже пишутся с точкой и косой чертой, а объявленного файла может не быть на диске, поэтому
    одного поиска среди файлов репозитория мало."""
    full = SHORT_NAMES | {path: f"payload/{path}" for path in shipped}
    files = set(source_files())
    suffixes = {PurePosixPath(path).suffix for path in files} - {""}

    def file_of(problem: str) -> str:
        start = re.match(r"[^\s:]*", problem).group()
        path = full.get(start, start)
        known = path.startswith("payload/") or path in files or PurePosixPath(path).suffix in suffixes
        return path if known else msg("kit_findings_no_file")

    counts = Counter(sorted(map(file_of, problems)))
    return [msg("kit_findings_file", *item) for item in counts.most_common()]


def failed(problems: list[str], shipped: Iterable[str] = ()) -> int:
    print("\n".join(problems))
    print("\n".join(files_summary(problems, shipped)))
    print(msg("kit_check_failed", len(problems)))
    return 1


def duration(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} мин {rest} с" if minutes else f"{rest} с"


def check(args: argparse.Namespace) -> int:
    started = time.monotonic()
    missing = [] if args.no_smoke else [tool for tool in ("vale", "gitleaks") if not shutil.which(tool)]
    if missing:
        print(msg("kit_smoke_tools_missing", ", ".join(missing)), flush=True)
    code = verify(args)
    print(f"Проверка заняла {duration(time.monotonic() - started)}.")
    return code


def verify(args: argparse.Namespace) -> int:
    broken = syntax_problems()
    if broken:
        return failed(broken)
    kit = manifest()
    problems = composition(kit) + comment_problems(kit) + wrapper_problems() + script_problems(kit) + override_problems()
    with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
        folder = stage(kit, Path(first))
        shipped = sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())
        problems += leaks(leak_rules(kit), folder, [path for path in shipped if path != KIT_MANIFEST])
        problems += [msg("kit_skill_unlinked", path) for path in shipped
                     if path.startswith("skills/") and b"{{harness" in (folder / path).read_bytes()]
        packed = [archive(folder), archive(stage(kit, Path(second)))]
        digests = {sha256(path.read_bytes()) for path in packed}
        if len(digests) != 1:
            problems.append(msg("kit_not_reproducible"))
        unpacked = Path(second) / "unpacked"
        unpack(packed[0], unpacked)
        extracted = unpacked / folder.name
        listed = {path.relative_to(extracted).as_posix() for path in extracted.rglob("*") if path.is_file()}
        problems += [msg("kit_archive_missing", path) for path in sorted(set(shipped) - listed)]
        if not problems and not args.no_smoke:
            problems += smoke(extracted, list(STACKS_WITH_ADAPTER) if args.adapters else [], args.matrix)
    if problems:
        return failed(problems, kit["files"])
    digest = digests.pop()
    print(msg("kit_check_clean_no_smoke", kit["version"], digest) if args.no_smoke
          else msg("kit_check_clean", kit["version"], digest))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("kit_cli"))
    commands = parser.add_subparsers(dest="command", required=True)
    built = commands.add_parser("build", help=msg("kit_cli_build"))
    built.add_argument("--out", default=str(KIT / "dist"), help=msg("kit_cli_out"))
    built.add_argument("--config", help=msg("kit_cli_config"))
    built.set_defaults(handler=build)
    checked = commands.add_parser("check", help=msg("kit_cli_check"))
    smoked = checked.add_mutually_exclusive_group()
    smoked.add_argument("--adapters", action="store_true", help=msg("kit_cli_adapters"))
    smoked.add_argument("--no-smoke", action="store_true", help=msg("kit_cli_no_smoke"))
    checked.add_argument("--matrix", action="store_true", help=msg("kit_cli_matrix"))
    checked.set_defaults(handler=check)
    vendored = commands.add_parser("vendor", help=msg("kit_cli_vendor"))
    vendored.add_argument("--update", action="store_true", help=msg("kit_cli_vendor_update"))
    vendored.set_defaults(handler=vendor)
    args = parser.parse_args()
    if args.command == "check" and args.matrix and args.no_smoke:
        checked.error(msg("kit_cli_matrix_no_smoke"))
    try:
        return args.handler(args)
    except Refusal as refusal:
        print(refusal, file=sys.stderr)
        return 1


