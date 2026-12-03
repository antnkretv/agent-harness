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
LINE = re.compile(r"^MSG_([a-z][a-z0-9_]*)='([^']*)'", re.MULTILINE)
ENTRY = re.compile(r"^MSG_([a-z][a-z0-9_]*)='[^']*'\n?", re.MULTILINE)

try:
    TEMPLATES = dict(LINE.findall((HERE / "messages.env").read_text(encoding="utf-8")))
except OSError:
    TEMPLATES = {}


def fill(templates: dict[str, str], key: str, *args: object) -> str:
    template = templates.get(key)
    if template is None:
        return " ".join(["@" + key, *map(str, args)])
    return template % args


def msg(key: str, *args: object) -> str:
    return fill(TEMPLATES, key, *args)


def say(key: str, *args: object) -> None:
    print(msg(key, *args), flush=True)


class Refusal(Exception):
    pass


LOCK = ".harness/project/lock.json"
MOVED_LOCK = ".harness/state/lock.json"
LOADER = ".harness/ah.py"
INSTALLED_CATALOG = ".harness/state/modules.json"
INSTALLED_ABSENT = ".harness/state/absent.json"
INSTALLED_FILES = ".harness/state/files.json"


INSTALLER = '"$KIT/payload/.harness/hooks/python.cmd" "$KIT/ah.py"'
GLOSSARY_RULE_TOOL = ".harness/scripts/check/vale-lint.py"
CATALOG = "modules.json"
KIT_DOCUMENTS = ("README.md", "PARAMETERS.md")
PROJECT = ".harness/project/manifest.json"
METHODOLOGY = ".harness/methodology.json"
AREA_MAP = ".harness/project/area-map.json"
SETTINGS = ".harness/settings.env"
SETTINGS_DEFAULTS = ".harness/settings.defaults.env"
SETUP = "setup"
SETUP_PHASES = ("snapshot", "session")
OWN_SECTIONS = ("rules", SETUP)
SKILLS = ".agents/skills"
SIDES = ("backend", "frontend")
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
STACKS_WITH_ADAPTER = ("node", "dotnet")
KNOWN_STACKS = STACKS_WITH_ADAPTER + ("python", "go", "jvm", "other")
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
    done = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=root, input=input, capture_output=True, text=True, encoding="utf-8")
    if check and done.returncode != 0:
        raise Refusal(msg("git_failed", " ".join(args), done.stderr.strip()))
    return done.stdout.strip()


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


def manifest_rewritten(root: Path, edit, by: str) -> None:
    from .documents import json_indent, json_text

    manifest = root / PROJECT
    if not manifest.is_file():
        return
    raw = manifest.read_bytes()
    project = json.loads(raw)
    answered = edit(project)
    if answered is None:
        return
    text = json_text(project, json_indent(raw))
    manifest.write_text(text, encoding="utf-8", newline="\n")
    answers = root / ANSWERS
    if answers.is_file():
        from .configure import read_answers, write_answers

        state = read_answers(root)
        entries, keys = state.setdefault("answers", {}), set(state.get("manifestKeys", []))
        for key, value in answered.items():
            entries[key] = {"value": value, "by": by}
            keys.add(key)
        state["manifestKeys"] = sorted(keys)
        if state.get("manifest") == sha256(raw):
            state["manifest"] = sha256(text.encode("utf-8"))
        write_answers(root, state)


def read_lock(root: Path) -> dict:
    path = root / LOCK if (root / LOCK).exists() or not (root / MOVED_LOCK).exists() else root / MOVED_LOCK
    if not path.exists():
        return {}
    return load_json(path, msg("lock_broken", path))


def prior_files(root: Path, lock: dict) -> dict:
    if isinstance(lock.get("files"), dict) and lock["files"]:
        return lock["files"]
    try:
        found = json.loads((root / kit_path(INSTALLED_FILES)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


ANSWERS = ".harness/project/answers.json"
CONFIG = "config.json"
INSTALL = "INSTALL.md"
GUIDES = (INSTALL,)
SEED_FOLDERS = ("docs/platform/delivery/", "docs/platform/operations/")
GUIDE_TEMPLATES = "templates"
OFF, NONE, ON = "off", "none", "on"
IDENTITY = ("project.name", "project.gitConfigPrefix", "git.baseBranch", "git.releaseBranch", "git.branchConvention")
BRANCH_CONVENTIONS = ("conventional", "gitflow")
APP_FIELDS = ("path", "side", "stack", "check", "entries", "configs", "waivers", "doc", "skill")


@functools.cache
def layer_manifest() -> dict:
    return runpy.run_path(str(HERE / "payload" / ".harness" / "lib" / "manifest.py"))


def app_roles() -> tuple[str, ...]:
    return layer_manifest()["APP_ROLES"]


DOCS = {"index": "docs/README.md", "instructionRoots": [""],
        "machineTextPrefixes": [".agents/", ".claude/", ".codex/", ".cursor/", ".specify/", "specs/",
                                ".harness/hooks/", ".harness/kit/"],
        "liveDocPrefixes": ["docs/features/"], "typedPrefixes": ["docs/"],
        "generatedSegments": ["/node_modules/", "/bin/", "/obj/", "/dist/", "Migrations/"],
        "historicalPrefixes": [], "generatedPrefixes": [], "comments": {}, "checks": []}
DOCS_KEYS = ("generatedSegments", "generatedPrefixes", "machineTextPrefixes", "liveDocPrefixes", "historicalPrefixes")


def runtime_files(root: Path) -> tuple[str, ...]:
    package = root / "installer"
    return ("ah.py", "messages.env", CATALOG, "installer/requirements.txt", *(
        path.relative_to(root).as_posix() for path in sorted(package.rglob("*.py"))
        if "__pycache__" not in path.parts))


_KIT_PATHS = kit_paths()
KIT_LINK, KIT_PLACES, GITHOOKS, GITHOOKS_TASK = _KIT_PATHS.KIT_LINK, _KIT_PATHS.KIT_PLACES, _KIT_PATHS.GITHOOKS, _KIT_PATHS.GITHOOKS_TASK
kit_place, kit_path, link_of = _KIT_PATHS.kit_place, _KIT_PATHS.kit_path, _KIT_PATHS.link_of
visible_path, source_of = _KIT_PATHS.visible_path, _KIT_PATHS.source_of
