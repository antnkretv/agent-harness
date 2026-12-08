from __future__ import annotations

import argparse
import json
import os
import re
import xml.etree.ElementTree as ET
import sys
from pathlib import Path
from typing import NamedTuple

FORM = re.compile(r"\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?")
EXACT = frozenset({"disable", "patch"})


class Pin(NamedTuple):
    path: Path
    version: str
    exact: bool
    problem: str


def pin(solution: Path, root: Path) -> Pin:
    return pin_folder(solution.parent, root)


def pin_folder(folder: Path, root: Path) -> Pin:
    found = None
    for candidate in [folder, *folder.parents]:
        if (candidate / "global.json").is_file():
            found = candidate / "global.json"
            break
        if candidate == root:
            break
    if found is None:
        return Pin(folder / "global.json", "", False, "missing")
    try:
        sdk = json.loads(found.read_text(encoding="utf-8-sig")).get("sdk") or {}
    except (ValueError, AttributeError):
        return Pin(found, "", False, "unreadable")
    version = str(sdk.get("version") or "") if isinstance(sdk, dict) else ""
    if not FORM.fullmatch(version):
        return Pin(found, version, False, "form")
    return Pin(found, version, sdk.get("rollForward") in EXACT, "")


SOLUTION_PROJECT = re.compile(r'^Project\("[^"]*"\)\s*=\s*"[^"]*",\s*"([^"]+\.csproj)"', re.MULTILINE)


def solution_projects(solution: Path) -> list[Path]:
    text = solution.read_text(encoding="utf-8-sig")
    if solution.suffix == ".slnx":
        listed = [node.get("Path", "") for node in ET.fromstring(text).iter() if node.tag.rsplit("}", 1)[-1] == "Project"]
    else:
        listed = SOLUTION_PROJECT.findall(text)
    return [Path(os.path.normpath(solution.parent / item.replace("\\", "/"))) for item in listed if item.endswith(".csproj")]


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from platform_messages import msg

    parser = argparse.ArgumentParser(description=msg("dotnet_sdk_cli"))
    parser.add_argument("--folder", action="store_true", help=msg("dotnet_sdk_cli_folder"))
    parser.add_argument("path", help=msg("dotnet_sdk_cli_path"))
    parser.add_argument("root", nargs="?", help=msg("dotnet_sdk_cli_root"))
    args = parser.parse_args()
    if args.root and not args.folder:
        parser.error(msg("dotnet_sdk_cli_root_folder"))
    if args.folder:
        folder = Path(args.path).resolve()
        root = Path(args.root).resolve() if args.root else folder
        found = pin_folder(folder, root)
    else:
        root = Path.cwd()
        found = pin(root / args.path, root)
    if found.problem:
        where = found.path.relative_to(root).as_posix()
        if found.problem == "form":
            text = msg("dotnet_sdk_form", where, found.version or "-")
        elif found.problem == "unreadable":
            text = msg("dotnet_sdk_unreadable", where)
        else:
            text = msg("dotnet_sdk_missing", where)
        print(text, file=sys.stderr)
        return 1
    print(f"file={found.path}")
    print(f"version={found.version}")
    print(f"exact={'true' if found.exact else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
