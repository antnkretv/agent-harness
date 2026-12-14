from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from installer.archive import archive
from installer.resources import KIT_MANIFEST, STACKS_WITH_ADAPTER, sha256

from .comment_checks import comment_problems
from .composition import composition
from .install_scripts import script_problems
from .context import KIT, manifest, msg
from installer.resources import unpack

from .packaging import build, stage
from .prompt_checks import override_problems
from .smoke import smoke
from .source import leak_rules, leaks
from .test_budget import budget
from .vendor import vendor
from .wrapper_checks import wrapper_problems


def check(args: argparse.Namespace) -> int:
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
        print("\n".join(problems))
        print(msg("kit_check_failed", len(problems)))
        return 1
    print(msg("kit_check_clean", kit["version"], digests.pop()))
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
    budgeted = commands.add_parser("budget", help=msg("kit_cli_budget"))
    budgeted.add_argument("--base", default="origin/develop", help=msg("kit_cli_base"))
    budgeted.add_argument("--body", help=msg("kit_cli_body"))
    budgeted.set_defaults(handler=budget)
    vendored = commands.add_parser("vendor", help=msg("kit_cli_vendor"))
    vendored.add_argument("--update", action="store_true", help=msg("kit_cli_vendor_update"))
    vendored.set_defaults(handler=vendor)
    args = parser.parse_args()
    return args.handler(args)


