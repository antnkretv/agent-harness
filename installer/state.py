from __future__ import annotations

import functools
import json
import re
import stat
import tomllib
from pathlib import Path

from .documents import (DROPPED, block_of, compose, converted, entry_markers, hollow, json_indent, json_text, layout, markers,
                        merge_json, overlay_json, seed_bytes, unshipped, unwired)
from .render import AGENT_SERVERS, server_clashes
from .resources import (
    GITIGNORE,
    PROJECT_BLOCK,
    Item,
    payload_module,
    POSIX_MODES,
    Refusal,
    git,
    git_run,
    index_modes,
    msg,
    sha256,
    prune,
    tracks_modes,
)



GITLAB_ROOT, GITLAB_OWN = ".gitlab-ci.yml", ".gitlab/ci/project{}.yml"


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


class Installer:
    def __init__(self, root: Path, dry_run: bool, placed: set[str] = frozenset()):
        self.root = root
        self.dry_run = dry_run
        self.report: list[tuple[str, str]] = []
        self.notes = 0
        self.warnings: list[str] = []
        self.unchanged = 0
        self.moded: set[str] = set()
        self.dropped: list[str] = []
        self.placed = placed
        self.gitlab_moved = ""

    def shell(self, every: list[Item], lock: dict, kit: dict) -> None:
        self.run([item for item in every if item.place == "shell"], lock,
                 frozenset(item.path for item in every if item.place == "lock"), frozenset({*kit["files"], *kit.get("absent", [])}))
        if self.gitlab_moved:
            flow = payload_module("gitlab_workflow", ".harness/scripts/gitlab_workflow.py")
            self.write(self.gitlab_moved, flow.aligned(str(self.root), self.gitlab_moved, flow.KIT_FILE).encode("utf-8"), False)

    def run(self, planned: list[Item], lock: dict, kept: frozenset[str], ships: frozenset[str]) -> None:
        handlers = {"managed": self.managed, "json": self.managed, "seed": self.seed, "block": self.block}
        prior = lock["files"]
        for item in planned:
            handlers[item.role](item, prior.get(item.path, {}))
            if item.role in ("managed", "json"):
                self.set_mode(item.path, item.executable)
        done = {item.path for item in planned}
        for path, entry in prior.items():
            if path in done or path in kept:
                continue
            if entry.get("source", path) not in ships:
                if (self.root / path).is_file():
                    self.report.append((path, msg("state_released")))
            elif entry.get("role") == "seed":
                self.retire_seed(path, entry)
            else:
                self.retire(path, entry)

    def retire_seed(self, path: str, entry: dict) -> None:
        target = self.root / path
        if not target.is_file() or target.is_symlink():
            return
        if entry.get("sha256") != sha256(target.read_bytes()):
            self.notes += 1
            return
        if not self.dry_run:
            self.remove(target)
        self.report.append((path, msg("state_retired")))

    def write(self, path: str, data: bytes, executable: bool) -> None:
        if self.dry_run:
            return
        self.put(path, data)
        self.set_mode(path, executable)

    def put(self, path: str, data: bytes) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            target.unlink()
        elif target.is_file() and target.read_bytes() == data:
            return
        target.write_bytes(data)

    @functools.cached_property
    def index(self) -> dict[str, str]:
        return index_modes(self.root)

    @functools.cached_property
    def tracks_modes(self) -> bool:
        return tracks_modes(self.root)

    def set_mode(self, path: str, executable: bool) -> None:
        if self.dry_run or path in self.moded:
            return
        self.moded.add(path)
        if POSIX_MODES:
            target = self.root / path
            mode = target.stat().st_mode
            wanted = mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH if executable else mode & ~0o111
            if wanted != mode:
                target.chmod(wanted)
        if self.tracks_modes:
            return
        mode = self.index.get(path)
        if (mode == "100755") == executable:
            return
        if mode is None and git_run(self.root, "check-ignore", "-q", "--", path).returncode == 0:
            if executable:
                self.warnings.append(msg("apply_mode_ignored", path))
            return
        git(self.root, "update-index", "--add", "--chmod=" + ("+x" if executable else "-x"), "--", path, check=False)

    def retire(self, path: str, entry: dict) -> None:
        target = self.root / path
        if not target.is_file():
            return
        rest = None
        if entry.get("role") == "json":
            current = target.read_bytes()
            try:
                found = unshipped(json.loads(current), entry.get("lists", {}), "")
            except json.JSONDecodeError as error:
                raise Refusal(msg("json_broken", path, error)) from None
            rest = None if found is DROPPED or hollow(found) else json_text(found, json_indent(current))
        elif entry.get("role") == "block":
            text = target.read_bytes().decode("utf-8", "replace")
            span = block_of(text, *entry_markers(path, entry))
            if span is None:
                return
            start = text.rfind("\n", 0, span[0]) + 1
            start = span[0] if text[start:span[0]].strip() else start
            stop = span[1] + 1 if text[span[1]:span[1] + 1] == "\n" else span[1]
            rest = text[:start] + text[stop:]
            found = layout(path, rest, entry.get("block", "core"))
            if not found.mine and not found.title and not "".join(found.outside).strip():
                rest = None
        if not self.dry_run:
            if rest is None:
                self.remove(target)
            else:
                target.write_bytes(rest.encode("utf-8"))
        self.report.append((path, msg("state_retired")))

    def remove(self, target: Path) -> None:
        target.unlink(missing_ok=True)
        prune(self.root, target)

    def managed(self, item: Item, previous: dict) -> None:
        target = self.root / item.path
        new = item.content
        if not target.exists() or target.is_symlink():
            self.write(item.path, new, item.executable)
            self.report.append((item.path, msg("state_created")))
            return
        current = target.read_bytes()
        if item.role == "json" and current != new:
            try:
                kit, mine = json.loads(new), json.loads(current)
            except json.JSONDecodeError as error:
                raise Refusal(msg("json_broken", item.path, error)) from None
            merged = overlay_json(kit, mine, previous.get("lists")) if previous else merge_json(mine, kit)
            new = json_text(merged, json_indent(current)).encode("utf-8")
        if current == new:
            self.unchanged += 1
            return
        self.write(item.path, new, item.executable)
        self.report.append((item.path, msg("state_updated")))

    def seed(self, item: Item, previous: dict) -> None:
        target = self.root / item.path
        content = seed_bytes(item.path, item.content)
        if target.exists() and not previous and unwired(item.path, target.read_text(encoding="utf-8", errors="replace")):
            text = converted(item.path, target.read_text(encoding="utf-8"), item.content.decode("utf-8", "replace"))
            self.write(item.path, text.encode("utf-8"), item.executable)
            self.report.append((item.path, msg("state_seed_wired")))
        elif target.exists() and item.path in self.placed and not previous:
            self.write(item.path, content, item.executable)
            self.report.append((item.path, msg("state_seed_adopted")))
        elif target.exists() and item.relinked and previous.get("sha256") == sha256(target.read_bytes()) != sha256(content):
            self.write(item.path, content, item.executable)
            self.report.append((item.path, msg("state_updated")))
        elif target.exists():
            if previous:
                self.unchanged += 1
            else:
                self.notes += 1
        elif previous:
            self.unchanged += 1
        else:
            self.write(item.path, content, item.executable)
            self.report.append((item.path, msg("state_created")))

    def gitlab_own(self, current: str) -> str:
        number = 1
        while (self.root / (own := GITLAB_OWN.format(f"-{number}" if number > 1 else ""))).exists():
            number += 1
        self.write(own, current.encode("utf-8"), False)
        self.report.append((own, msg("state_created")))
        self.gitlab_moved = own
        begin, end = markers(GITLAB_ROOT, PROJECT_BLOCK)
        return f"{begin}\n  - local: {own}\n    rules:\n      - if: $HARNESS_PIPELINE == null\n{end}\n"

    def block(self, item: Item, previous: dict) -> None:
        target = self.root / item.path
        text = item.content.decode("utf-8")
        begin, end = markers(item.path, item.block)
        span = block_of(text, begin, end)
        if span is None:
            raise Refusal(msg("block_markers_missing", item.path, begin))
        new_block = text[span[0]:span[1]]
        if not target.exists():
            self.write(item.path, compose(item.path, text, text, item.block).encode("utf-8"), item.executable)
            self.report.append((item.path, msg("state_created")))
            return
        current = target.read_text(encoding="utf-8")
        found = block_of(current, begin, end)
        if item.path == GITLAB_ROOT and found is None and current.strip():
            current = self.gitlab_own(current)
        clashes = server_clashes(current, new_block) if found is None and AGENT_SERVERS.get(item.path) == "codex" else []
        if clashes:
            named = ", ".join(msg("state_server_same", name) if not other else msg("state_server_second", name, other)
                              for name, other in clashes)
            raise Refusal(msg("apply_servers_clash", item.path, named))
        joined = compose(item.path, current, text, item.block)
        if item.path == GITIGNORE and found is not None:
            kept = set(joined.splitlines())
            self.dropped += [line for line in current[found[0]:found[1]].splitlines()
                             if line.strip() and not line.startswith("#") and line not in kept]
        if item.path.endswith(".toml"):
            try:
                tomllib.loads(joined)
            except tomllib.TOMLDecodeError as error:
                raise Refusal(msg("block_toml_clash", item.path, error)) from None
        if joined == current:
            self.unchanged += 1
            return
        self.write(item.path, joined.encode("utf-8"), item.executable)
        self.report.append((item.path, msg("state_block_added" if found is None else "state_updated")))
