#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import LIVE_DOC_PREFIXES, ROOT, UNCHECKED, generated, get_list, harness_file, kit_owned, methodology, msg, skill_path, tracked  # noqa: E402
from generated_sources import authored  # noqa: E402

SCOPE = LIVE_DOC_PREFIXES + tuple(f"{root}/docs/" for path in get_list("apps[].path", [])
                                if (root := posixpath.normpath(path)) != ".")
SPAN = re.compile(r"`([^`\n]{2,80})`")
UPPER = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
PASCAL = re.compile(r"^(?=(?:[^A-Z]*[A-Z]){2})(?=.*[a-z])[A-Z][A-Za-z0-9]*$")


def read(path: str) -> str:
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8", errors="ignore") as handle:
            return handle.read()
    except OSError:
        return ""


def names(path: str) -> list[str]:
    found = []
    for match in SPAN.finditer(read(path)):
        token = match.group(1).strip()
        if UPPER.match(token) or PASCAL.match(token):
            found.append(token)
    return found


BINARY = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".woff", ".woff2",
          ".ttf", ".pdf", ".zip", ".gz", ".webp", ".mp4", ".drawio")
PROSE = tuple(methodology("review.prose.suffixes"))
TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def code_files(paths: list[str]) -> list[str]:
    return [p for p in paths if not p.endswith(PROSE) and not p.endswith(BINARY)]


def code_tokens(paths: list[str]) -> tuple[list[str], set[str]]:
    seen: set[str] = set()
    kept: list[str] = []
    for path in paths:
        text = read(path)
        if generated(path, text):
            seen.update(TOKEN.findall(re.sub(r"[^A-Za-z0-9]+", " ", path)))
            continue
        kept.append(path)
        seen.update(TOKEN.findall(text))
    return kept, seen


def inside_longer(paths: list[str], unknown: set[str]) -> set[str]:
    left = set(unknown)
    for path in paths:
        if not left:
            break
        text = read(path)
        for name in list(left):
            if name in text:
                left.discard(name)
    return left


def declared_scope() -> tuple[str, ...]:
    try:
        with open(harness_file("project/manifest.json"), encoding="utf-8") as handle:
            docs = json.load(handle).get("docs") or {}
    except (OSError, ValueError, AttributeError):
        return ()
    paths = docs.get("paths") if isinstance(docs.get("paths"), dict) else {}
    found = [paths["features"]] if isinstance(paths.get("features"), str) else []
    found += [item for item in docs.get("liveDocPrefixes") or [] if isinstance(item, str)]
    return tuple(posixpath.join(item.rstrip("/"), "") for item in found)


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("symbols_cli"))
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--all", action="store_true", help=msg("symbols_cli_all"))
    scope.add_argument("--files", nargs="+", metavar="PATH", help=msg("symbols_cli_files"))
    args = parser.parse_args()

    files = tracked()
    owned = kit_owned()
    docs = [path for path in (args.files or files)
            if path.startswith(SCOPE) and path.endswith(".md") and not skill_path(path) and authored(path, owned)]
    if not docs:
        if args.files:
            print(msg("symbols_nothing"))
            return 0
        declared = declared_scope()
        if declared and not any(path.startswith(declared) for path in files):
            print(msg("symbols_scope_empty", ", ".join(declared)), file=sys.stderr)
            return UNCHECKED
        print(msg("symbols_no_docs"))
        return 0

    sources, known = code_tokens(code_files(files))
    wanted = {name for path in docs for name in names(path)}
    absent_all = inside_longer(sources, wanted - known)

    missing: dict[str, list[str]] = {}
    for path in docs:
        absent = sorted(set(names(path)) & absent_all)
        if absent:
            missing[path] = absent

    if missing:
        for path, absent in sorted(missing.items()):
            print(f"{path}: {len(absent)}")
            for name in absent:
                print(f"  {name}")
        print()
        print(msg("symbols_missing", len(missing)))
        print(msg("symbols_hint"))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
