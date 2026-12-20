#!/usr/bin/env python3
from __future__ import annotations

import atexit
import errno
import functools
import glob
import hashlib
from collections import deque
from datetime import datetime
import importlib
import json
import os
import posixpath
import re
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Mapping, Sequence, Set
from typing import NoReturn

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

HARNESS_BLOCK = re.compile(r"(?:#|<!--) harness:begin (\S+)(?: -->)?\n.*?harness:end \1(?: -->)?", re.S)

SCRIPTS = os.path.dirname(os.path.abspath(__file__))

import script_paths  # noqa: E402,F401
import platform_messages  # noqa: E402
from platform_messages import say, title, title_key  # noqa: E402,F401
from message_format import LINE as MESSAGE_LINE, format_message, load  # noqa: E402
from executables import bash, executable, tool_path  # noqa: E402,F401
from git_command import GitError, git, git_run  # noqa: E402,F401
from text_data import file_hash  # noqa: E402,F401
from agent_links import AGENT_DIRS, linked, make as ensure_link  # noqa: E402
from kit_paths import KIT_LINK  # noqa: E402
from forge import READY_STATUS  # noqa: E402,F401
from manifest import doc_path, extension_paths, get_list, get_records, harness_file, ignored, installed_file, machine_text, methodology, module_paths, project_solutions, required, root, rule_setting, rules_by_id, secrets, setting, workflow  # noqa: E402,F401
from manifest_defaults import app_prefix  # noqa: E402,F401

ROOT = root()
UNCHECKED = 3
VENDORED = tuple(extension_paths("vendored"))


def log_tail(path: str | os.PathLike[str], limit: int = 200) -> str:
    with open(path, encoding="utf-8", errors="replace") as stream:
        return "".join(deque(stream, maxlen=limit))


def moment(value: str) -> float:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return 0.0


STEP_PROMPTS = ".harness/kit/prompts/steps"


def load_prompt(path: str | Path) -> str:
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    if not text.strip():
        raise OSError(errno.ENODATA, msg("agent_run_no_prompt"), str(path))
    return text


def step_docs(declared: dict) -> dict[str, dict]:
    return {name: {**process, "steps": [{**step, "doc": f"{STEP_PROMPTS}/{name}/{step['id']}.md"}
                                        for step in process["steps"]]}
            for name, process in declared.items()}


def processes() -> dict[str, dict]:
    return step_docs(methodology("processes"))


def __getattr__(name: str):
    if name in ("forge", "tracker"):
        return importlib.import_module(name)
    if name == "BASE_BRANCH":
        return "origin/" + required("git.settings.baseBranch")
    if name == "TASK_BASE":
        return task_base()
    raise AttributeError(name)


def task_base() -> str:
    if os.environ.get("HARNESS_BASE"):
        return os.environ["HARNESS_BASE"]
    from task_workspace import Workspace

    branch = git("branch", "--show-current", check=False)
    record = Workspace(Path(ROOT)).record(branch) if branch else None
    base = json.loads(record.read_text(encoding="utf-8")).get("base", "") if record and record.is_file() else ""
    return f"origin/{base.removeprefix('origin/')}" if base else "origin/" + required("git.settings.baseBranch")


CUT_PREFIX, HOTFIX_PREFIX, BACK_PREFIX = "release/", "hotfix/", "back-merge/"
RELEASE_BRANCH = re.compile(rf"({re.escape(CUT_PREFIX)}|{re.escape(HOTFIX_PREFIX)})(\d+\.\d+\.\d+)")
RELEASES = "release/gitflow"


GIT_LOW_SPEED = (("http.lowSpeedLimit", "1024"), ("http.lowSpeedTime", "60"))


def head_checks(head: str) -> dict:
    forge = importlib.import_module("forge")
    found = forge.commit_results(head)
    for check in forge.checks(head):
        if check.name not in found or getattr(check, "kind", "") in ("job", "check"):
            found[check.name] = check
    return found


def protected_status(name: str) -> bool:
    return name == READY_STATUS or name.startswith(methodology("tokens.statusPrefix") + "/")


def failing(checks: dict, skip) -> list:
    return [check for name, check in sorted(checks.items())
            if not skip(name) and check.state not in ("success", "neutral", "skipped", "pending")]


def checks_state(checks: dict, skip) -> str:
    if failing(checks, skip):
        return "failure"
    return "pending" if any(check.state == "pending" for name, check in checks.items() if not skip(name)) else ""


