#!/usr/bin/env python3
"""PR обновления комплекта: ah upgrade зовет его в клоне на ветке обновления после apply новой версии."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
import text_templates  # noqa: E402
from ci_common import forge, get, msg, opened_from  # noqa: E402
from task_workspace import Workspace  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("--head", "--base", "--title", "--previous", "--version", "--sha", "--files"):
        parser.add_argument(option, required=True)
    args = parser.parse_args()
    change = opened_from(args.head)
    if change is None:
        body = text_templates.render("change/kit-upgrade", {"PreviousVersion": args.previous, "KitVersion": args.version,
                                                             "ArchiveSha": args.sha, "FileCount": args.files})
        change = forge.open_change(args.head, args.base, args.title, body, True)
    root, prefix = Path.cwd(), get("project.gitConfigPrefix", "")
    try:
        workspace = Workspace(root)
        if workspace.paths(args.head)[0].is_file() and workspace.primary(root) is False:
            workspace.bind(change.number)
        elif prefix:
            subprocess.run(["git", "config", f"branch.{args.head}.{prefix}-pr", str(change.number)], cwd=root, check=True,
                           capture_output=True)
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(msg("kit_upgrade_unbound", change.url, error), file=sys.stderr)
        return 1
    print(change.url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
