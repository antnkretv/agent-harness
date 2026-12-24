from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .context import KIT, msg
from .source import git

SOURCES = KIT / "tools" / "vendor.json"
SKILLS = ".agents/skills"
STAMP = re.compile(rb'"(?:installed|updated)_at": "[^"]*"')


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


def remote_head(repository: str) -> list[str]:
    try:
        return git("ls-remote", repository, "HEAD").split()
    except SystemExit as error:
        raise SystemExit(msg("kit_vendor_unreachable", repository, " ".join(str(error).split()))) from None


def head(repository: str) -> str:
    listed = remote_head(repository)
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
    Запись kit.json файлу поставки дает правило его каталога, исполняемость - режим файла.
    specify ставит в манифесты и реестр workflow время запуска: файл, который отличается только им, остается прежним."""
    keep = source.get("keep", [])
    folder = KIT / "payload" / target
    before = {}
    for path in sorted(folder.rglob("*")) if folder.exists() else []:
        if path.is_file() and not owned(path.relative_to(KIT / "payload").as_posix(), keep):
            before[path] = path.read_bytes()
            path.unlink()
    for path in sorted(item for item in origin.rglob("*") if item.is_file()):
        relative = path.relative_to(origin)
        published = f"{target}/{relative.as_posix()}"
        if owned(published, keep):
            continue
        copy = folder / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        fresh, old = path.read_bytes(), before.get(copy, b"")
        copy.write_bytes(old if STAMP.sub(b"", old) == STAMP.sub(b"", fresh) else fresh)
        if os.access(path, os.X_OK):
            copy.chmod(0o755)
    for path in sorted(folder.rglob("*"), reverse=True):
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()


def changed(shipped: list[tuple[dict, list[tuple[str, Path]]]]) -> int:
    """Счет от HEAD, а не от состояния до запуска: повтор команды не прячет поставку, которую еще не закоммитили.
    tools/vendor.json входит в счет: --update может изменить только закрепленный коммит."""
    paths = [SOURCES.relative_to(KIT).as_posix()]
    for source, places in shipped:
        paths += [f"payload/{target}" for target, _ in places]
        paths += [f":(exclude)payload/{path}" for path in source.get("keep", [])]
    return len(git("status", "--porcelain", "--untracked-files=all", "--no-renames", "--", *paths).splitlines())


def vendor(args: argparse.Namespace) -> int:
    """--update сначала закрепляет коммит HEAD первоисточника; без него поставка повторяет закрепленный коммит.
    Запись начинается, когда получены все первоисточники: отказ одного не оставляет поставку обновленной частично."""
    sources = read_sources(not args.update)
    for source in sources["sources"]:
        require_tools(source)
    with tempfile.TemporaryDirectory() as temp:
        fetched = []
        for source in sources["sources"]:
            if args.update:
                source["commit"] = head(source["repository"])
            folder = Path(tempfile.mkdtemp(dir=temp))
            try:
                fetch(source, folder)
            except SystemExit:
                remote_head(source["repository"])
                raise
            places = [(f"{SKILLS}/{name}", folder / path) for name, path in source["skills"].items()]
            places += [(tree, folder / tree) for tree in source.get("trees", [])]
            for _, origin in places:
                if not origin.is_dir():
                    missing = origin.relative_to(folder).as_posix()
                    raise SystemExit(msg("kit_vendor_place_missing", source["repository"], source["commit"][:12], missing))
            fetched.append((source, places))
        for source, places in fetched:
            for target, origin in places:
                ship(source, target, origin)
            print(msg("kit_vendor_shipped", source["repository"], source["commit"][:12], len(places)))
    if args.update:
        SOURCES.write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(msg("kit_vendor_changed", changed(fetched)))
    return 0
