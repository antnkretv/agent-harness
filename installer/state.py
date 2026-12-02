from __future__ import annotations

import functools
import json
import os
import re
import stat
import subprocess
import tomllib
from pathlib import Path

from .documents import (block_of, compose, converted, entry_markers, json_indent, json_text, kit_lists, layout, markers, merge_json,
                        overlay_json, refreshed, relinked, seeded, unproxied, untouched, unwired, LEGACY_LINES, LEGACY_PREAMBLES,
                        LEGACY_PROXIES, RETIRED_SEEDS)
from .render import AGENT_SERVERS, CLAUDE_SETTINGS, TOML_KEY, server_clashes, unlaunched
from .resources import (
    PROJECT_BLOCK,
    Item,
    POSIX_MODES,
    Refusal,
    git,
    handed,
    handed_servers,
    index_modes,
    msg,
    prune,
    sha256,
    tracks_modes,
)



def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


class Installer:
    def __init__(self, root: Path, dry_run: bool):
        self.root = root
        self.dry_run = dry_run
        self.report: list[tuple[str, str]] = []
        self.notes: list[tuple[str, str]] = []
        self.warnings: list[str] = []
        self.unchanged = 0
        self.moded: set[str] = set()
        self.placed: set[str] = set()
        self.dropped: set[str] = set()

    def shell(self, every: list[Item], lock: dict, released: frozenset[str]) -> dict:
        return self.run([item for item in every if item.place == "shell"], lock, released,
                        frozenset(item.path for item in every if item.place == "lock"))

    def run(self, planned: list[Item], lock: dict, released: frozenset[str], kept: frozenset[str] = frozenset()) -> dict:
        files = {}
        handlers = {"managed": self.managed, "json": self.managed, "seed": self.seed, "block": self.block}
        paths = {item.path for item in planned} | kept
        for path, entry in lock.get("files", {}).items():
            if entry.get("role") == "seed" and path in RETIRED_SEEDS and path not in paths:
                self.unseed(path)
        for item in planned:
            files[item.path] = handlers[item.role](item, lock.get("files", {}).get(item.path, {}))
            if item.role in ("managed", "json"):
                self.set_mode(item.path, item.executable)
        for path, entry in lock.get("files", {}).items():
            if path in files or path in kept:
                continue
            if entry.get("role") == "seed":
                if path in LEGACY_PROXIES:
                    self.unproxy(path)
                continue
            if handed(path, released):
                self.report.append((path, msg("state_released")))
            elif not self.keep_servers(path, entry):
                self.retire(path, entry)
        return files

    def write(self, path: str, data: bytes, executable: bool) -> None:
        if self.dry_run:
            return
        self.put(path, data)
        self.set_mode(path, executable)

    def put(self, path: str, data: bytes) -> bool:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file() and target.read_bytes() == data:
            return False
        fresh = target.with_name(f".{target.name}.{os.getpid()}.harness-new")
        fresh.write_bytes(data)
        if target.is_file():
            os.chmod(fresh, target.stat().st_mode)
        os.replace(fresh, target)
        return True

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
        if mode is None and subprocess.run(["git", "check-ignore", "-q", "--", path], cwd=self.root).returncode == 0:
            if executable:
                self.warnings.append(msg("apply_mode_ignored", path))
            return
        git(self.root, "update-index", "--add", "--chmod=" + ("+x" if executable else "-x"), "--", path, check=False)

    def retire(self, path: str, entry: dict) -> None:
        target = self.root / path
        if not target.is_file():
            return
        rest = None
        if entry.get("role") == "block":
            text = target.read_bytes().decode("utf-8", "replace")
            span = block_of(text, *entry_markers(path, entry))
            if span is None:
                return
            start = text.rfind("\n", 0, span[0]) + 1
            start = span[0] if text[start:span[0]].strip() else start
            stop = span[1] + 1 if text[span[1]:span[1] + 1] == "\n" else span[1]
            rest = text[:start] + text[stop:]
            found = layout(path, text, entry.get("block", "core"))
            if entry.get("created") and not found.mine and not "".join(found.outside).strip():
                rest = None
        if not self.dry_run:
            if rest is None:
                self.remove(target)
            else:
                target.write_bytes(rest.encode("utf-8"))
        self.report.append((path, msg("state_retired")))

    def unproxy(self, path: str) -> None:
        target = self.root / path
        rest = unproxied(path, target.read_bytes()) if target.is_file() else None
        if rest is None:
            return
        if not self.dry_run:
            if rest:
                target.write_bytes(rest)
            else:
                self.remove(target)
        self.report.append((path, msg("state_seed_unproxied" if rest else "state_seed_unproxied_empty")))

    def unseed(self, path: str) -> None:
        target = self.root / path
        if not target.is_file():
            return
        if not untouched(path, target.read_bytes()):
            self.notes.append((path, msg("state_seed_left")))
            return
        self.dropped.add(path)
        if not self.dry_run:
            self.remove(target)
        self.report.append((path, msg("state_seed_dropped")))

    def present(self, path: str) -> bool:
        return path not in self.dropped and (self.root / path).exists()

    def remove(self, target: Path) -> None:
        target.unlink(missing_ok=True)
        prune(self.root, target)

    def managed(self, item: Item, previous: dict) -> dict:
        target = self.root / item.path
        new = item.content
        entry = {"role": item.role, "module": item.module}
        if item.role == "managed":
            entry["sha256"] = sha256(new)
        if item.extend:
            entry["extend"] = item.extend
        if item.role == "json":
            entry["lists"] = kit_lists(json.loads(new))
        if item.path in AGENT_SERVERS:
            entry["servers"] = sorted(json.loads(new).get("mcpServers", {}))
        if not target.exists():
            self.write(item.path, new, item.executable)
            self.report.append((item.path, msg("state_created")))
            return entry
        current = target.read_bytes()
        if item.role == "json" and current != new:
            try:
                kit, mine = json.loads(new), json.loads(current)
            except json.JSONDecodeError as error:
                raise Refusal(msg("json_broken", item.path, error)) from None
            merged = overlay_json(kit, mine, self.kept_enabled(item.path, previous.get("lists"))) if previous \
                else merge_json(mine, kit)
            for name in self.handed_over(item.path, previous, entry, mine.get("mcpServers", {}) if isinstance(mine, dict) else {}):
                merged["mcpServers"][name] = unlaunched(merged["mcpServers"][name])
            new = json_text(merged, json_indent(current)).encode("utf-8")
        if current == new:
            self.unchanged += 1
            return entry
        self.write(item.path, new, item.executable)
        self.report.append((item.path, msg("state_updated")))
        return entry

    def handed_over(self, path: str, previous: dict, entry: dict, present: dict) -> list[str]:
        if not previous or path not in AGENT_SERVERS or not isinstance(present, dict):
            return []
        written = previous.get("servers", sorted(handed_servers()))
        names = [name for name in present if name in written and name in handed_servers() and name not in entry["servers"]
                 and isinstance(present.get(name), dict)]
        self.report += [(f"{path}: {name}", msg("state_released")) for name in names]
        return names

    def keep_servers(self, path: str, entry: dict) -> bool:
        target = self.root / path
        if path not in AGENT_SERVERS or not target.is_file():
            return False
        text = target.read_text(encoding="utf-8")
        if entry.get("role") == "block":
            span = block_of(text, *entry_markers(path, entry))
            servers = toml_servers(text[span[0]:span[1]]) if span else {}
            names = self.handed_over(path, entry, {"servers": []}, servers)
            if names:
                self.retire(path, entry)
                self.report[-1] = (path, msg("state_updated"))
                rest = target.read_text(encoding="utf-8").rstrip("\n") if target.is_file() else ""
                tables = "\n".join(toml_table(name, unlaunched(servers[name])) for name in names)
                if not self.dry_run:
                    target.write_text((rest + "\n\n" if rest else "") + tables, encoding="utf-8", newline="\n")
            return bool(names)
        try:
            data = json.loads(text)
            servers = data.get("mcpServers", {})
        except (ValueError, AttributeError):
            return False
        names = self.handed_over(path, entry, {"servers": []}, servers)
        if names and not self.dry_run:
            written = set(entry.get("servers", ["lsp"]))
            data["mcpServers"] = {name: unlaunched(server) if name in names else server
                                  for name, server in servers.items() if name in names or name not in written}
            target.write_text(json_text(data, json_indent(text.encode("utf-8"))), encoding="utf-8", newline="\n")
        return bool(names)

    def kept_enabled(self, path: str, lists: dict | None) -> dict | None:
        if path != CLAUDE_SETTINGS or not lists:
            return lists
        try:
            servers = json.loads((self.root / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers", {})
        except (OSError, ValueError, AttributeError):
            return lists
        return {**lists, "/enabledMcpjsonServers": [name for name in lists.get("/enabledMcpjsonServers", [])
                                                   if not (name in handed_servers() and name in servers)]}

    def seed(self, item: Item, previous: dict) -> dict:
        target = self.root / item.path
        template = item.content.decode("utf-8", "replace")
        content = seeded(item.path, template).encode("utf-8") if markers(item.path, PROJECT_BLOCK)[0] in template \
            else item.content
        entry = {"role": "seed", "module": item.module, "edition": sha256(content)}
        if item.path in LEGACY_LINES and target.is_file():
            text = target.read_bytes().decode("utf-8", "surrogateescape")
            newer = relinked(item.path, text, self.present)
            if newer != text:
                self.write(item.path, newer.encode("utf-8", "surrogateescape"), item.executable)
                self.report.append((item.path, msg("state_seed_relinked")))
        fresh = refreshed(item.path, target.read_text(encoding="utf-8", errors="replace"), template) \
            if item.path in LEGACY_PREAMBLES and target.is_file() else None
        if fresh is not None:
            self.write(item.path, fresh.encode("utf-8"), item.executable)
            self.report.append((item.path, msg("state_seed_entry")))
            if previous:
                return entry
        if target.exists() and not previous and unwired(item.path, target.read_text(encoding="utf-8", errors="replace")):
            text = converted(item.path, target.read_text(encoding="utf-8"), template)
            self.write(item.path, text.encode("utf-8"), item.executable)
            self.report.append((item.path, msg("state_seed_wired")))
        elif target.exists() and item.path in self.placed and not previous:
            self.write(item.path, content, item.executable)
            self.report.append((item.path, msg("state_seed_adopted")))
        elif target.exists() and previous.get("edition") not in (None, entry["edition"]):
            self.notes.append((item.path, msg("state_seed_newer")))
        elif target.exists():
            if previous:
                self.unchanged += 1
            else:
                self.notes.append((item.path, msg("state_seed_kept")))
        elif previous:
            self.notes.append((item.path, msg("state_seed_removed")))
            entry = {key: value for key, value in {**entry, "edition": previous.get("edition")}.items() if value}
        else:
            self.write(item.path, content, item.executable)
            self.report.append((item.path, msg("state_created")))
        return entry

    def block(self, item: Item, previous: dict) -> dict:
        target = self.root / item.path
        text = item.content.decode("utf-8")
        begin, end = markers(item.path, item.block)
        span = block_of(text, begin, end)
        if span is None:
            raise Refusal(msg("block_markers_missing", item.path, begin))
        new_block = text[span[0]:span[1]]
        entry = {"role": "block", "block": item.block, "module": item.module, "sha256": sha256(new_block.encode("utf-8"))}
        if item.path in AGENT_SERVERS:
            entry["servers"] = sorted(toml_servers(new_block))
        if item.extend:
            entry["extend"] = item.extend
        if previous.get("created"):
            entry["created"] = True
        if not target.exists():
            self.write(item.path, compose(item.path, text, text, item.block).encode("utf-8"), item.executable)
            self.report.append((item.path, msg("state_created")))
            return {**entry, "created": True}
        current = original = target.read_text(encoding="utf-8")
        found = block_of(current, begin, end)
        clashes = server_clashes(current, new_block) if found is None and AGENT_SERVERS.get(item.path) == "codex" else []
        if clashes:
            named = ", ".join(msg("state_server_same", name) if not other else msg("state_server_second", name, other)
                              for name, other in clashes)
            raise Refusal(msg("apply_servers_clash", item.path, named))
        if found is not None and item.path in AGENT_SERVERS:
            servers = toml_servers(current[found[0]:found[1]])
            tables = [toml_table(name, unlaunched(servers[name])) for name in self.handed_over(item.path, previous, entry, servers)]
            current = current.rstrip("\n") + "\n\n" + "\n".join(tables) if tables else current
        if item.path == VALE_INI:
            current = without_retired_rules(current)
        joined = compose(item.path, current, text, item.block)
        if item.path.endswith(".toml"):
            try:
                tomllib.loads(joined)
            except tomllib.TOMLDecodeError as error:
                raise Refusal(msg("block_toml_clash", item.path, error)) from None
        if joined == original:
            self.unchanged += 1
            return entry
        self.write(item.path, joined.encode("utf-8"), item.executable)
        self.report.append((item.path, msg("state_block_added" if found is None else "state_updated")))
        return entry


def toml_servers(text: str) -> dict:
    try:
        servers = tomllib.loads(text).get("mcp_servers", {})
    except tomllib.TOMLDecodeError:
        return {}
    return servers if isinstance(servers, dict) else {}


def toml_table(name: str, server: dict) -> str:
    key = name if TOML_KEY.fullmatch(name) else json.dumps(name)
    return "\n".join([f"[mcp_servers.{key}]", *(f"{field} = {json.dumps(value, ensure_ascii=False)}" for field, value in server.items())]) + "\n"


VALE_INI = ".vale.ini"
RETIRED_RULE = re.compile(r"^\s*HumanizedText\.LockTerm\s*=")
SECTION = re.compile(r"^\s*\[[^\]]+\]\s*$")
INI_NOTE = re.compile(r"^\s*(?:[#;].*)?$")


def without_retired_rules(text: str) -> str:
    lines = text.splitlines(keepends=True)
    if not any(RETIRED_RULE.match(line) for line in lines):
        return text
    kept, header, emptied = [], None, []
    for line in lines:
        if SECTION.match(line):
            header = [len(kept), False, False]
            emptied.append(header)
            kept.append(line)
        elif RETIRED_RULE.match(line):
            if header is not None:
                header[1] = True
        else:
            if header is not None and not INI_NOTE.match(line):
                header[2] = True
            kept.append(line)
    dropped = {index for index, removed, keyed in emptied if removed and not keyed}
    return re.sub(r"(\r?\n){3,}", r"\1\1", "".join(line for index, line in enumerate(kept) if index not in dropped))
