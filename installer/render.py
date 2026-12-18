from __future__ import annotations

import datetime
import functools
import json
import os
import posixpath
import re
import runpy
import tomllib
from pathlib import Path

from .catalog import (
    docs_target,
    enabled,
    holds,
    load_catalog,
    load_methodology,
    lookup,
    manifest_defaults,
    owner,
    setting_or_default,
    shipped_bytes,
    role_off,
    wanted,
)
from .documents import block_of, json_indent, json_text, markers, merge_json, seed_bytes, shipped_values
from .links import target_of
from .resources import (
    SETTINGS,
    git,
    agent_links,
    KIT_LINK,
    document_seed,
    project_ignored,
    CONDITION,
    ENTRY,
    HASH_MARKERS,
    CATALOG,
    INSTALLED_ABSENT,
    INSTALLED_FILES,
    INSTALLED_CATALOG,
    Item,
    LEFTOVER,
    MARKDOWN_LINK,
    PLACEHOLDER,
    Refusal,
    kit_path,
    kit_root,
    sha256,
    source_of,
    visible_path,
    layer_manifest,
    msg,
    payload_module,
)


def markdown_cell(text: str) -> str:
    return text.replace("|", "\\|")


def runner_pools(project: dict) -> dict[str, str]:
    forge = next((path.partition("/")[2] for path in enabled(project) if path.startswith("git/")), None)
    if forge is None:
        return {}
    pools = setting_or_default(project, f"git/{forge}", "runners") or {}
    variables = setting_or_default(project, f"git/{forge}", "runnerVariables") or {}

    def shown(kind: str, pool) -> str:
        labels = json.dumps([pool] if isinstance(pool, str) else pool, ensure_ascii=False)
        name = variables.get(kind) if isinstance(variables, dict) else None
        return f"${{{{ fromJSON(vars.{name} || '{labels}') }}}}" if name else labels

    return {f"harness.runner.{kind}": shown(kind, pool) for kind, pool in pools.items()}


def entry_cell(app: dict) -> str:
    folder = app["path"]
    cells = [f"`{role}` `{markdown_cell(entry['command'] or entry.get('gate', ''))}`" + (f" в `{entry['cwd']}`" if entry["cwd"] != folder else "")
             for role, entry in layer_manifest()["app_entries"](app).items()]
    return ", ".join(cells) or "-"


ALL_GATES = "./.harness/hooks/python.cmd .harness/kit/scripts/check/check-all.py"


def extension_texts(paths: frozenset[str]) -> dict[str, str]:
    specs = manifest_defaults().catalog_specs(load_catalog())
    found = {f"harness.fragment.{name}": "" for spec in specs.values() for name in spec.get("fragments") or {}}
    for path, spec in specs.items():
        for name, text in (spec.get("fragments") or {}).items() if path in paths else ():
            found[f"harness.fragment.{name}"] += text
    released = [item for path, spec in specs.items() if path in paths for item in (spec.get("paths") or {}).get("release", [])]
    return {**found, "harness.releaseIgnored": "".join(f"      - '{item}'\n" for item in released)}


def computed(kit: dict, project: dict) -> dict[str, str]:
    paths = enabled(project)
    tasks = load_methodology()["tasks"]
    vale = wanted({**kit.get("absent", {}), **kit["files"]}[VALE_CONFIG], paths)
    apps = [app for app in project.get("apps", []) if isinstance(app, dict)]
    areas = [f"| `{app['path'].rstrip('/')}/` | {markdown_cell(app.get('doc') or '-')} | "
             f"{markdown_cell(app.get('skill') or '-')} | {entry_cell(app)} |" for app in apps]
    entries = [f"| `{app['path'].rstrip('/')}/` | `{ALL_GATES}` | {entry_cell(app)} |" for app in apps]
    links = ["[{0}](/{0})".format(app["doc"]) if app.get("doc") else "-" for app in apps]
    rows = [f"| `{app['path'].rstrip('/')}/` | {app.get('stack', '-')} | {link} | {entry_cell(app)} |"
            for app, link in zip(apps, links)]
    return {
        "harness.kitVersion": kit["version"],
        "harness.tasksRoot": tasks["root"],
        "harness.areasTable": "\n".join(areas),
        "harness.entryRows": "\n".join(entries),
        "harness.appRows": "\n".join(rows) or "| - | - | - | - |",
        "harness.changeTypes": "\n".join(f"- [ ] {kind}" for kind in manifest_defaults().COMMITS),
        "harness.commitTypes": ", ".join(f"`{kind}`" for kind in manifest_defaults().COMMITS),
        "harness.installDate": datetime.date.today().isoformat(),
        "harness.valeIgnore": ".vale-work/\n" if vale else "",
        "harness.agentLinks": agent_links().ignore_lines(paths),
        "harness.valeAttributes": ".vale/** text=auto eol=lf\n" if vale else "",
        "docs.platform": manifest_defaults().doc_places(project["docs"])["platform"],
        **runner_pools(project),
        **extension_texts(paths),
    }


