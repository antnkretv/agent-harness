from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .context import KIT, msg
from .source import git

SOURCES = KIT / "tools" / "vendor.json"
SKILLS = ".agents/skills"


def read_sources(pinned: bool) -> dict:
    try:
        data = json.loads(SOURCES.read_text(encoding="utf-8"))
        for source in data["sources"]:
            source["repository"], source["skills"], pinned and source["commit"]
    except (OSError, ValueError, LookupError, TypeError) as error:
        raise SystemExit(msg("kit_vendor_broken", f"{type(error).__name__}: {error}")) from None
    return data


def require_tools(source: dict) -> None:
    for tool in ("git", "uvx") if "render" in source else ("git",):
        if not shutil.which(tool):
            raise SystemExit(msg("kit_vendor_tool_missing", source["repository"], tool))


def head(repository: str) -> str:
    listed = git("ls-remote", repository, "HEAD").split()
    if not listed:
        raise SystemExit(msg("kit_vendor_head_missing", repository))
    return listed[0]


def fetch(source: dict, folder: Path) -> None:
    """Источник с render - CLI первоисточника: поставку пишет его команда в пустом репозитории, а не checkout."""
    git("init", "-q", cwd=folder)
    for link, target in source.get("links", {}).items():
        (folder / link).parent.mkdir(parents=True, exist_ok=True)
        (folder / link).resolve().parent.joinpath(target).mkdir(parents=True, exist_ok=True)
        (folder / link).symlink_to(target)
    if "render" in source:
        command = ["uvx", "--from", f"git+{source['repository']}@{source['commit']}", *source["render"]]
        done = subprocess.run(command, cwd=folder, capture_output=True, text=True, check=False)
        if done.returncode:
            raise SystemExit(msg("kit_vendor_render_failed", " ".join(command), done.stderr.strip()[-2000:]))
        return
    git("fetch", "-q", "--depth", "1", source["repository"], source["commit"], cwd=folder)
    git("-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD", cwd=folder)


def owned(path: str, keep: list[str]) -> bool:
    return any(path == item or path.startswith(item.rstrip("/") + "/") for item in keep)


def ship(source: dict, target: str, origin: Path) -> None:
    """Файлы комплекта из keep внутри поставочного дерева остаются как есть: поставка их не пишет и не снимает.
    Запись kit.json файлу поставки дает правило его каталога, исполняемость - режим файла."""
    keep = source.get("keep", [])
    folder = KIT / "payload" / target
    for path in sorted(folder.rglob("*")) if folder.exists() else []:
        if path.is_file() and not owned(path.relative_to(KIT / "payload").as_posix(), keep):
            path.unlink()
    for path in sorted(item for item in origin.rglob("*") if item.is_file()):
        relative = path.relative_to(origin)
        published = f"{target}/{relative.as_posix()}"
        if owned(published, keep):
            continue
        copy = folder / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, copy)
        if os.access(path, os.X_OK):
            copy.chmod(0o755)
    for path in sorted(folder.rglob("*"), reverse=True):
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()


def shipped(source: dict, previous: str | None, places: int) -> str:
    repository, commit = source["repository"], source["commit"][:12]
    if not previous:
        return msg("kit_vendor_pinned", repository, commit, places)
    if previous == source["commit"]:
        return msg("kit_vendor_unmoved", repository, commit, places)
    return msg("kit_vendor_moved", repository, previous[:12], commit, places)


def vendor(args: argparse.Namespace) -> int:
    """--update сначала закрепляет коммит HEAD первоисточника; без него поставка повторяет закрепленный коммит.
    Запись начинается, когда получены все первоисточники: отказ одного не оставляет поставку обновленной частично."""
    sources = read_sources(not args.update)
    for source in sources["sources"]:
        require_tools(source)
    with tempfile.TemporaryDirectory() as temp:
        fetched = []
        for source in sources["sources"]:
            previous = source.get("commit")
            if args.update:
                source["commit"] = head(source["repository"])
            folder = Path(tempfile.mkdtemp(dir=temp))
            fetch(source, folder)
            places = [(f"{SKILLS}/{name}", folder / path) for name, path in source["skills"].items()]
            places += [(tree, folder / tree) for tree in source.get("trees", [])]
            for _, origin in places:
                if not origin.is_dir():
                    missing = origin.relative_to(folder).as_posix()
                    raise SystemExit(msg("kit_vendor_place_missing", source["repository"], source["commit"][:12], missing))
            fetched.append((source, previous, places))
        for source, previous, places in fetched:
            for target, origin in places:
                ship(source, target, origin)
            if args.update:
                print(shipped(source, previous, len(places)))
            else:
                print(msg("kit_vendor_shipped", source["repository"], source["commit"][:12], len(places)))
    if args.update:
        SOURCES.write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0
