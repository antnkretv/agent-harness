from __future__ import annotations

import functools
import hashlib
import importlib.util
import json
import os
import re
import runpy
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
_FORMAT = importlib.util.spec_from_file_location("harness_message_format", HERE / "payload" / ".harness" / "lib" / "message_format.py")
_FORMATTER = importlib.util.module_from_spec(_FORMAT)
_FORMAT.loader.exec_module(_FORMATTER)
LINE, format_message = _FORMATTER.LINE, _FORMATTER.format_message
ENTRY = re.compile(rf"^MSG_([a-z][a-z0-9_]*)='[^']*'(?:[ \t]+{_FORMATTER.MACHINE_MARK})?\n?", re.MULTILINE)

try:
    TEMPLATES = dict(LINE.findall((HERE / "messages.env").read_text(encoding="utf-8")))
except OSError:
    TEMPLATES = {}


def msg(key: str, *args: object) -> str:
    return format_message(TEMPLATES, key, *args)


def say(key: str, *args: object) -> None:
    print(msg(key, *args), flush=True)


class Refusal(Exception):
    pass


LOCK = ".harness/project/lock.json"
LOADER = ".harness/ah.py"
INSTALLED_CATALOG = ".harness/kit/state/modules.json"
INSTALLED_ABSENT = ".harness/kit/state/absent.json"
INSTALLED_FILES = ".harness/kit/state/files.json"


INSTALLER = '"$KIT/payload/.harness/hooks/python.cmd" "$KIT/ah.py"'
CATALOG = "modules.json"
MANIFEST_DEFAULTS = ".harness/lib/manifest_defaults.py"
KIT_DOCUMENTS = ("PARAMETERS.md", "INSTALL.md")
PROJECT = ".harness/project/manifest.json"
METHODOLOGY = ".harness/methodology.json"
AREA_MAP = ".harness/project/area-map.json"
SETTINGS = ".harness/settings.env"
SETTINGS_DEFAULTS = ".harness/settings.defaults.env"
SETUP = "setup"
OWN_SECTIONS = ("rules", "policies", SETUP)
SKILLS = ".agents/skills"
SOURCES = ("literal", "env", "secret")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
PLACEHOLDER = re.compile(r"\{\{([a-z][A-Za-z0-9_]*\.[A-Za-z0-9_.-]+)\}\}")
CONDITION = re.compile(r"\{\{#(if|unless) ([a-z][A-Za-z0-9_.:/=|-]*)\}\}(.*?)\{\{/\1\}\}", re.S)
LEFTOVER = re.compile(r"\{\{(?:#(?:if|unless)\b[^}]*|/(?:if|unless)|else)\}\}")
MARKDOWN_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s#]+)(#[^)\s]*)?\)")
BLOCK_MARKERS = {
    ".md": ("<!-- harness:begin {id} -->", "<!-- harness:end {id} -->"),
    ".props": ("<!-- harness:begin {id} -->", "<!-- harness:end {id} -->"),
    ".targets": ("<!-- harness:begin {id} -->", "<!-- harness:end {id} -->"),
}
HASH_MARKERS = ("# harness:begin {id}", "# harness:end {id}")
PROJECT_BLOCK = "project"
NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PROJECT_NAME = r"[A-Za-z0-9][A-Za-z0-9 ._-]*"
GIT_PREFIX = r"[a-z0-9][a-z0-9-]*"
BRANCH = r"[\w./-]+"
SERVICE_AREAS = ("docs", "agents")
POSIX_MODES = os.name == "posix"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9-]", "-", text.lower())


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(root: Path, *args: str, check: bool = True, input: str | None = None) -> str:
    try:
        done = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=root, input=input, capture_output=True,
                              text=True, encoding="utf-8")
    except OSError as error:
        raise Refusal(msg("git_missing", error)) from None
    if check and done.returncode != 0:
        raise Refusal(msg("git_failed", " ".join(args), done.stderr.strip()))
    return done.stdout.strip()


def ignored(root: Path, paths) -> list[tuple[str, str, str, str]]:
    done = subprocess.run(["git", "check-ignore", "--verbose", "--stdin", "-z"], cwd=root,
                          input="".join(path + "\0" for path in paths).encode("utf-8"), capture_output=True)
    if done.returncode not in (0, 1):
        raise Refusal(msg("verify_ignore_failed", done.stderr.decode("utf-8", "replace").strip()))
    fields = done.stdout.decode("utf-8").split("\0")
    records = [fields[start:start + 4] for start in range(0, len(fields) - 3, 4)]
    return sorted((path, pattern, source, number) for source, number, pattern, path in records
                  if not pattern.startswith("!") and Path(source).name == ".gitignore" and not Path(source).is_absolute())


def ignored_lines(root: Path, paths, roles: dict) -> list[str]:
    return [msg("verify_seed_ignored" if roles.get(path) == "seed" else "verify_ignored", path, pattern, source, number)
            for path, pattern, source, number in ignored(root, paths)]


def hidden(root: Path, paths) -> list[tuple[str, str, str, str]]:
    tracked = set(git(root, "ls-files", "-z").split("\0"))
    wanted = [path for path in paths if path not in tracked and (root / path).is_file()]
    if not wanted:
        return []
    done = subprocess.run(["git", "check-ignore", "--verbose", "--stdin", "-z"], cwd=root,
                          input="".join(path + "\0" for path in wanted).encode("utf-8"), capture_output=True)
    fields = done.stdout.decode("utf-8").split("\0")
    records = [fields[start:start + 4] for start in range(0, len(fields) - 3, 4)]
    return sorted((path, pattern, source, number) for source, number, pattern, path in records if pattern == "/" + path)