def render(text: str, project: dict, extra: dict[str, str], where: str) -> str:
    def section(match: re.Match[str]) -> str:
        then, _, otherwise = match.group(3).partition("{{else}}")
        return then if holds(match.group(2), project) == (match.group(1) == "if") else otherwise

    text = CONDITION.sub(section, text)
    left = LEFTOVER.search(text)
    if left:
        raise Refusal(msg("render_tag_left", where, left.group(0)))

    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        found = extra.get(name, lookup(project, name))
        if found is None or isinstance(found, (dict, list)):
            raise Refusal(msg("param_missing", name, where))
        return str(found)

    return PLACEHOLDER.sub(value, text)


AGENT_SERVERS = {".mcp.json": "claude-code", ".cursor/mcp.json": "cursor", ".codex/config.toml": "codex"}
CLAUDE_SETTINGS = ".claude/settings.json"
VALE_CONFIG = ".vale.ini"
VALE_GLOSSARY = ".vale/styles/HumanizedText/Glossary.yml"
TOML_KEY = re.compile(r"[A-Za-z0-9_-]+")
LSP_BRIDGE = ".harness/utils/provisioning/scripts/lsp-mcp.mjs"
LSP_SERVER = {"script": kit_path(LSP_BRIDGE), "timeout": 300}


def agent_servers(kit: dict, project: dict, paths: frozenset[str]) -> dict[str, dict]:
    servers = {"lsp": LSP_SERVER} if wanted(kit["files"][LSP_BRIDGE], paths) else {}
    for record in setting_or_default(project, "stands/mcp-stand", "list") or []:
        servers[record["name"]] = {"url": record["url"]}
    return servers


def script_launcher(script: str) -> str:
    return ("import { execFileSync } from 'node:child_process'; import { pathToFileURL } from 'node:url'; "
            "const root = execFileSync('git', ['rev-parse', '--show-toplevel'], { encoding: 'utf8' }).trim(); "
            f"process.argv.splice(1, 0, root + '/{script}'); await import(pathToFileURL(process.argv[1]).href);")


def agent_server(agent: str, server: dict) -> dict:
    if "url" in server:
        return {"type": "http", "url": server["url"]} if agent == "claude-code" else {"url": server["url"]}
    script = server["script"]
    args = ["${workspaceFolder}/" + script] if agent == "cursor" else ["--input-type=module", "-e", script_launcher(script)]
    found = {"command": "node", "args": args}
    if "timeout" in server and agent == "claude-code":
        found["timeout"] = server["timeout"] * 1000
    if "timeout" in server and agent == "codex":
        found |= {"startup_timeout_sec": server["timeout"], "tool_timeout_sec": server["timeout"]}
    return found


def claude_servers(servers: dict[str, dict]) -> dict:
    found = {"enabledMcpjsonServers": list(servers)}
    timeouts = [server["timeout"] for server in servers.values() if "timeout" in server]
    if timeouts:
        found["env"] = {"MCP_TIMEOUT": str(max(timeouts) * 1000)}
    return found


def server_clashes(current: str, block: str) -> list[tuple[str, str]]:
    try:
        mine = tomllib.loads(current).get("mcp_servers", {})
        kit = tomllib.loads(block).get("mcp_servers", {})
    except tomllib.TOMLDecodeError:
        return []
    clashes = []
    for name, server in mine.items():
        if name in kit:
            clashes.append((name, ""))
        elif isinstance(server, dict):
            other = next((other for other, theirs in kit.items() if isinstance(theirs, dict) and same_server(server, theirs)), None)
            if other:
                clashes.append((name, other))
    return clashes


def same_server(left: dict, right: dict) -> bool:
    if left.get("url"):
        return left.get("url") == right.get("url")
    return bool(left.get("command")) and [left.get("command"), *(left.get("args") or [])] \
        == [right.get("command"), *(right.get("args") or [])]


