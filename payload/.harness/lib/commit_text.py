# Правило заголовка и тела коммита для commit-format.sh и forge-text-lint.py.
from __future__ import annotations

import argparse
import os
import re
import sys

from manifest_defaults import COMMITS as TYPES

TRAILER = re.compile(r"^[A-Za-z][A-Za-z0-9-]*: ")
SCISSORS = re.compile(r"^# -+ >8 -+$")
BODY_WORDS = 100
HEADER_CHARS = 72
HEADER = re.compile(rf"(?:{'|'.join(TYPES)})(?:\([a-zA-Z0-9 ._/-]+\))?!?: .+")
HEADER_TYPE = re.compile(rf"^(?:{'|'.join(TYPES)})(?:\([^)]*\))?!?: ")
EXEMPT = ("Merge ", "Revert ", "Reapply ", "fixup! ", "squash! ", "amend! ")


def header_fault(header: str) -> str:
    if header.startswith(EXEMPT):
        return "exempt"
    if not HEADER.fullmatch(header):
        return "format"
    return f"long {len(header)}" if len(header) > HEADER_CHARS else "ok"


def without_template(lines: list[str]) -> list[str]:
    cut = next((index for index, line in enumerate(lines) if SCISSORS.match(line.strip())), len(lines))
    return [line for line in lines[:cut] if not line.lstrip().startswith("#")]


def body_words(text: str, title: bool = True, template: bool = False) -> int:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if template:
        lines = without_template(lines)
    if title:
        while lines and not lines[0].strip():
            lines.pop(0)
        lines = lines[1:]
    paragraphs: list[list[str]] = [[]]
    for line in lines:
        if line.strip():
            paragraphs[-1].append(line)
        elif paragraphs[-1]:
            paragraphs.append([])
    paragraphs = [paragraph for paragraph in paragraphs if paragraph]
    if paragraphs and all(TRAILER.match(line) for line in paragraphs[-1]):
        paragraphs.pop()
    return sum(len(line.split()) for paragraph in paragraphs for line in paragraph)


def foreign(text: str, template: bool = False) -> bool:
    from markdown_text import foreign as foreign_prose

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = without_template(lines) if template else lines
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines:
        lines[0] = HEADER_TYPE.sub("", lines[0], count=1)
    while lines and (not lines[-1].strip() or TRAILER.match(lines[-1])):
        lines.pop()
    return foreign_prose("\n".join(lines))


def main() -> int:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from platform_messages import msg

    parser = argparse.ArgumentParser(description=msg("commit_text_cli"))
    commands = parser.add_subparsers(dest="command", required=True)
    header = commands.add_parser("header", help=msg("commit_text_cli_header"))
    header.add_argument("text", help=msg("commit_text_cli_text"))
    for command in (commands.add_parser("language", help=msg("commit_text_cli_language")),
                    commands.add_parser("words", help=msg("commit_text_cli_words"))):
        command.add_argument("file", help=msg("commit_text_cli_file"))
        command.add_argument("--stored", action="store_true", help=msg("commit_text_cli_stored"))
    args = parser.parse_args()
    if args.command == "header":
        print(header_fault(args.text))
        return 0
    with open(args.file, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    if args.command == "language":
        print("foreign" if foreign(text, template=not args.stored) else "ok")
    else:
        print(body_words(text, template=not args.stored), BODY_WORDS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
