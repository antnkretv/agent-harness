#!/usr/bin/env python3
from __future__ import annotations

import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import ROOT, msg, run_strict  # noqa: E402


def main() -> int:
    run_strict("dotnet", "tool", "restore", unread=msg("dotnet_format_restore"))
    if subprocess.run(["dotnet", "tool", "run", "csharpier", "check", "."], cwd=ROOT).returncode != 0:
        print(msg("dotnet_format_found"))
        return 1
    print(msg("dotnet_format_clean"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
