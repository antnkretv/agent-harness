from __future__ import annotations

import argparse
import os
import sys

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from manifest import catalog, get_records, root  # noqa: E402

LOCK, VERSION, PACKAGE = "package-lock.json", ".node-version", "package.json"


def apps() -> list[dict]:
    return [app for app in get_records("apps", []) if app.get("stack") == "node" and isinstance(app.get("path"), str)]


def nearest(folder: str, name: str) -> str | None:
    place = os.path.normpath(folder).replace(os.sep, "/")
    while True:
        if os.path.isfile(os.path.join(root(), place, name)):
            return place
        if place == ".":
            return None
        place = os.path.dirname(place) or "."


def install_roots() -> list[str]:
    found = []
    for app in apps():
        place = nearest(app["path"], LOCK) or os.path.normpath(app["path"]).replace(os.sep, "/")
        if place not in found:
            found.append(place)
    return found


def version_files() -> list[str]:
    found = []
    for app in apps():
        place = nearest(app["path"], VERSION)
        file = VERSION if place == "." else f"{place}/{VERSION}"
        if place is not None and file not in found:
            found.append(file)
    return found


def read(file: str) -> str:
    with open(os.path.join(root(), file), encoding="utf-8") as handle:
        return handle.read().strip()


def version() -> str:
    for file in version_files():
        if found := read(file):
            return found
    if os.path.isfile(os.path.join(root(), VERSION)):
        return read(VERSION)
    return str(((catalog().get("stacks") or {}).get("node") or {}).get("nodeVersion") or "")


def main() -> int:
    from platform_messages import msg

    parser = argparse.ArgumentParser(description=msg("node_stack_cli"))
    parser.add_argument("what", choices=("roots", "version"), help=msg("node_stack_cli_what"))
    args = parser.parse_args()
    found = install_roots() if args.what == "roots" else [version()]
    print("\n".join(item for item in found if item))
    return 0


if __name__ == "__main__":
    sys.exit(main())
