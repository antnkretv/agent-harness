#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TASK = re.compile(r"^[ \t]*[-*] \[([ xX])\] T\d+\b", re.M)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.parse_args()
    try:
        track = json.loads(Path(".specify/feature.json").read_text(encoding="utf-8")).get("feature_directory")
        marks = TASK.findall(Path(track, "tasks.md").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return 1
    return 0 if marks and all(mark in "xX" for mark in marks) else 1


if __name__ == "__main__":
    sys.exit(main())
