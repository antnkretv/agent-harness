from __future__ import annotations

from contextlib import ExitStack, contextmanager

import argparse
import dataclasses
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

from .catalog import effective, load_catalog
from .documents import block_of, json_text, markers
from .render import plan
from .resources import (GITHOOKS, GITIGNORE, KIT_LINK, KIT_MANIFEST, POSIX_MODES, PROJECT, SETUP, Refusal, agent_links, git, kit_path, kit_place, kit_root, link_of, load_json, loader,
                        msg, payload_module, prefixes, repository, say, sha256, visible_path)
from .state import Installer
from .verify import installed_kit

BUILT = ".built"
AGENT_LINKS = ".harness/lib/agent_links.py"
AGENT_RULES = ".harness/scripts/agent/agent-rules.py"
EXCLUDE = "info/exclude"
CORE = "core"
SECTION = "# harness:begin ", "# harness:end "
LOCK_TRIES, LOCK_PAUSE, LOCK_STALE = 300, 0.05, 10
INSTALL_WAIT = 600


def archive_build(archive: Path) -> tuple[str, dict, str]:
    with tarfile.open(archive) as tar:
        manifests = [member for member in tar.getmembers() if member.name.partition("/")[2] == KIT_MANIFEST]
        if len(manifests) != 1:
            raise Refusal(msg("install_archive_shape", archive))
        kit = json.loads(tar.extractfile(manifests[0]).read().decode("utf-8"))
        files = [(member.name.split("/", 1)[1], tar.extractfile(member).read())
                 for member in tar.getmembers() if member.isfile() and "/" in member.name and "__pycache__" not in member.name.split("/")]
    return sha256(archive.read_bytes()), kit, loader().tree_digest(files)


def git_file(root: Path, name: str) -> Path:
    found = Path(git(root, "rev-parse", "--git-path", name))
    return found if found.is_absolute() else root / found


def project_file(root: Path, name: str) -> Path:
    return root / ".harness" / "project" / name


def record_path(root: Path) -> Path:
    return project_file(root, "installed.json")


def exclude_sections(text: str) -> tuple[list[str], dict[str, list[str]]]:
    own, sections, current = [], {}, None
    for line in text.splitlines():
        if current is None and line.startswith(SECTION[0]):
            current = line[len(SECTION[0]):]
            sections[current] = []
        elif current is not None and line == SECTION[1] + current:
            current = None
        elif current is not None:
            sections[current].append(line)
        else:
            own.append(line)
    return own, sections


def worktrees(root: Path) -> set[str]:
    found = set()
    for entry in git(root, "worktree", "list", "--porcelain").split("\n\n"):
        lines = entry.splitlines()
        if lines and lines[0].startswith("worktree ") and not any(line.split(" ")[0] in ("bare", "prunable") for line in lines):
            found.add(os.path.normcase(os.path.realpath(lines[0][len("worktree "):])))
    return found


def listed(name: str, common: str, live: set[str]) -> bool:
    if os.path.normcase(os.path.realpath(name)) == os.path.normcase(os.path.realpath(common)):
        return True
    try:
        pointer = Path(name, "gitdir").read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return os.path.normcase(os.path.realpath(os.path.dirname(pointer))) in live


def claimed(lock: Path) -> int:
    for _ in range(LOCK_TRIES):
        try:
            return os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
        except FileExistsError:
            try:
                seen = lock.stat()
                if time.time() - seen.st_mtime > LOCK_STALE and lock.stat().st_ino == seen.st_ino:
                    lock.unlink()
                    continue
            except FileNotFoundError:
                continue
            time.sleep(LOCK_PAUSE)
    raise Refusal(msg("install_lock_busy", lock))


