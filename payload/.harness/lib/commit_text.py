from __future__ import annotations

import argparse
import re
import sys

from template_files import COMMIT_TITLE, title_match

TRAILER = re.compile(r"^[A-Za-z][A-Za-z0-9-]*: ")
SCISSORS = re.compile(r"^# -+ >8 -+$")
BODY_WORDS = 100
HEADER_CHARS = 72
COAUTHOR = re.compile(r"^co-authored-by:.*<([^>]+)>", re.I)
EXEMPT = ("Merge ", "Revert ", "Reapply ", "fixup! ", "squash! ", "amend! ")


def header_fault(header: str, stored: bool = False) -> str:
    if header.startswith(EXEMPT):
        return "exempt"
    if not title_match(COMMIT_TITLE, header, stored):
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
    if lines and (found := title_match(COMMIT_TITLE, lines[0].strip())):
        lines[0] = found.groupdict().get("Summary") or lines[0]
    while lines and (not lines[-1].strip() or TRAILER.match(lines[-1])):
        lines.pop()
    return foreign_prose("\n".join(lines))


def coauthor(text: str, template: bool = False) -> str:
    from manifest import policy

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = without_template(lines) if template else lines
    trailers = []
    for line in reversed(lines):
        if not line.strip() and not trailers:
            continue
        if not TRAILER.match(line):
            break
        trailers.append(line)
    agents = {address.lower() for address in policy("authorship.coauthors")}
    keys = {key.lower() for key in policy("authorship.trailers")}
    found = (match.group(1) if (match := COAUTHOR.match(line.strip())) else line.split(":")[0] for line in trailers)
    return next(("agent " + item for item in found if item.lower() in (agents if "@" in item else keys)), "ok")


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    header = commands.add_parser("header")
    header.add_argument("text")
    header.add_argument("--stored", action="store_true")
    for command in (commands.add_parser("language"),
                    commands.add_parser("words"),
                    commands.add_parser("coauthor")):
        command.add_argument("file")
        command.add_argument("--stored", action="store_true")
    args = parser.parse_args()
    if args.command == "header":
        print(header_fault(args.text, args.stored))
        return 0
    with open(args.file, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    if args.command == "language":
        print("foreign" if foreign(text, template=not args.stored) else "ok")
    elif args.command == "coauthor":
        print(coauthor(text, template=not args.stored))
    else:
        print(body_words(text, template=not args.stored), BODY_WORDS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
