from __future__ import annotations

import fnmatch
import glob
import io
import json
import os
import re
import runpy
import shlex
import subprocess
import sys
from pathlib import Path

from agent_hook import EDITS, PIPELINE_RUN, Agent, hooked, skill_call, strings, tool
from executables import bash
from manifest import installed_file, piped as conducted, root, top
from platform_messages import msg

ROOT = Path(root())
HOOKS = ROOT / ".harness" / "kit" / "hooks"
START = "session-start"
AGENT_RUN = "HARNESS_AGENT_RUN"
SETTINGS = Path(".harness", "settings.env")
ARGUED = re.compile("[efmABCdD]")
INTERPRETER = re.compile(r"(?:\S*/)?(?:python[\d.]*|node|deno|bun|perl|ruby|php|bash|sh|zsh|dash|pwsh)")
PUSH = re.compile(r"\bgit\b[^;&|\n]*\bpush\b")


def secret_read(payload: dict) -> bool:
    inputs = payload.get("tool_input")
    inputs = inputs if isinstance(inputs, dict) else payload.get("file_path")
    cwd = Path(str(payload.get("cwd") or ROOT))
    return tool(payload) not in EDITS and any(named(text, cwd) or reads(text, cwd) for text in strings(inputs))


def split(text: str) -> list[str]:
    lexer = shlex.shlex(text, posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    try:
        return list(lexer)
    except ValueError:
        return text.split()


def reads(text: str, cwd: Path) -> bool:
    script, code, end, fed = [], [], None, False
    for row in text.splitlines():
        if end is None:
            script.append(row)
            words = split(row)
            end = words[words.index("<<") + 1].lstrip("-") if "<<" in words[:-1] else None
            fed = any(INTERPRETER.fullmatch(word) for word in words)
        elif row.strip() == end:
            end = None
        elif fed:
            code.append(row)
    command: list[str] = []
    for word in [*split("\n".join(script)), ";"]:
        if word.strip(";&|()\n") or not word:
            command.append(word)
            continue
        if command[:1] == ["cd"]:
            cwd = cwd / Path(next((item for item in command[1:] if item[:1] != "-"), "~")).expanduser()
        elif any(INTERPRETER.fullmatch(item) for item in command):
            if any(reads(item, cwd) for item in command if not INTERPRETER.fullmatch(item)):
                return True
        elif any(named(item, cwd) for item in command) or searched(command, cwd):
            return True
        command = []
    return bool(code) and reads("\n".join(code), cwd)


def named(path: str, cwd: Path) -> bool:
    path = os.path.normpath(cwd / path)
    return Path(path).parts[-2:] == SETTINGS.parts and os.path.isfile(path)


def holds(folder: Path) -> bool:
    return ((folder / SETTINGS).is_file()
            or folder.name == SETTINGS.parent.name and (folder / SETTINGS.name).is_file()
            or (ROOT / SETTINGS).is_file() and (ROOT / SETTINGS).resolve().is_relative_to(folder))


def searched(command: list[str], cwd: Path) -> bool:
    if os.path.basename(command[0] if command else "") not in ("grep", "egrep", "fgrep"):
        return False
    recursive, given, roots, globs = False, False, [], {"--exclude": [], "--include": [], "--exclude-dir": []}
    words = iter(command[1:])
    for word in words:
        option, _, value = word.partition("=")
        if word in ("-e", "-f", "--regexp", "--file"):
            given = bool(next(words, ""))
        elif word in globs:
            globs[word].append(next(words, ""))
        elif option in globs:
            globs[option].append(value)
        elif word in ("--recursive", "--dereference-recursive", "--directories=recurse", "-drecurse") \
                or word == "-d" and next(words, "") == "recurse" \
                or word[:1] == "-" and word[1:2] != "-" and set("rR") & set(ARGUED.split(word[1:])[0]):
            recursive = True
        elif word[:1] != "-":
            roots.append(word)
    kept = (not any(fnmatch.fnmatch(SETTINGS.name, pattern) for pattern in globs["--exclude"])
            and not any(fnmatch.fnmatch(SETTINGS.parent.name, pattern) for pattern in globs["--exclude-dir"])
            and (not globs["--include"] or any(fnmatch.fnmatch(SETTINGS.name, pattern) for pattern in globs["--include"])))
    roots = roots if given else roots[1:]
    return recursive and kept and any(holds(Path(found).resolve()) for item in roots or ["."]
                                      for found in glob.glob(str(cwd / item)) or [cwd / item])


def pushed(payload: dict) -> bool:
    inputs = payload.get("tool_input")
    command = inputs.get("command") if isinstance(inputs, dict) else payload.get("command")
    return bool(PUSH.search(str(command or "")))


def piped(payload: dict) -> bool:
    if os.environ.get(AGENT_RUN) or payload.get("prompt") and skill_call(str(payload["prompt"])):
        return True
    if PIPELINE_RUN in json.dumps(payload.get("tool_input")):
        return True
    try:
        return conducted(top(Path(str(payload.get("cwd") or ROOT))))
    except OSError:
        return False


def loader():
    import ah
    return ah


def placed_tree() -> str:
    try:
        return json.loads(installed_file(ROOT).read_text(encoding="utf-8")).get("kit", "")
    except (OSError, ValueError, AttributeError):
        return ""


def script_of(name: str) -> "Path | None":
    return next((HOOKS / (name + suffix) for suffix in (".py", ".sh") if (HOOKS / (name + suffix)).is_file()), None)


def pinned_tree() -> str:
    try:
        return json.loads((ROOT / ".harness" / "project" / "lock.json").read_bytes().decode("utf-8"))["kit"]["tree"]
    except (OSError, ValueError, LookupError, TypeError):
        return loader().locked().get("tree")


def ready(name: str, network: bool) -> tuple[Path, bool]:
    script, tree = script_of(name), pinned_tree()
    if script is not None and not (tree and placed_tree() != tree):
        return script, False
    ah = loader()
    done = ah.utility(ah.prepared(None, network), ["install"], stdout=sys.stderr, stderr=subprocess.PIPE, text=True,
                      errors="replace")
    sys.stderr.write(done.stderr)
    said = [line for line in done.stderr.splitlines() if line.strip()]
    if done.returncode:
        sys.exit(said[-1] if said else str(done.returncode))
    return script_of(name) or sys.exit(msg("hook_unknown", name)), True


def refused(said: str, agent: Agent, rest: list[str]) -> int:
    answer, code = agent.refuse((rest[1:2] or [""])[0], said)
    if answer is None:
        print(said, file=sys.stderr)
    else:
        print(json.dumps(answer, ensure_ascii=False))
    return code


def run(script: Path, name: str, rest: list[str], given: "bytes | None", fresh: bool) -> int:
    os.environ["AGENT_PROJECT_DIR"] = ROOT.as_posix()
    if script.suffix == ".py" and fresh:
        return subprocess.run([sys.executable, str(script), *rest], input=given).returncode
    if script.suffix == ".py":
        if given is not None:
            sys.stdin = io.TextIOWrapper(io.BytesIO(given), encoding=getattr(sys.stdin, "encoding", None) or "utf-8",
                                         errors=getattr(sys.stdin, "errors", None) or "replace")
        sys.argv, sys.path[0] = [str(script), *rest], str(script.parent)
        runpy.run_path(str(script), run_name="__main__")
        return 0
    command = [bash(), str(script), *rest]
    try:
        return subprocess.run(command, cwd=ROOT, input=given).returncode
    except OSError as error:
        print(msg("hook_runner", name, error), file=sys.stderr)
        return 1


def main(args: list[str]) -> int:
    network = args[:1] == ["--fetch"]
    args = args[network:]
    if not args or not args[0].replace("-", "").isalnum():
        sys.exit(msg("hook_usage"))
    name, rest, given = args[0], args[1:], None
    agent = hooked(rest[0] if rest else "")
    if name != START:
        given = sys.stdin.buffer.read() if sys.stdin else b""
        try:
            payload = json.loads(given.decode("utf-8", "replace") or "{}")
        except ValueError:
            payload = {}
        payload = payload if isinstance(payload, dict) else {}
        if secret_read(payload):
            return refused(msg("settings_read"), agent, rest)
        if not piped(payload) and not (name == "agent-deny" and pushed(payload)):
            return 0
    try:
        script, fresh = ready(name, network)
    except (SystemExit, Exception) as error:
        reason = str(error.code) if isinstance(error, SystemExit) else (str(error) or type(error).__name__)
        if name != START:
            return refused(msg("hook_refused", reason), agent, rest)
        notice = agent.notice(msg("start_unplaced", reason))
        if notice is None:
            print(msg("start_unplaced", reason), file=sys.stderr)
        else:
            print(json.dumps(notice, ensure_ascii=False))
        return 0
    if name == START:
        os.environ.update(agent.start_env())
    return run(script, name, rest, given, fresh)
