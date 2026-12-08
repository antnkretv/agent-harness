from __future__ import annotations

import argparse
import sys

from .archive import pack
from .catalog import load_catalog
from .install import apply
from .lifecycle import change, init, upgrade
from .lock_install import install
from .resources import Refusal, msg, repository, stage_changed, worktree_state
from .review import providers, review
from .verify import doctor, status, verify


STAGED = {"init", "change", "upgrade", "apply", "install"}


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=msg("cli_about"))
    commands = parser.add_subparsers(dest="command", required=True)
    initialized = commands.add_parser("init", help=msg("cli_init"))
    initialized.add_argument("--archive", help=msg("cli_init_archive"))
    initialized.set_defaults(handler=init)
    changed = commands.add_parser("change", help=msg("cli_change"))
    changed.set_defaults(handler=change)
    upgraded = commands.add_parser("upgrade", help=msg("cli_upgrade"))
    chosen = upgraded.add_mutually_exclusive_group()
    chosen.add_argument("--version", help=msg("cli_version"))
    chosen.add_argument("--new-archive", help=msg("cli_init_archive"))
    for command in (initialized, changed, upgraded):
        command.add_argument("--answer", action="append", default=[], metavar="KEY=VALUE",
                             help=msg("cli_answer"))
    upgraded.set_defaults(handler=upgrade)
    packed = commands.add_parser("pack", help=msg("cli_pack"))
    packed.add_argument("--config", required=True, help=msg("cli_pack_config"))
    packed.add_argument("--out", default=".", help=msg("cli_pack_out"))
    packed.set_defaults(handler=pack)
    reviewed = commands.add_parser("review", help=msg("cli_review"))
    reviewed.add_argument("--archive", required=True, help=msg("cli_review_archive"))
    reviewed.add_argument("--sha256", required=True, help=msg("cli_review_sha"))
    reviewed.add_argument("--pr", required=True, type=int, help=msg("cli_review_pr"))
    reviewed.add_argument("--base", default="origin/develop", help=msg("cli_review_base", "%(default)s"))
    reviewed.add_argument("--work", required=True, help=msg("cli_review_work"))
    reviewed.add_argument("--provider", choices=providers(load_catalog()), required=True, help=msg("cli_review_provider"))
    reviewed.add_argument("--reason", default="unavailable", help=msg("cli_review_reason"))
    reviewed.add_argument("--context", default="", help=msg("cli_review_context"))
    reviewed.add_argument("--pass", dest="passes", action="append", metavar="ID", help=msg("cli_review_pass"))
    reviewed.add_argument("--collect", action="store_true", help=msg("cli_review_collect"))
    reviewed.set_defaults(handler=review)
    applied = commands.add_parser("apply", help=msg("cli_apply"))
    applied.add_argument("--dry-run", action="store_true", help=msg("cli_apply_dry_run"))
    applied.add_argument("--archive", help=msg("cli_apply_archive"))
    applied.add_argument("--stage-gates", action="store_true",
                         help=msg("cli_apply_stage_gates"))
    applied.set_defaults(handler=apply)
    commands.add_parser("install", help=msg("cli_install")).set_defaults(handler=install)
    verified = commands.add_parser("verify", help=msg("cli_verify"))
    verified.add_argument("--no-gates", action="store_true", help=msg("cli_verify_no_gates"))
    verified.add_argument("--no-probes", action="store_true", help=msg("cli_verify_no_probes"))
    verified.set_defaults(handler=verify)
    commands.add_parser("status", help=msg("cli_status")).set_defaults(handler=status)
    doctored = commands.add_parser("doctor", help=msg("cli_doctor"))
    doctored.add_argument("--ci", action="store_true", help=msg("cli_doctor_ci"))
    doctored.set_defaults(handler=doctor)
    for command in commands.choices.values():
        if command is not packed:
            command.add_argument("--target", default=".", help=msg("cli_target"))
    return parser


def archive_commands() -> set[str]:
    commands = next(action for action in parser()._actions if isinstance(action, argparse._SubParsersAction))
    return {name for name, command in commands.choices.items()
            if any("--archive" in action.option_strings for action in command._actions)}


def main() -> int:
    try:
        args = parser().parse_args()
        if args.command not in STAGED or getattr(args, "dry_run", False):
            return args.handler(args)
        root = repository(args.target)
        before = worktree_state(root)
        code = args.handler(args)
        if code == 0:
            stage_changed(root, before)
        return code
    except Refusal as refusal:
        print(str(refusal), file=sys.stderr)
        return 1
