#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import FILES_STATE, HARNESS_BLOCK, KIT_LINK, ROOT, gate_git, installed_record, lock_kit, msg, shell_files  # noqa: E402


def written(path: str, entry: dict) -> bytes | None:
    try:
        with open(os.path.join(ROOT, path), "rb") as handle:
            data = handle.read()
    except FileNotFoundError:
        return None
    if entry.get("role") != "block":
        return data
    block = entry.get("block", "core")
    found = next((m for m in HARNESS_BLOCK.finditer(data.decode("utf-8", "replace")) if m.group(1) == block), None)
    return found.group(0).encode("utf-8") if found else None


def main() -> int:
    argparse.ArgumentParser(description=msg("harness_files_cli")).parse_args()
    files = shell_files()
    if not files:
        print(msg("harness_files_no_lock", f"{KIT_LINK}/{FILES_STATE}"))
        return 1
    failed = 0
    pinned = lock_kit().get("tree", "")
    record = installed_record()
    if record and pinned and record.get("kit") != pinned:
        failed += 1
        print(msg("harness_files_stale", record.get("kit", "")[:12], pinned[:12]))
    for path, digest in record.get("files", {}).items():
        files.setdefault(path, {"role": "managed", "sha256": digest, "installed": True, "extend": record.get("extend", {}).get(path, "")})
    tracked = set(gate_git("ls-files", "-z", unread=msg("gate_tree_unread")).split("\0"))
    for path in sorted(path for path, entry in files.items() if entry.get("installed") and path in tracked):
        failed += 1
        print(msg("harness_files_tracked", path))
    for path, entry in sorted(files.items()):
        if not entry.get("sha256") or entry.get("role") == "seed":
            continue
        current = written(path, entry)
        if current is not None and hashlib.sha256(current).hexdigest() == entry["sha256"]:
            continue
        failed += 1
        if entry.get("role") == "block":
            print(msg("harness_files_block", path))
        else:
            print(msg("harness_files_managed", path, entry.get("extend") or msg("harness_files_extend")))
    if failed:
        print(msg("harness_files_failed", failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