def agent_config(path: str, text: str, servers: dict[str, dict]) -> str:
    agent = AGENT_SERVERS[path]
    if not servers:
        return ""
    if agent == "codex":
        lines = []
        for name, server in servers.items():
            key = name if TOML_KEY.fullmatch(name) else json.dumps(name)
            lines += [f"[mcp_servers.{key}]", *(f"{field} = {json.dumps(value, ensure_ascii=False)}"
                                                for field, value in agent_server(agent, server).items()), ""]
        begin, end = (marker.format(id="core") for marker in HASH_MARKERS)
        return text.rstrip("\n") + "\n\n" + "\n".join([begin, *lines]) + end + "\n"
    data = json.loads(text)
    for name, server in servers.items():
        data["mcpServers"][name] = agent_server(agent, server)
    return json_text(data)


def relink(text: str, path: str, absent: set[str]) -> str:
    def link(match: re.Match[str]) -> str:
        return match.group(1) if target_of(path, match.group(2)) in absent else match.group(0)
    return MARKDOWN_LINK.sub(link, text)


def absent_entries(kit: dict, paths: frozenset[str]) -> dict[str, dict]:
    return {path: meta for path, meta in kit["files"].items() if not wanted(meta, paths)}


def absent_paths(kit: dict, paths: frozenset[str]) -> set[str]:
    return set(absent_entries(kit, paths)) | set(kit.get("absent", []))


def ignored_seeds(kit: dict, project: dict, paths: frozenset[str], root: Path) -> dict[str, str]:
    seeds = {docs_target(path, project): path for path, meta in kit["files"].items()
             if wanted(meta, paths) and document_seed(docs_target(path, project), meta)}
    return {path: seeds[path] for path, *_ in project_ignored(root, sorted(seeds))} if seeds else {}


def off_seeds(kit: dict, project: dict) -> dict[str, str]:
    seeds = project.get("seeds") or {}
    return {docs_target(path, project): path for path, meta in kit["files"].items()
            if "optional" in meta and manifest_defaults().switched_off(seeds.get(docs_target(path, project)))}


def removed_seeds(lock: dict, root: Path) -> set[str]:
    return {path for path, entry in lock["files"].items()
            if entry.get("role") == "seed" and path.endswith(".md") and not (root / path).exists()}


@functools.cache
def payload_scripts(kit_dir: Path):
    scripts = kit_dir / "payload" / ".harness" / "scripts"
    runpy.run_path(str(scripts / "script_paths.py"))
    import text_scan
    import text_templates

    return text_scan, text_templates


def absent_only(kit_dir: Path, kit: dict, paths: frozenset[str], read) -> set[str]:
    present, absent = set(), set()
    for path, meta in kit["files"].items():
        found = read(visible_path(path), lambda: shipped_bytes(kit_dir, kit, path, meta).decode("utf-8", errors="replace"))
        (present if wanted(meta, paths) else absent).update(found)
    return absent - present


def drop_keys(text: str, keys: set[str]) -> str:
    return ENTRY.sub(lambda found: "" if found.group(1) in keys else found.group(0), text)


def drop_variables(text: str, names: set[str]) -> str:
    data = json.loads(text)
    data["variables"] = {name: entry for name, entry in data["variables"].items() if name not in names}
    return json_text(data)


def registry_pruner(kit_dir: Path, kit: dict, paths: frozenset[str]):
    text_scan, templates = payload_scripts(kit_dir)
    keys = absent_only(kit_dir, kit, paths, lambda path, text: () if os.path.basename(path) == "messages.env"
                       or path.endswith(".md") else [key for key, _ in text_scan.uses(path, text())])
    names = payload_module("template_files", ".harness/lib/template_files.py").names
    variables = absent_only(kit_dir, kit, paths, lambda path, text: names(text())
                            if path.startswith((templates.FOLDER, templates.PROMPTS)) and path.endswith(".md") else ())

    def prune(path: str, data: bytes) -> bytes:
        if keys and os.path.basename(path) == "messages.env":
            return drop_keys(data.decode("utf-8"), keys).encode("utf-8")
        if variables and path == source_of(templates.REGISTRY):
            return drop_variables(data.decode("utf-8"), variables).encode("utf-8")
        return data

    return prune


def unpruned(_path: str, data: bytes) -> bytes:
    return data


def fragment_folder(path: str) -> str:
    return path.replace("/", ".")


