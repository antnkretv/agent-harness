#!/usr/bin/env python3
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import ROOT, app_prefix, get_records, msg, reported  # noqa: E402


def app_hook_directories(configured_apps: list[dict[str, str]]) -> list[str]:
    found = []
    for app in configured_apps:
        prefix = app_prefix(app["path"])
        if not prefix:
            continue
        relative = prefix + ".githooks"
        directory = os.path.join(ROOT, relative)
        if os.path.isdir(directory):
            with os.scandir(directory) as entries:
                if next(entries, None) is not None:
                    found.append(relative)
    return found


def main() -> int:
    failures = sorted({msg("app_hooks_foreign", directory) for directory in app_hook_directories(get_records("apps", []))})
    if failures:
        print("\n" + msg("app_hooks_diverged"))
        for line in failures:
            print(f"  {line}")
    return reported(failures)


if __name__ == "__main__":
    sys.exit(main())
