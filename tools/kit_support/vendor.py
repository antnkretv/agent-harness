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
    """Источник с render - CLI первоисточника: поставку пишет его команда в пустом репозитории, а не checkout."""
    git(folder, "init", "-q")
    for link, target in source.get("links", {}).items():
        (folder / link).parent.mkdir(parents=True, exist_ok=True)
        (folder / link).resolve().parent.joinpath(target).mkdir(parents=True, exist_ok=True)
        (folder / link).symlink_to(target)
    if "render" in source:
        command = ["uvx", "--from", f"git+{source['repository']}@{source['commit']}", *source["render"]]
        done = subprocess.run(command, cwd=folder, capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(msg("kit_vendor_render_failed", " ".join(command), done.stderr.strip()[-2000:]))
        return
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


def owned(path: str, keep: list[str]) -> bool:
    return any(path == item or path.startswith(item.rstrip("/") + "/") for item in keep)


def ship(source: dict, target: str, origin: Path) -> dict[str, dict]:
    """Файлы комплекта из keep внутри поставочного дерева остаются как есть: поставка их не пишет и не снимает."""
    keep = source.get("keep", [])
    folder = KIT / "payload" / target
    for path in sorted(folder.rglob("*")) if folder.exists() else []:
        if path.is_file() and not owned(path.relative_to(KIT / "payload").as_posix(), keep):
            path.unlink()
    records = {}
    for path in sorted(item for item in origin.rglob("*") if item.is_file()):
        relative = path.relative_to(origin)
        published = f"{target}/{relative.as_posix()}"
        if set(relative.parts) & set(source.get("exclude", [])) or owned(published, keep):
            continue
        copy = folder / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        if relative.as_posix() == "SKILL.md":
            copy.write_text(strip(path.read_text(encoding="utf-8"), source.get("strip", [])), encoding="utf-8", newline="\n")
        else:
            shutil.copyfile(path, copy)
        record = {"module": source["module"], "role": "managed"}
        if os.access(path, os.X_OK):
            copy.chmod(0o755)
            record["executable"] = True
        records[published] = record
    for path in sorted(folder.rglob("*"), reverse=True):
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    return records


def replace(files: dict, prefix: str, records: dict, keep: list[str]) -> dict:
    """Записи встают на место прежних, записи файлов комплекта из keep не трогаются: остальной состав kit.json не
    переставляется."""
    gone = [key for key in files if key.startswith(prefix) and not owned(key, keep)]
    keys = list(files)
    at = keys.index(gone[0]) if gone else len(keys)
    kept = [(key, value) for key, value in files.items() if key not in gone]
    before = sum(1 for key in keys[:at] if key not in gone)
    return dict(kept[:before] + list(records.items()) + kept[before:])


def vendor(args: argparse.Namespace) -> int:
    """--update сначала закрепляет коммит HEAD первоисточника; без него поставка повторяет закрепленный коммит."""
    sources = json.loads(SOURCES.read_text(encoding="utf-8"))
    kit = json.loads((KIT / "kit.json").read_text(encoding="utf-8"))
    for source in sources["sources"]:
        if args.update:
            source["commit"] = git(KIT, "ls-remote", source["repository"], "HEAD").split()[0]
        keep = source.get("keep", [])
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            fetch(source, folder)
            places = [(f"{SKILLS}/{name}", path) for name, path in source["skills"].items()]
            places += [(tree, tree) for tree in source.get("trees", [])]
            for target, path in places:
                kit["files"] = replace(kit["files"], target + "/", ship(source, target, folder / path), keep)
                print(msg("kit_vendor_shipped", target, source["repository"], source["commit"][:12]))
    (KIT / "kit.json").write_text(json.dumps(kit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if args.update:
        SOURCES.write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0