def plan(kit_dir: Path, kit: dict, catalog: dict, project: dict, root: Path, lock: dict) -> list[Item]:
    paths = enabled(project)
    extra = computed(kit, project)
    absent = absent_paths(kit, paths)
    unplaced = sorted(absent)
    prune = registry_pruner(kit_dir, kit, paths) if absent else unpruned
    off = off_seeds(kit, project)
    hidden = {**ignored_seeds(kit, project, paths, root), **off}
    unplaced = sorted({*unplaced, *(source for path, source in hidden.items() if path not in off), *off})
    switchable = {docs_target(path, project) for path, meta in kit["files"].items() if "optional" in meta}
    absent = {docs_target(path, project) for path in absent} | removed_seeds(lock, root) | set(hidden)
    servers = agent_servers(kit, project, paths)
    items = []
    for path, meta in sorted(kit["files"].items()):
        if not wanted(meta, paths) or docs_target(path, project) in hidden:
            continue
        data = shipped_bytes(kit_dir, kit, path, meta)
        executable = bool(meta.get("executable"))
        if meta.get("render"):
            text = render(data.decode("utf-8"), project, extra, path).rstrip("\r\n")
            data = (text + "\n" if text else "").encode("utf-8")
        relinked = path.endswith(".md") and relink(data.decode("utf-8"), path, switchable) != data.decode("utf-8")
        if path.endswith(".md") and absent:
            data = relink(data.decode("utf-8"), path, absent).encode("utf-8")
        data = prune(path, data)
        if path in AGENT_SERVERS:
            data = agent_config(path, data.decode("utf-8"), servers).encode("utf-8")
            if not data:
                continue
        fragments = [found for name in sorted(paths) if (found := kit_dir / "fragments" / fragment_folder(name) / path).is_file()]
        if meta.get("role") == "json" or fragments:
            merged = json.loads(data)
            for fragment in fragments:
                merged = merge_json(merged, json.loads(fragment.read_text(encoding="utf-8")))
            if path == CLAUDE_SETTINGS and servers:
                merged = merge_json(merged, claude_servers(servers))
            data = json_text(merged, json_indent(data)).encode("utf-8")
        for destination in destinations(path, meta, project):
            placed = source_of(destination)
            items.append(Item(placed, meta.get("role", "managed"), owner(meta), data, executable,
                              meta.get("app", "core"), meta.get("extend", ""), meta.get("place", "") if placed == destination else "", path,
                              relinked=relinked))
    items.append(Item(source_of(INSTALLED_CATALOG), "managed", "core", (kit_dir / CATALOG).read_bytes(), False))
    items.append(Item(source_of(INSTALLED_ABSENT), "managed", "core", json_text(unplaced).encode("utf-8"), False))
    items.append(Item(source_of(INSTALLED_FILES), "managed", "core", json_text(shell_state(items)).encode("utf-8"), False))
    return items


def destinations(path: str, meta: dict, project: dict) -> list[str]:
    if "app" in meta:
        return list(dict.fromkeys(manifest_defaults().app_prefix(app["path"]) + path for app in project.get("apps", [])
                                  if isinstance(app, dict) and app.get("stack") == meta["app"]))
    return [docs_target(path, project)]


def shell_state(items: list[Item]) -> dict:
    state = {}
    for item in items:
        if item.place != "shell":
            continue
        entry = {"role": item.role, "module": item.module, "source": item.source or item.path}
        if item.role == "managed":
            entry["sha256"] = sha256(item.content)
        elif item.role == "seed":
            entry["sha256"] = sha256(seed_bytes(item.path, item.content))
        elif item.role == "json":
            entry["lists"] = shipped_values(json.loads(item.content))
        elif item.role == "block":
            text = item.content.decode("utf-8")
            span = block_of(text, *markers(item.path, item.block))
            entry.update(block=item.block, sha256=sha256(text[span[0]:span[1]].encode("utf-8")) if span else "")
        if item.extend:
            entry["extend"] = item.extend
        state[item.path] = entry
    return dict(sorted(state.items()))


NODE_ADAPTER = "layerBoundaries"
LOCAL_IMPORT = re.compile(r"""(?:\bfrom|\bimport|\brequire)\s*\(?\s*["'](\.{1,2}/[^"']+)["']""")
IMPORT_SUFFIXES = ("", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", "/index.js", "/index.mjs", "/index.cjs", "/index.ts",
                   "/index.mts")


def wiring_text(root: Path, config: Path) -> tuple[str, list[str]]:
    seen, pending, texts, lost = set(), [config.resolve()], [], []
    while pending:
        current = pending.pop()
        if current in seen or not current.is_file():
            continue
        seen.add(current)
        text = current.read_text(encoding="utf-8", errors="replace")
        texts.append(text)
        for specifier in LOCAL_IMPORT.findall(text):
            base = os.path.normpath(current.parent / specifier)
            found = next((Path(base + suffix).resolve() for suffix in IMPORT_SUFFIXES if os.path.isfile(base + suffix)), None)
            if found is None and not Path(base).is_relative_to(root / KIT_LINK):
                lost.append(f"{current.relative_to(root.resolve()).as_posix()} => {specifier}")
            elif found is not None and found.is_relative_to(root.resolve()) and "node_modules" not in found.parts:
                pending.append(found)
    return "\n".join(texts), lost


