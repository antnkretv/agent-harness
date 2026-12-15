#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
from git_command import git  # noqa: E402

TASK = re.compile(r"^- \[[ xX]\] T\d+ ", re.M)
CLARIFIED = re.compile(r"^## Clarifications[ \t]*\n(?:(?!## ).*\n)*?### Session ", re.M)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    try:
        track = json.loads(Path(".specify/feature.json").read_text(encoding="utf-8")).get("feature_directory")
        tasks, spec = Path(track, "tasks.md"), Path(track, "spec.md")
        planned, clarified = TASK.search(tasks.read_text(encoding="utf-8")), CLARIFIED.search(spec.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return 1
    fresh = git("diff", "--name-only", args.base + "...HEAD", "--", str(tasks), str(spec), cwd=os.getcwd(), check=False).split()
    return 0 if planned and clarified and len(fresh) == 2 else 1


if __name__ == "__main__":
    sys.exit(main())