def tracks_modes(root: Path) -> bool:
    return POSIX_MODES and git(root, "config", "--bool", "core.fileMode", check=False) != "false"


def index_modes(root: Path) -> dict[str, str]:
    modes = {}
    for line in git(root, "ls-files", "-s", "-z", check=False).split("\0"):
        if "\t" in line:
            meta, path = line.split("\t", 1)
            modes[path] = meta.split(" ", 1)[0]
    return modes


def repository(target: str) -> Path:
    root = Path(target).resolve()
    if not root.is_dir():
        raise Refusal(msg("no_target", root))
    top = git(root, "rev-parse", "--show-toplevel", check=False)
    if not top:
        raise Refusal(msg("not_git", root))
    return Path(top)


@dataclass
class Item:
    path: str
    role: str
    module: str
    content: bytes
    executable: bool
    block: str = ""
    extend: str = ""
    place: str = ""

    def __post_init__(self) -> None:
        self.place = place_of(self.role, self.place)


def kit_paths():
    return payload_module("kit_paths", ".harness/lib/kit_paths.py")


def place_of(role: str, place: str = "") -> str:
    return place or ("lock" if role == "managed" else "shell")


def prefixes(path: str) -> list[str]:
    parts = path.split("/")
    return ["/".join(parts[:depth]) for depth in range(1, len(parts) + 1)]


def kit_root() -> Path:
    if (HERE / "payload").is_dir() and (HERE / "kit.json").is_file():
        return HERE
    raise Refusal(msg("no_kit", HERE))


def kit_tree(root: Path | None = None) -> str:
    root = root or kit_root()
    if (root / "tools").is_dir() or (root / ".git").exists():
        return ""
    return loader().tree_digest((path.relative_to(root).as_posix(), path.read_bytes()) for path in root.rglob("*")
                                if path.is_file() and "__pycache__" not in path.parts)


@functools.cache
def payload_module(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, kit_root() / "payload" / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DOCS_TOKEN = "{{harness.docs}}"


def docs_url(kit: dict, tracked: bool = False) -> str:
    return f"{kit['repository']}/blob/{'master' if tracked else 'v' + kit['version']}/docs/reference"


def tracked_meta(meta: dict) -> bool:
    return meta.get("role") == "seed" or place_of(meta.get("role", "managed"), meta.get("place", "")) == "shell"


def loader():
    return payload_module("ah_loader", LOADER)


def agent_links():
    return payload_module("agent_links", ".harness/lib/agent_links.py")


def load_json(path: Path, missing: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise Refusal(missing) from None
    except json.JSONDecodeError as error:
        raise Refusal(msg("json_broken", path, error)) from None
    if not isinstance(data, dict):
        raise Refusal(msg("json_broken", path, "object"))
    return data


def unpack(archive: Path, into: Path) -> None:
    with tarfile.open(archive) as tar:
        tar.extractall(into, filter="data")


def manifest_moved(root: Path, lock: dict) -> bool:
    recorded = lock.get("manifest")
    return bool(recorded) and (root / PROJECT).is_file() and git(root, "hash-object", "--", PROJECT) != recorded


def prune(root: Path, path: Path) -> None:
    for folder in path.parents:
        if folder == root or any(folder.iterdir()):
            break
        folder.rmdir()


def manifest_rewritten(root: Path, edit) -> None:
    from .documents import json_indent, json_text

    manifest = root / PROJECT
    if not manifest.is_file():
        return
    raw = manifest.read_bytes()
    project = json.loads(raw)
    if edit(project) is None:
        return
    manifest.write_text(json_text(project, json_indent(raw)), encoding="utf-8", newline="\n")


def read_lock(root: Path) -> dict:
    path = root / LOCK
    lock = load_json(path, msg("lock_broken", path)) if path.exists() else {}
    try:
        found = json.loads((root / INSTALLED_FILES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {}
    lock["files"] = found if isinstance(found, dict) else {}
    return lock


CONFIG = "config.json"
SEED_FOLDERS = ("docs/platform/delivery/", "docs/platform/operations/")
OFF, NONE, ON = "off", "none", "on"
IDENTITY = ("project.name", "project.gitConfigPrefix", "git.baseBranch", "git.releaseBranch", "git.branchConvention")
BRANCH_CONVENTIONS = ("conventional", "gitflow")
APP_FIELDS = ("path", "stack", "check", "solution", "entries", "configs", "waivers", "doc", "skill")


@functools.cache
def layer_manifest() -> dict:
    return runpy.run_path(str(HERE / "payload" / ".harness" / "lib" / "manifest.py"))


@functools.cache
def load_catalog_file() -> dict:
    return json.loads((HERE / CATALOG).read_text(encoding="utf-8"))


DOCS = load_catalog_file()["docs"]["defaults"]
STACKS_WITH_ADAPTER = tuple(load_catalog_file()["stacks"])
KNOWN_STACKS = tuple(payload_module("manifest_defaults", MANIFEST_DEFAULTS).STACKS)
DOCS_KEYS = tuple(load_catalog_file()["docs"]["paths"])


def runtime_files(root: Path) -> tuple[str, ...]:
    package = root / "installer"
    return ("ah.py", "messages.env", CATALOG, "installer/requirements.txt", *(
        path.relative_to(root).as_posix() for path in sorted(package.rglob("*.py"))
        if "__pycache__" not in path.parts))


_KIT_PATHS = kit_paths()
KIT_LINK, GITHOOKS = _KIT_PATHS.KIT_LINK, _KIT_PATHS.GITHOOKS
kit_place, kit_path, link_of = _KIT_PATHS.kit_place, _KIT_PATHS.kit_path, _KIT_PATHS.link_of
visible_path, source_of = _KIT_PATHS.visible_path, _KIT_PATHS.source_of