def node_wiring(root: Path, path: str) -> tuple[bool, list[str]]:
    found = [wiring_text(root, config) for config in sorted((root / path).glob("eslint.config.*"))]
    return NODE_ADAPTER in "".join(text for text, _ in found), [item for _, lost in found for item in lost]


RETIRED_CHECKS = (".github/workflows/project-check.yml", ".gitlab/ci/project-check.yml")
DEPLOYS = (".github/workflows/project-deploy.yml", ".gitlab/ci/project-deploy.yml")
STYLE_BLIND = (("DiagnosticSuppressor", re.compile(r":\s*DiagnosticSuppressor\b"), ".cs"),
               ("генератор исходников", re.compile(r"\[Generator\b|:\s*I(?:Incremental|Source)Generator\b"), ".cs"),
               ("генератор исходников", re.compile(r'OutputItemType="Analyzer"|<PackageReference\s+Include="[^"]*(?:Generator|Mapperly)[^"]*"'),
                (".csproj", ".props")))


def style_blind(root: Path, folder: str) -> str:
    listed = git(root, "ls-files", "-z", "--", f"{folder}/*.cs", f"{folder}/*.csproj", f"{folder}/*.props", check=False)
    for path in sorted(filter(None, listed.split("\0"))):
        for name, pattern, suffix in STYLE_BLIND:
            if path.endswith(suffix) and pattern.search((root / path).read_text(encoding="utf-8", errors="replace")):
                return name
    return ""

def remediation(root: Path, project: dict) -> list[str]:
    lines = []
    if "git/gitlab" in enabled(project):
        payload_scripts(kit_root())
        import gitlab_workflow

        kit_file = gitlab_workflow.KIT_FILE
        lines += [msg("remediation_gitlab_workflow", path, kit_file,
                      "".join("\n      " + line for rule in rules for line in rule.splitlines()))
                  for path, rules in gitlab_workflow.missing(str(root), kit_file)]
    lines += [msg("verify_entries_unset", app.get("id"), ", ".join(unset)) for app in project.get("apps", [])
              if isinstance(app, dict) and (unset := layer_manifest()["unset_roles"](app))]
    for app in project.get("apps", []) if "stack/node" in enabled(project) else []:
        if app.get("stack") != "node":
            continue
        wired, lost = node_wiring(root, app["path"])
        lines += [msg("remediation_node_import", app["id"], item) for item in lost]
        if not wired and not role_off(app, "architecture"):
            lines.append(msg("remediation_node", app["id"], app["path"], NODE_ADAPTER))
    for app in project.get("apps", []) if "stack/dotnet" in enabled(project) else []:
        lint = app.get("entries", {}).get("lint", {})
        default = "dotnet format style " + posixpath.basename(app.get("solution") or "")
        if app.get("stack") == "dotnet" and app.get("solution") and lint.get("enabled") is not False \
                and lint.get("command", default).startswith(default) \
                and (why := style_blind(root, posixpath.dirname(app["solution"]) or ".")):
            lines.append(msg("remediation_dotnet_lint", app["id"], why))
    retired = [path for path in RETIRED_CHECKS if (root / path).is_file()]
    retired += sorted(path.relative_to(root).as_posix() for path in (root / ".harness/project/ci/check").glob("*.sh"))
    if retired:
        lines.append(msg("remediation_project_check", ", ".join(retired)))
    blind = [path for path in DEPLOYS if "release/gitflow" in enabled(project) and (root / path).is_file()
             and "prerelease" not in (root / path).read_text(encoding="utf-8", errors="replace")]
    if blind:
        lines.append(msg("remediation_prerelease", ", ".join(blind)))
    ci = [*root.glob(".github/workflows/*.y*ml"), *root.glob(".gitlab/ci/*.y*ml"), root / ".gitlab-ci.yml", root / SETTINGS]
    if os.environ.get("HARNESS_PYTHON") or any(path.is_file() and "HARNESS_PYTHON" in path.read_text(encoding="utf-8", errors="replace")
                                                for path in ci):
        lines.append(msg("remediation_harness_python"))
    return lines

