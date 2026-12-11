from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path

from agent_hook import Agent
from executables import executable
from platform_messages import msg

PROBE_SECONDS = 30
REVIEW_ENFORCED = ("WebFetch", "WebSearch")


def failure_text(event: dict | None) -> str:
    if not event:
        return ""
    error = event.get("error")
    message = error.get("message") if isinstance(error, dict) else event.get("message")
    return message if isinstance(message, str) else ""


def sandbox_options(home: Path) -> list[str]:
    from agent_models import SessionError

    if os.name != "nt":
        return []
    path = home / "config.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        windows = data.get("windows", {})
        selected = windows.get("sandbox", "mxc") if isinstance(windows, dict) else None
        features = data.get("features", {})
        prefer_mxc = features.get("prefer_mxc", False) if isinstance(features, dict) else None
        if selected not in ("mxc", "elevated", "unelevated") or not isinstance(prefer_mxc, bool):
            raise ValueError
    except (OSError, ValueError):
        raise SessionError(msg("agent_run_codex_sandbox_config", path)) from None
    return ["--config", "features.prefer_mxc=" + json.dumps(prefer_mxc),
            "--config", "windows.sandbox=" + json.dumps(selected)]


def probe(env: dict[str, str], workdir: Path, options: list[str]) -> None:
    from agent_models import SessionError

    command = [env["COMSPEC"], "/d", "/c", "exit", "0"] if os.name == "nt" else [shutil.which("true") or "/bin/true"]
    try:
        subprocess.run([executable("codex", path=env.get("PATH")), "sandbox", *options, "--config", 'sandbox_mode="read-only"', "--", *command],
                       cwd=workdir, env=env, check=True, timeout=PROBE_SECONDS, stdout=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as error:
        raise SessionError(msg("agent_run_codex_sandbox", error)) from error


class Codex(Agent):
    env = ("CODEX_HOME",)

    def deny(self, spec: str) -> list[str]:
        from agent_hook import tool_entries
        from permission_policy import GLOB, SHELL_META, shell_command, unenforced

        rules, skipped = [], []
        for entry in tool_entries(spec):
            command = shell_command(entry)
            try:
                words = shlex.split(command)
            except ValueError:
                words = []
            if not words or GLOB.search(command) or SHELL_META.search(command):
                skipped.append(entry)
                continue
            tokens = ", ".join(json.dumps(word, ensure_ascii=False) for word in words)
            rules.append(f'prefix_rule(pattern = [{tokens}], decision = "forbidden")')
        unenforced(self.kind, skipped)
        return rules

    def rules(self, folder: Path, spec: str) -> Callable[[], None]:
        rules = self.deny(spec)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"agent-run-{os.getpid()}.rules"
        path.write_text("\n".join(rules) + "\n", encoding="utf-8")
        return lambda: path.unlink(missing_ok=True)

    def command(self, session) -> list[str]:
        from agent_models import SessionError
        from agent_provider import SCHEMA, deny_hook
        from permission_policy import executable_denies

        args, env = session.args, session.env
        home = Path(env.get("CODEX_HOME") or Path.home() / ".codex")
        chatgpt = (home / "auth.json").is_file()
        if chatgpt:
            env.pop("CODEX_API_KEY", None)
        elif not env.get("CODEX_API_KEY"):
            raise SessionError(msg("agent_run_no_auth_codex", home))
        env["CODEX_HOME"] = str(home)

        options = sandbox_options(home)
        command = [executable("codex", path=env.get("PATH")), "exec", "--json", "--ephemeral", "--ignore-user-config", *options, "--skip-git-repo-check",
                   "--cd", str(session.workdir), "--model", args.model,
                   "--config", 'approval_policy="never"',
                   "--config", 'cli_auth_credentials_store="file"',
                   "--sandbox", "read-only" if session.readonly else "danger-full-access",
                   "--output-last-message", str(session.temp / "last-message.md"),
                   "--dangerously-bypass-hook-trust",
                   "--config", "hooks.PreToolUse=[{hooks=[{type=\"command\",command=%s}]}]" % json.dumps(deny_hook(session, self.provider["hook"]))]
        if chatgpt:
            command += ["--config", 'forced_login_method="chatgpt"']
        if args.effort:
            command += ["--config", "model_reasoning_effort=" + json.dumps(args.effort)]
        if session.review:
            command += ["--output-schema", str(SCHEMA), "--config", 'web_search="disabled"']
            probe(env, session.workdir, options)
        session.undo.append(self.rules(home / "rules", executable_denies(args.disallowed_tools, session.readonly, REVIEW_ENFORCED)))
        command.append("-")
        return command

    def outcome(self, session, log: Path, code: int):
        import session_cost
        from agent_models import Outcome
        from agent_results import events

        completed, failure = False, None
        turns = []
        for event in events(log):
            if event.get("type") == "turn.completed":
                completed = True
                turns.append(session_cost.usage(event))
            elif event.get("type") in ("turn.failed", "error"):
                failure = event
        final = session.temp / "last-message.md"
        text = final.read_text(encoding="utf-8") if final.is_file() else ""
        usage = session_cost.total(turns)
        if code == 0 and completed and failure is None and text.strip():
            return Outcome(ok=True, text=text, usage=usage)
        return Outcome(text=failure_text(failure), usage=usage)
