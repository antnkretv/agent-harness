from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .context import KIT, msg

SOURCES = KIT / "tools" / "vendor.json"
SKILLS = ".agents/skills"


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(msg("kit_git_failed", " ".join(args), done.stderr.strip()))
    return done.stdout


def fetch(source: dict, folder: Path) -> None:
    git(folder, "init", "-q")
    git(folder, "fetch", "-q", "--depth", "1", source["repository"], source["commit"])
    git(folder, "-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD")


def strip(text: str, keys: list[str]) -> str:
    """Ключи убираются только из фронтматтера: тело скилла остается словом первоисточника."""
    lines = text.split("\n")
    if not keys or lines[0] != "---":
        return text
    end = lines.index("---", 1)
    kept = [line for line in lines[1:end] if line.split(":", 1)[0].strip() not in keys]
    return "\n".join([lines[0], *kept, *lines[end:]])


def ship(source: dict, name: str, origin: Path) -> dict[str, dict]:
    target = KIT / "payload" / SKILLS / name
    if target.exists():
        shutil.rmtree(target)
    records = {}
    for path in sorted(item for item in origin.rglob("*") if item.is_file()):
        relative = path.relative_to(origin)
        if set(relative.parts) & set(source.get("exclude", [])):
            continue
        copy = target / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        if relative.as_posix() == "SKILL.md":
            copy.write_text(strip(path.read_text(encoding="utf-8"), source.get("strip", [])), encoding="utf-8", newline="\n")
        else:
            shutil.copyfile(path, copy)
        record = {"module": source["module"], "role": "managed"}
        if os.access(path, os.X_OK):
            copy.chmod(0o755)
            record["executable"] = True
        records[f"{SKILLS}/{name}/{relative.as_posix()}"] = record
    return records


def replace(files: dict, prefix: str, records: dict) -> dict:
    """Записи скилла встают на место прежних: остальной состав kit.json не переставляется."""
    keys = list(files)
    at = next((index for index, key in enumerate(keys) if key.startswith(prefix)), len(keys))
    kept = [(key, value) for key, value in files.items() if not key.startswith(prefix)]
    before = sum(1 for key in keys[:at] if not key.startswith(prefix))
    return dict(kept[:before] + list(records.items()) + kept[before:])


def vendor(args: argparse.Namespace) -> int:
    """--update сначала закрепляет коммит HEAD первоисточника; без него поставка повторяет закрепленный коммит."""
    sources = json.loads(SOURCES.read_text(encoding="utf-8"))
    kit = json.loads((KIT / "kit.json").read_text(encoding="utf-8"))
    for source in sources["sources"]:
        if args.update:
            source["commit"] = git(KIT, "ls-remote", source["repository"], "HEAD").split()[0]
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            fetch(source, folder)
            for name, path in source["skills"].items():
                kit["files"] = replace(kit["files"], f"{SKILLS}/{name}/", ship(source, name, folder / path))
                print(msg("kit_vendor_shipped", name, source["repository"], source["commit"][:12]))
    (KIT / "kit.json").write_text(json.dumps(kit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if args.update:
        SOURCES.write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0