def change_env(change) -> dict[str, str]:
    return {"PR_BRANCH": change.head, "PR_BODY": change.body, "PR_NUMBER": str(change.number)}


def check_context() -> str:
    return "check" if importlib.import_module("forge").name == "github" else "harness-check"


def required_checks(names: list[str], gated: bool) -> list[str]:
    return [name for name in names if gated or name != check_context()]


def agent_context() -> str:
    return "react" if importlib.import_module("forge").name == "github" else "harness-agent"


def runs_finished(checks: dict) -> bool:
    forge = importlib.import_module("forge")
    runs = {forge.run_of(check.url) for check in checks.values()} - {""}
    return all(forge.run_finished(run) for run in runs)


def release_role(branch: str) -> str:
    found = RELEASE_BRANCH.fullmatch(branch or "")
    return ("hotfix" if found[1] == HOTFIX_PREFIX else "cut") if found else ""


def opened_releases(base: str) -> list:
    forge = importlib.import_module("forge")
    return [change for change in map(forge.change, forge.open_changes(base))
            if change is not None and release_role(change.head)]


def opened_from(branch: str):
    forge = importlib.import_module("forge")
    found = [forge.change(number) for number in forge.open_changes(branch)]
    return next((change for change in found if change is not None and change.head == branch), None)


def threads_resolved(number: int) -> bool:
    from review_evidence import human_note, signed
    from review_policy import head_of
    from text_data import marks

    forge = importlib.import_module("forge")
    threads = forge.review_threads(number)
    if threads is None or not all(thread.resolved for thread in threads):
        return False
    notes = forge.notes(number)
    asked = max((note.created for note in notes if human_note(note) and note.member), default="")
    return asked <= max((note.created for note in notes if signed(note.body) and not head_of(note.body)
                         and {data.get("template") for _, data in marks(note.body)} <= REPLIES), default="")


REPLIES = {"comment/note", "comment/thread-reply"}


def release_branches() -> tuple[str, str]:
    return required("git.settings.releaseBranch"), required("git.settings.baseBranch")


def release_flow(branch: str) -> bool:
    return branch in release_branches() or bool(release_role(branch)) or branch.startswith(BACK_PREFIX)


LOCK = ".harness/project/lock.json"
FILES_STATE = "state/files.json"


KIT_ROLES = ("managed", "json")


def kit_of(text: str) -> dict:
    try:
        found = json.loads(text or "{}").get("kit", {})
    except (ValueError, AttributeError):
        return {}
    return found if isinstance(found, dict) else {}


def lock_kit() -> dict:
    try:
        with open(os.path.join(ROOT, LOCK), encoding="utf-8") as handle:
            return kit_of(handle.read())
    except OSError:
        return {}


