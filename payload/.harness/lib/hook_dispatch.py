from __future__ import annotations

from fnmatch import fnmatchcase
from functools import lru_cache
import importlib.util
import io
import json
import os
import re
import runpy
import subprocess
import sys
from pathlib import Path

from agent_hook import EDITS, PIPELINE_RUN, skill_call, tool
from executables import bash
from manifest import git_dir, root, session_file
from platform_messages import msg

ROOT = Path(root())
HOOKS = ROOT / ".harness" / "kit" / "hooks"
START = "session-start"
AGENT_RUN = "HARNESS_AGENT_RUN"
SETTINGS = re.compile(r"settings\.env(?!\w)", re.I)
SETTINGS_FILE = "settings.env"
HARNESS_CHILD = re.compile(r"(?:^|/)\.harness/+([^/]*)$", re.I)
KIT_CALL = re.compile(r"(?:\S*/)?(?:\.harness/hooks/python\.cmd|py(?:thon3?)?(?:\.exe)?)\s+(?:-\S+\s+)*(?:\./)?"
                      r"\.harness/(?:ah\.py|kit/(?!\S*\.\.)\S+\.(?:py|sh))(?:\s[^;&|<>`$()\n\r]*)?", re.I)
PUSH = re.compile(r"\bgit\b[^;&|\n]*\bpush\b")


def strings(value: object) -> list[str]:
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [text for item in value for text in strings(item)]
    return [value] if isinstance(value, str) else []


def settings_named(text: str) -> bool:
    text = re.sub(r"\s*\+\s*|[\"'`^]", "", text.replace("\\", "/"))
    if SETTINGS.search(text):
        return True
    for word in re.split(r"[\s;|&<>(),=]+", text):
        name = word.rpartition("/")[2].lower()
        child = HARNESS_CHILD.search(word)
        if child and re.search(r"[{$%]", child.group(1)):
            return True
        if re.search(r"[*?\[]", name) and fnmatchcase(SETTINGS_FILE, name) \
                and (child or re.sub(r"[*?.\[\]]", "", name)):
            return True
    return False


def secret_read(payload: dict) -> bool:
    inputs = payload.get("tool_input")
    inputs = inputs if isinstance(inputs, dict) else {"file_path": payload.get("file_path")}
    if tool(payload) in EDITS:
        return False
    command = inputs.get("command")
    if isinstance(command, str) and KIT_CALL.fullmatch(command.strip().replace("\\", "/")):
        inputs = {key: value for key, value in inputs.items() if key != "command"}
    return any(settings_named(text) for text in strings(inputs))


def pushed(payload: dict) -> bool:
    inputs = payload.get("tool_input")
    command = inputs.get("command") if isinstance(inputs, dict) else payload.get("command")
    return bool(PUSH.search(str(command or "")))


def piped(payload: dict) -> bool:
    if os.environ.get(AGENT_RUN) or payload.get("prompt") and skill_call(str(payload["prompt"])):
        return True
    if PIPELINE_RUN in json.dumps(payload.get("tool_input")):
        return True
    session = str(payload.get("session_id") or payload.get("conversation_id") or "")
    try:
        return bool(session) and session_file(ROOT, session).is_file()
    except OSError:
        return False


@lru_cache(maxsize=None)
def loader():
    spec = importlib.util.spec_from_file_location("harness_loader", ROOT / ".harness" / "ah.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def placed_tree() -> str:
    try:
        return json.loads((git_dir(ROOT) / "harness" / "installed.json").read_text(encoding="utf-8")).get("kit", "")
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


def refused(said: str, name: str, rest: list[str]) -> int:
    if name == "cursor-relay" or rest[:1] == ["cursor"]:
        answer = {"continue": False, "user_message": said} if rest[1:2] == ["prompt"] else \
            {"permission": "deny", "user_message": said, "agent_message": said}
        print(json.dumps(answer, ensure_ascii=False))
        return 0
    print(said, file=sys.stderr)
    return 0 if "stop" in rest else 2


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
    if name != START:
        given = sys.stdin.buffer.read() if sys.stdin else b""
        try:
            payload = json.loads(given.decode("utf-8", "replace") or "{}")
        except ValueError:
            payload = {}
        payload = payload if isinstance(payload, dict) else {}
        if secret_read(payload):
            return refused(msg("settings_read"), name, rest)
        if not piped(payload) and not (name == "agent-deny" and pushed(payload)):
            return 0
    try:
        script, fresh = ready(name, network)
    except (SystemExit, Exception) as error:
        reason = str(error.code) if isinstance(error, SystemExit) else msg("hook_error", str(error) or type(error).__name__)
        if name != START:
            return refused(msg("hook_refused", reason), name, rest)
        if rest[:1] == ["claude"]:
            print(json.dumps({"systemMessage": msg("start_unplaced", reason)}, ensure_ascii=False))
        else:
            print(msg("start_unplaced", reason), file=sys.stderr)
        return 0
    return run(script, name, rest, given, fresh)