@contextmanager
def serialized(root: Path):
    lock = project_file(root, "install.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    locks = payload_module("file_lock", ".harness/lib/file_lock.py")
    deadline = time.monotonic() + INSTALL_WAIT
    with ExitStack() as held:
        while True:
            try:
                held.enter_context(locks.locked(lock))
                break
            except locks.Busy:
                if time.monotonic() > deadline:
                    raise Refusal(msg("install_lock_busy", lock)) from None
                time.sleep(LOCK_PAUSE)
        yield


def exclude(root: Path, paths: list[str], ignored: list[str] | None) -> None:
    target = git_file(root, EXCLUDE)
    key = git(root, "rev-parse", "--absolute-git-dir")
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    live = worktrees(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.with_name(target.name + ".lock")
    handle = claimed(lock)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            text = target.read_text(encoding="utf-8") if target.is_file() else ""
            own, sections = exclude_sections(text)
            sections = {name: lines for name, lines in sections.items()
                        if name != key and (name == CORE or listed(name, common, live))}
            if ignored is not None:
                sections[CORE] = ignored
            sections[key] = ["/" + path for path in sorted(paths)]
            lines = own + [line for name, found in sections.items() for line in (SECTION[0] + name, *found, SECTION[1] + name)]
            fresh = "\n".join(lines) + "\n"
            out.write(fresh)
    except BaseException:
        lock.unlink(missing_ok=True)
        raise
    if fresh == text:
        lock.unlink(missing_ok=True)
    else:
        os.replace(lock, target)


def gitignored(every: list) -> list[str]:
    item = next(item for item in every if item.path == GITIGNORE)
    text = item.content.decode("utf-8")
    span = block_of(text, *markers(item.path, CORE))
    return text[span[0]:span[1]].splitlines()[1:-1]


def linked(path: Path) -> bool:
    return agent_links().linked(path)


def make_link(link: Path, target: Path) -> None:
    agent_links().make(link, target)


def recorded(record: Path) -> dict:
    return json.loads(record.read_text(encoding="utf-8")) if record.is_file() else {}


MARKDOWN_TARGET = re.compile(r"(\]\(<?)([^)\s>#]+)")


def relinked(items: list) -> list:
    placed = {item.path for item in items}
    folders = {folder for path in placed for folder in prefixes(path)[:-1]}
    shared = {folder for path in placed if link_of(path) for folder in prefixes(path)[:-1]}

    def visible(path: str) -> str:
        if link_of(path) or path == ".harness" or path in shared:
            return path
        if path in placed:
            return kit_path(path)
        if path in folders:
            return kit_path(path + "/").rstrip("/")
        return path

    fresh = []
    for item in items:
        if not item.path.endswith((".md", ".mdc")):
            fresh.append(item)
            continue
        here, there = posixpath.dirname(item.path), posixpath.dirname(visible_path(item.path))

        def moved(match: re.Match[str]) -> str:
            target = match.group(2)
            if re.match(r"[a-z][a-z0-9+.-]*:", target) or target.startswith("/") or "${" in target:
                return match.group(0)
            resolved = posixpath.normpath(posixpath.join(here, target))
            if resolved.startswith("..") or (here == there and visible(resolved) == resolved):
                return match.group(0)
            found = posixpath.relpath(visible(resolved), there or ".")
            return match.group(1) + found + ("/" if target.endswith("/") and not found.endswith("/") else "")

        text = MARKDOWN_TARGET.sub(moved, item.content.decode("utf-8"))
        fresh.append(dataclasses.replace(item, content=text.encode("utf-8")))
    return fresh


def build_key(items: list) -> str:
    return sha256("".join(f"{kit_place(item.path)}\0{sha256(item.content)}\0{int(item.executable)}\n"
                          for item in sorted(items, key=lambda item: item.path)).encode("utf-8"))[:24]


def intact(path: Path, item) -> bool:
    try:
        return path.read_bytes() == item.content and (not POSIX_MODES or bool(path.stat().st_mode & 0o100) == item.executable)
    except OSError:
        return False


def complete(target: Path, items: list) -> bool:
    return (target / BUILT).is_file() and all(intact(target / kit_place(item.path), item) for item in items)


def copy_key(root: Path) -> str:
    return sha256(git(root, "rev-parse", "--absolute-git-dir").encode("utf-8"))[:12]


def built(items: list, kit: dict, copy: str) -> Path:
    builds = loader().home_of(kit).parent / "builds"
    target = builds / f"{copy}-{build_key(items)}"
    if complete(target, items):
        return target
    builds.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".build-", dir=builds))
    try:
        for item in items:
            path = work / kit_place(item.path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(item.content)
            if POSIX_MODES:
                path.chmod(0o755 if item.executable else 0o644)
        (work / BUILT).write_text("", encoding="utf-8")
        stale = work.with_name(work.name + "-stale")
        try:
            if target.exists():
                os.replace(target, stale)
            os.replace(work, target)
        except OSError as error:
            if not complete(target, items):
                raise Refusal(msg("install_build_busy", target, error)) from error
        shutil.rmtree(stale, ignore_errors=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return target


def retired(root: Path, paths, keep: set[str]) -> list[str]:
    gone = []
    for path in sorted(paths):
        target = root / path
        if path in keep or path.startswith(KIT_LINK + "/") or not (target.is_file() or linked(target)) \
                or any(linked(root / folder) for folder in prefixes(path)[:-1]):
            continue
        target.unlink()
        gone.append(path)
        folder = target.parent
        while folder != root and folder.is_dir() and not linked(folder) and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    return gone


def kit_copied(project: dict) -> bool:
    return (project.get(SETUP) or {}).get("kitCopy") is True


def place_files(root: Path, every: list, kit: dict, tree: str, ignored: list[str] | None, copied: bool) -> Installer:
    items = relinked([item for item in every if item.place == "lock"])
    record = record_path(root)
    previous = recorded(record)
    installer = Installer(root, False)
    copy = copy_key(root)
    build = built(items, kit, copy)
    tracked = {item.path for item in every if item.place != "lock"}
    keep = {link_of(item.path) for item in items} | {item.path for item in items if link_of(item.path)} | tracked
    filed = {item.path for item in items if link_of(item.path) == item.path} | tracked
    for path in retired(root, previous.get("files", {}), filed) + retired(root, previous.get("links", {}), keep):
        installer.report.append((path, msg("state_retired")))
    links = []
    for link in sorted({link_of(item.path) for item in items} - {""}):
        if (root / link).is_dir() and not linked(root / link):
            links += [item.path for item in items if item.path.startswith(link + "/")]
        else:
            links.append(link)
    exclude(root, links, ignored)
    loader().linked(root / KIT_LINK, build, copied)
    for link in links:
        target = root / kit_path(link)
        if agent_links().current(root / link, target):
            installer.unchanged += 1
            continue
        if linked(root / link) or (root / link).is_file():
            (root / link).unlink()
        make_link(root / link, target)
        installer.report.append((link, msg("state_updated")))
    files = {visible_path(item.path): sha256(item.content) for item in items}
    text = json_text({"kit": tree, "build": build.name,
                      "files": dict(sorted(files.items())), "links": {link: kit_path(link) for link in links},
                      "extend": {visible_path(item.path): item.extend for item in sorted(items, key=lambda item: item.path) if item.extend}})
    if previous.get("build") != build.name:
        installer.report.append((KIT_LINK, msg("state_updated")))
    else:
        installer.unchanged += len(items)
    if not record.is_file() or record.read_text(encoding="utf-8") != text:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(text, encoding="utf-8", newline="\n")
    for old in build.parent.glob(f"{copy}-*"):
        if old != build and old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
    return installer


def layer_checked(root: Path, every: list) -> None:
    layer = "\n".join(item.path for item in every if item.place == "lock")
    planned = subprocess.run([sys.executable, "-B", str(kit_root() / "payload" / AGENT_RULES), "--root", str(root), "--dry-run", "--layer"],
                             cwd=root, input=layer, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if planned.returncode:
        raise Refusal(planned.stderr.strip())


def placed_layer(root: Path, every: list, kit: dict, tree: str, quiet: bool = False, warned: bool = True,
                 ignored: list[str] | None = None, copied: bool = False, strict: bool = True) -> Installer:
    with serialized(root):
        installer = place_files(root, every, kit, tree, ignored, copied)
        moved = subprocess.run([sys.executable, str(root / kit_path(AGENT_RULES))], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if not quiet:
            print(moved.stdout, end="")
        if moved.returncode:
            raise Refusal(moved.stderr.strip())
        if not quiet and warned:
            print(moved.stderr, end="")
        agents = subprocess.run([sys.executable, str(root / kit_path(AGENT_LINKS)), str(root)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if agents.returncode:
            if strict:
                raise Refusal(agents.stderr.strip())
            print(agents.stderr.strip(), file=sys.stderr)
    return installer


def install(args: argparse.Namespace) -> int:
    root = repository(args.target)
    lock, kit = installed_kit(root)
    project = effective(load_json(root / PROJECT, msg("no_project", root / PROJECT)))
    every = plan(kit_root(), kit, load_catalog(), project, root, lock)
    layer_checked(root, every)
    installer = placed_layer(root, every, kit, lock["kit"].get("tree", ""), copied=kit_copied(project), strict=False)
    git(root, "config", "core.hooksPath", GITHOOKS, check=False)
    if installer.report:
        updated = sum(1 for _, state in installer.report if state == msg("state_updated"))
        say("install_summary", lock["kit"].get("version"), installer.unchanged + updated, len(installer.report))
    return 0