def shell_files() -> dict[str, dict]:
    try:
        with open(harness_file(FILES_STATE), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    entries = {path: entry for path, entry in found.items() if isinstance(entry, dict)} if isinstance(found, dict) else {}
    record = installed_record()
    for path in installed_files():
        entries.setdefault(path, {"role": "managed", "sha256": record["files"][path], "installed": True,
                                  "extend": record.get("extend", {}).get(path, "")})
    return entries


LOADER = ".harness/ah.py"
STALE_BASE_SECONDS = 6 * 3600


def pinned_kit(tree: str) -> str:
    try:
        with open(os.path.join(tree, LOCK), encoding="utf-8") as handle:
            return json.load(handle).get("kit", {}).get("tree") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def kit_stale(tree: str) -> bool:
    try:
        with open(installed_file(Path(tree)), encoding="utf-8") as handle:
            placed = json.load(handle).get("kit", "")
    except (OSError, ValueError, AttributeError):
        placed = ""
    pinned = pinned_kit(tree)
    return bool(pinned) and placed != pinned


def install_kit(tree: str) -> subprocess.CompletedProcess | None:
    loader = os.path.join(tree, LOADER)
    if not (os.path.isfile(loader) and pinned_kit(tree)):
        return None
    return subprocess.run([sys.executable, loader, "install"], cwd=tree, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)


EXCLUDE_TRIES, EXCLUDE_PAUSE, EXCLUDE_STALE = 300, 0.05, 10


def place_trusted(tree: str) -> None:
    record = installed_record()
    kit = os.path.join(ROOT, KIT_LINK)
    if not record or not os.path.isdir(kit):
        return
    target = os.path.join(tree, KIT_LINK)
    if not within(tree, target):
        raise RuntimeError(msg("trusted_kit_outside", target))
    cleared(target)
    shutil.copytree(os.path.realpath(kit), target)
    links = record.get("links", {}) if isinstance(record.get("links"), dict) else {}
    tracked = set(git("ls-files", "-z", "--", *links, cwd=tree).split("\0")) if links else set()
    placed = [KIT_LINK]
    for link, place in links.items():
        path = os.path.join(tree, link)
        if link in tracked or any(name.startswith(link + "/") for name in tracked) or not within(tree, path):
            continue
        cleared(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        ensure_link(Path(path), Path(tree, place))
        placed.append(link)
    kept = installed_file(Path(tree))
    kept.parent.mkdir(parents=True, exist_ok=True)
    with open(kept, "w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2)
    excluded(tree, [*placed, kept.relative_to(tree).as_posix()])


def excluded(tree: str, paths: list[str]) -> None:
    target = Path(tree, git("rev-parse", "--git-path", "info/exclude", cwd=tree))
    key = git("rev-parse", "--absolute-git-dir", cwd=tree)
    begin, end = f"# harness:begin {key}", f"# harness:end {key}"
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.with_name(target.name + ".lock")
    handle = exclude_lock(lock)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            text = target.read_text(encoding="utf-8") if target.is_file() else ""
            lines = text.splitlines()
            start = lines.index(begin) if begin in lines else len(lines)
            stop = lines.index(end, start) + 1 if end in lines[start:] else len(lines)
            kept = lines[start + 1:stop - (end in lines[start:])]
            fresh = "\n".join([*lines[:start], begin, *dict.fromkeys([*kept, *("/" + path for path in paths)]), end,
                               *lines[stop:]]) + "\n"
            out.write(fresh)
    except BaseException:
        lock.unlink(missing_ok=True)
        raise
    if fresh == text:
        lock.unlink(missing_ok=True)
    else:
        os.replace(lock, target)


def exclude_lock(lock: Path) -> int:
    for _ in range(EXCLUDE_TRIES):
        try:
            return os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
        except FileExistsError:
            try:
                seen = lock.stat()
                if time.time() - seen.st_mtime > EXCLUDE_STALE:
                    lock.unlink()
                    continue
            except FileNotFoundError:
                continue
            time.sleep(EXCLUDE_PAUSE)
    raise FileExistsError(str(lock))


def within(tree: str, path: str) -> bool:
    return (os.path.realpath(os.path.dirname(path)) + os.sep).startswith(os.path.realpath(tree) + os.sep)


def cleared(path: str) -> None:
    if linked(path) or os.path.isfile(path):
        os.unlink(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


@functools.lru_cache(maxsize=None)
def base_tree(base: str) -> str | None:
    if not git("cat-file", "-t", f"{base}:{LOADER}", check=False):
        return None
    prefix = "harness-base-" + hashlib.sha256(ROOT.encode("utf-8")).hexdigest()[:12] + "-"
    for stale in glob.glob(os.path.join(tempfile.gettempdir(), prefix + "*")):
        try:
            old = time.time() - os.path.getmtime(stale) > STALE_BASE_SECONDS
        except OSError:
            continue
        if old:
            shutil.rmtree(stale, ignore_errors=True)
    git("worktree", "prune", check=False)
    folder = tempfile.mkdtemp(prefix=prefix)
    tree = os.path.join(folder, "base")
    gate_git("worktree", "add", "--quiet", "--detach", tree, base, unread=msg("gate_tree_unread"))
    atexit.register(lambda: (git("worktree", "remove", "--force", tree, check=False),
                             shutil.rmtree(folder, ignore_errors=True), git("worktree", "prune", check=False)))
    done = install_kit(tree)
    if done is not None and done.returncode:
        print((done.stderr or done.stdout).strip(), file=sys.stderr)
        print(msg("gate_tree_unread"), file=sys.stderr)
        sys.exit(UNCHECKED)
    return tree


def live_base_tree(base: str) -> str | None:
    tree = base_tree(base)
    if tree is not None:
        os.utime(os.path.dirname(tree))
    return tree


def base_paths(base: str) -> list[str]:
    tree = live_base_tree(base)
    if tree is None:
        return git("ls-tree", "-r", "--name-only", base).splitlines()
    listed = (git("ls-files", "-z", cwd=tree) + "\0"
              + git("ls-files", "-z", "--others", "--ignored", "--exclude-standard", cwd=tree))
    return sorted({path for path in listed.split("\0")
                   if path and os.path.isfile(os.path.join(tree, path)) and not linked(os.path.join(tree, path))})


def unharnessed(base: str) -> bool:
    return bool(base) and not os.environ.get("CI") and base_read(base, LOCK) is None


def base_read(base: str, path: str) -> bytes | None:
    found = git_run("show", f"{base}:{path}", check=False, binary=True)
    if found.returncode == 0:
        return found.stdout
    tree = live_base_tree(base)
    if tree is None:
        return None
    full = os.path.join(tree, path)
    if not os.path.isfile(full):
        return None
    with open(full, "rb") as handle:
        return handle.read()


@functools.lru_cache(maxsize=None)
def installed_record() -> dict:
    try:
        with open(installed_file(Path(ROOT)), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) and isinstance(found.get("files"), dict) else {}


def placed_digest(tree: str) -> bytes:
    found = hashlib.sha256()
    for path in sorted(record_files(tree)):
        full = os.path.join(tree, path)
        found.update(path.encode("utf-8") + b"\0")
        if os.path.isfile(full) and not linked(full):
            with open(full, "rb") as handle:
                found.update(hashlib.sha256(handle.read()).digest())
    return found.digest()


def installed_files() -> tuple[str, ...]:
    return tuple(path for path in installed_record().get("files", {})
                 if isinstance(path, str) and os.path.isfile(os.path.join(ROOT, path)))


def kit_owned(files: Mapping[str, dict] | None = None) -> set[str]:
    return {path for path, entry in (shell_files() if files is None else files).items() if entry.get("role") in KIT_ROLES}


def foreign(path: str, owned: Set[str]) -> bool:
    return ignored(path) or kit_record(path) or path.startswith(VENDORED) or path in owned


def authored_files(fork: str, cwd: str | os.PathLike[str] = ROOT) -> list[str]:
    owned = kit_owned()
    changed = git_run("diff", "--name-only", "-M", "-z", fork, cwd=str(cwd)).stdout.split("\0")
    return [path for path in changed if path and not foreign(path, owned)]


def block_lines(text: str) -> set[int]:
    return {number for found in HARNESS_BLOCK.finditer(text)
            for number in range(text.count("\n", 0, found.start()) + 1, text.count("\n", 0, found.end()) + 2)}


def release_change(branch: str, base: str) -> bool:
    main = required("git.settings.releaseBranch")
    target = base.removeprefix("origin/")
    return bool(branch and (branch == main or (target == main and release_role(branch))))


def change_body() -> str:
    number = os.environ.get("PR_NUMBER", "").strip()
    if number.isdecimal():
        return importlib.import_module("forge").change_body(int(number))
    body = os.environ.get("PR_BODY", "")
    return importlib.import_module("forge").readable(body) if body else body


MACHINE_TEXT_PREFIXES = tuple(machine_text())

LIVE_DOC_PREFIXES = (doc_path("features") + "/",)
DOCS_DIR = posixpath.join(posixpath.dirname(doc_path("index")), "")
MACHINE_TEXT_SEGMENTS = tuple(f"/{folder}" for folder in AGENT_DIRS)

DATED_NAME = re.compile(r"(?:^|-)\d{4}-\d{2}(?:-\d{2})?(?:-.*)?\.md$")
TEST_PATH = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$")
DOTNET_SCENARIO = re.compile(
    r"^\s*\[\s*(?:(?:Fact|InlineData|MemberData)\b|"
    r"(?:(?:global::)?NUnit\.Framework\.)?(?:Test|TestCase|TestCaseSource)"
    r"(?:Attribute)?(?=\s*(?:\(|\])))", re.M
)
NODE_SCENARIO = re.compile(r"^\s*(?:it|test)\s*(?:\.\s*each\s*(?:\(|`)|\()", re.M)
PYTHON_TEST_PATH = re.compile(r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$")
PYTHON_SCENARIO = re.compile(r"^\s*(?:async\s+)?def\s+test\w*\s*\(", re.M)


def scenario_pattern(path: str) -> re.Pattern | None:
    if path.endswith(".cs"):
        return DOTNET_SCENARIO
    if PYTHON_TEST_PATH.search(path):
        return PYTHON_SCENARIO
    return NODE_SCENARIO if TEST_PATH.search(path) else None


def test_file(path: str, text: str) -> bool:
    pattern = scenario_pattern(path)
    return bool(pattern and (pattern is not DOTNET_SCENARIO or pattern.search(text)))

SKILL_DIRS = (".agents/skills/", *(f"{folder}skills/" for folder in AGENT_DIRS))


def unchecked(reason: object, unread: str) -> NoReturn:
    print(reason, file=sys.stderr)
    print(unread, file=sys.stderr)
    sys.exit(UNCHECKED)


def run_strict(*args: str, unread: str, cwd: str = ROOT) -> str:
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        unchecked(f"{' '.join(args)}: {done.stderr.strip() or msg('exit_code', done.returncode)}", unread)
    return done.stdout


def gate_git(*args: str, unread: str, env: Mapping[str, str] | None = None) -> str:
    try:
        return git_run(*args, env=env).stdout
    except GitError as error:
        unchecked(error, unread)


def reported(findings: Sequence[object]) -> int:
    return 1 if findings else 0


def provisioning(tool: str) -> str:
    return f".harness/kit/utils/provisioning/scripts/ensure-{tool}.sh"


def installed_program(tool: str) -> str | None:
    return shutil.which(tool, path=tool_path())


@functools.cache
def program(tool: str) -> str | None:
    found = installed_program(tool)
    if not found:
        subprocess.run([bash(), provisioning(tool)], cwd=ROOT, stdout=subprocess.DEVNULL, check=False)
        found = installed_program(tool)
    return found


def kit_record(path: str) -> bool:
    return path == LOCK


def kit_layer(path: str) -> bool:
    return path.startswith(KIT_LINK + "/")


@functools.cache
def template_folder(folder: str) -> bool:
    if folder in ("", "."):
        return False
    return Path(ROOT, folder, ".template.config", "template.json").is_file() or template_folder(os.path.dirname(folder))


def template_content(path: str) -> bool:
    return template_folder(os.path.dirname(path))


def listed() -> list[str]:
    found = gate_git("ls-files", "-z", "--cached", "--others", "--exclude-standard",
                     unread=msg("gate_tree_unread")).split("\0")
    placed = (path for path in shell_files() if os.path.isfile(os.path.join(ROOT, path)))
    return sorted({path for path in (*found, *installed_files(), *placed) if path})


def tracked() -> list[str]:
    return [path for path in listed() if not kit_record(path)]


def base_ref(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", check=False)
    if upstream:
        return upstream
    base = task_base()
    return base if git("rev-parse", "--verify", "--quiet", base, check=False) else None


def worktree_diff(base: str, *options: str) -> tuple[str, str]:
    unread = msg("all_no_diff", base)
    fork = gate_git("merge-base", base, "HEAD", unread=unread).strip()
    index = gate_git("rev-parse", "--path-format=absolute", "--git-path", "index", unread=unread).strip()
    with tempfile.TemporaryDirectory() as folder:
        staged = os.path.join(folder, "index")
        if os.path.isfile(index):
            shutil.copyfile(index, staged)
        env = {**os.environ, "GIT_INDEX_FILE": staged}
        gate_git("add", "--intent-to-add", "--", ".", unread=unread, env=env)
        return fork, gate_git("diff", *options, fork, unread=unread, env=env)


def changed_since(base: str) -> list[str]:
    fork, listed = worktree_diff(base, "--name-only", "-z")
    return with_kit(sorted(path for path in listed.split("\0") if path), fork)


def with_kit(paths: list[str], base: str) -> list[str]:
    placed = installed_files()
    extra = []
    if LOCK in paths:
        before = record_files(base_tree(base)) if base_tree(base) else {}
        now = installed_record().get("files", {})
        extra = [path for path in placed if before and now.get(path) != before.get(path)]
    return paths + [path for path in dict.fromkeys(extra) if path not in paths]


def record_files(tree: str) -> dict:
    try:
        with open(installed_file(Path(tree)), encoding="utf-8") as handle:
            found = json.load(handle).get("files", {})
    except (OSError, ValueError, AttributeError):
        return {}
    return found if isinstance(found, dict) else {}


def skill_path(path: str) -> bool:
    return path.startswith(SKILL_DIRS)


def machine_text(path: str) -> bool:
    if any(path.startswith(prefix) for prefix in MACHINE_TEXT_PREFIXES):
        return True
    return any(segment in path for segment in MACHINE_TEXT_SEGMENTS)


def dated(path: str) -> bool:
    return bool(DATED_NAME.search(posixpath.basename(path)))


CODE_SPAN = re.compile(r"(`[^`\n]*`)")
MD_LINK_TEXT = re.compile(r"\[([^\]]*)\]\([^)]*\)")
MD_STARS = re.compile(r"\*+")
MD_UNDERSCORES = re.compile(r"_+")


def unemphasized(text: str) -> str:
    plain = MD_STARS.sub("", text)

    def marker(match: re.Match) -> str:
        start, end = match.span()
        inside = 0 < start and end < len(plain) and plain[start - 1].isalnum() and plain[end].isalnum()
        return match.group(0) if inside else ""

    return MD_UNDERSCORES.sub(marker, plain)


def heading_anchor(heading: str) -> str:
    parts = CODE_SPAN.split(MD_LINK_TEXT.sub(r"\1", heading))
    text = "".join(part.strip("`") if part.startswith("`") else unemphasized(part) for part in parts)
    slug = re.sub(r"[^\w\- ]", "", text.strip().lower(), flags=re.UNICODE).replace(" ", "-")
    return re.sub("-{2,}", "-", slug) if importlib.import_module("forge").name == "gitlab" else slug


def workflow_files() -> list[str]:
    patterns = importlib.import_module("forge").ci_files()
    return sorted({path for pattern in patterns for path in glob.glob(os.path.join(ROOT, pattern))})


REGISTRIES = [os.path.join(SCRIPTS, "messages.env"), *sorted(glob.glob(os.path.join(SCRIPTS, "*", "messages.env")))]
TEMPLATES = {**platform_messages.TEMPLATES, **{key: value for path in REGISTRIES for key, value in load(path).items()},
             **platform_messages.PROJECT_TEMPLATES}
msg = functools.partial(format_message, TEMPLATES)


GLOSSARY = ".agents/rules/text-glossary.md"
GLOSSARY_CELL = re.compile(r"(?<!\\)\|")
GLOSSARY_PATTERN = re.compile(r"`([^`]+)`")


def glossary_patterns(text: str) -> list[tuple[int, str, str]]:
    columns = None
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.startswith("|"):
            columns = None
            continue
        cells = [cell.strip().replace("\\|", "|") for cell in GLOSSARY_CELL.split(line.strip())[1:-1]]
        if columns is None:
            names = (msg("glossary_term_column"), msg("glossary_check_column"))
            columns = tuple(cells.index(name) for name in names) if all(name in cells for name in names) else ()
        elif columns and max(columns) < len(cells):
            term, check = columns
            found += [(number, pattern, cells[term]) for pattern in GLOSSARY_PATTERN.findall(cells[check])]
    return found


def json_strings(node, prefix=""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from json_strings(value, f"{prefix}.{key}" if prefix else key)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from json_strings(value, f"{prefix}[{index}]")
    elif isinstance(node, str):
        yield prefix, node


def annotation(level: str, key: str, *args: object) -> str:
    return importlib.import_module("forge").annotation(level, msg(key, *args))


def warn(key: str, *args: object) -> None:
    print(annotation("warning", key, *args))


def fail(key: str, *args: object) -> NoReturn:
    print(annotation("error", key, *args))
    sys.exit(1)


AGENT_RUN = os.path.join(SCRIPTS, "agent", "agent-run.py")
SCRIPT_TREE = ".harness/kit/scripts/"
REVIEW_SCHEMA = SCRIPT_TREE + "review/review.schema.json"


def named_scripts(paths: Iterable[str], name: str) -> list[str]:
    return [path for path in paths if path.startswith(SCRIPT_TREE) and posixpath.basename(path) == name]


def agent_run_command(provider: str, mode: str, model: str, effort: str, prompt_file: str, log: str, *,
                      workdir: str | None = None, add_dirs: Sequence[str] = (), allowed: str = "",
                      disallowed: str = "", minutes: float = 0, inputs: str = "",
                      detached: bool = False, purpose: str = "") -> list[str]:
    command = [sys.executable, AGENT_RUN, "--provider", provider, "--mode", mode, "--model", model,
               "--prompt-file", prompt_file, "--log", log]
    for flag, value in (("--effort", effort), ("--workdir", workdir), ("--allowed-tools", allowed),
                        ("--disallowed-tools", disallowed), ("--inputs", inputs), ("--review-purpose", purpose)):
        if value:
            command += [flag, value]
    if detached:
        command.append("--detached")
    for folder in add_dirs:
        command += ["--add-dir", folder]
    if minutes:
        command += ["--timeout-minutes", str(minutes)]
    return command


def has_ref(ref: str) -> bool:
    return git_run("rev-parse", "--verify", "--quiet", ref, check=False).returncode == 0
