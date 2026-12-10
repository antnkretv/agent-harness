#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import ROOT, app_prefix, get_records, msg, run_strict  # noqa: E402
from manifest import role_off  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("dotnet_format_cli"))
    parser.add_argument("--app", help=msg("gate_cli_app"))
    args = parser.parse_args()
    folders = dict.fromkeys(app_prefix(app["path"]) or "." for app in get_records("apps", [])
                            if app.get("stack") == "dotnet" and args.app in (None, app.get("id")) and not role_off(app, "format"))
    failed = []
    for folder in folders:
        cwd = os.path.join(ROOT, folder)
        run_strict("dotnet", "tool", "restore", unread=msg("dotnet_format_restore", folder), cwd=cwd)
        if subprocess.run(["dotnet", "tool", "run", "csharpier", "check", "."], cwd=cwd).returncode != 0:
            failed.append(folder)
    for folder in failed:
        print(msg("dotnet_format_found", folder))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
