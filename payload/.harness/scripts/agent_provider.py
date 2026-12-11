from __future__ import annotations
import argparse
import json
import os
import shlex
import sys
from pathlib import Path
from ci_common import REVIEW_SCHEMA, ROOT, forge, git, msg, warn
from manifest import AGENTS, catalog_module, extensions, in_ci
from agent_hook import Agent, agent
from agent_models import Session, SessionError

SCHEMA = Path(ROOT) / REVIEW_SCHEMA

def credentials(kind: str) -> tuple[str, ...]:
    spec = (catalog_module("agents").get("extensions") or {}).get(kind) or {}
    chosen = [name for setting in (spec.get("settings") or {}).values()
              for names in (setting.get("secrets") or {}).values() for name in names]
    return tuple(dict.fromkeys([*spec.get("secrets", []), *chosen, *spec.get("credentials", [])]))


KINDS = {kind: spec["provider"] for kind, spec in (catalog_module("agents").get("extensions") or {}).items()}

KINDS_TITLES = {kind: spec["title"] for kind, spec in (catalog_module("agents").get("extensions") or {}).items()}

BINARIES = {kind: spec["binary"] for kind, spec in KINDS.items()}

CREDENTIALS = {kind: credentials(kind) for kind in KINDS}

SECRETS = tuple(name for spec in (catalog_module("agents").get("extensions") or {}).values() for name in spec.get("secrets", []))


def hook_kind(agent: str) -> str:
    return next((kind for kind, spec in KINDS.items() if spec["hook"] == agent), agent)


def journaled_agents() -> set[str]:
    return {kind for kind, spec in KINDS.items() if spec["journaled"]}


def session_link() -> str:
    return forge.run_url() or next(filter(None, (agent(kind).link() for kind in extensions(AGENTS))), "")


def session_model(state: dict) -> str:
    import session_cost

    if os.environ.get("HARNESS_AGENT_RUN"):
        return session_cost.label(os.environ.get("HARNESS_AGENT_MODEL", ""), os.environ.get("HARNESS_AGENT_EFFORT", ""))
    if not state:
        return ""
    import session_log

    return session_cost.cost(session_log.transcript(state), session_log.runner(state))["SessionModel"]


def authorized(provider: str) -> bool:
    given = (os.environ.get("AGENT_SECRET") or "").strip().lower()
    if given:
        return given == "true"
    names = () if KINDS[provider]["secretOptional"] else CREDENTIALS[provider]
    return not names or any(os.environ.get(name) for name in names)


REVIEW_ENV = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TZ", "TMPDIR", "TMP", "TEMP", "TERM", "CI",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "NODE_USE_ENV_PROXY", "http_proxy", "https_proxy", "no_proxy", "all_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "GIT_SSL_CAINFO",
    "NVM_DIR", "DOTNET_ROOT",
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PATHEXT", "HOMEDRIVE", "HOMEPATH",
)

REVIEW_ENV_PREFIXES = ("LC_", "XDG_")

SESSION_MARK = {"HARNESS_AGENT_RUN": "1"}

AGENT_NAME = "harness-agent"
AGENT_EMAIL = "harness-agent@users.noreply.invalid"

IDENTITY = (
    ("user.name", ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"), AGENT_NAME),
    ("user.email", ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"), AGENT_EMAIL),
)

def read_prompt(path: str) -> str:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise SessionError(msg("agent_run_prompt_unread", path, error.strerror or error)) from error
    if not text.strip():
        raise SessionError(msg("agent_run_no_prompt", path))
    return text


def launched(args: argparse.Namespace) -> dict[str, str]:
    return {"HARNESS_AGENT_MODEL": args.model or "", "HARNESS_AGENT_EFFORT": args.effort or ""}


def environment(args: argparse.Namespace) -> dict[str, str]:
    if args.mode != "agent":
        keep = set(REVIEW_ENV) | set(CREDENTIALS[args.provider]) | set(agent(args.provider).env)
        if os.name == "nt":
            keep = {name.upper() for name in keep}
        return {**{name: value for name, value in os.environ.items()
                   if (name.upper() if os.name == "nt" else name) in keep or name.startswith(REVIEW_ENV_PREFIXES)},
                **SESSION_MARK, **launched(args)}

    drop = {name for spec in KINDS.values() for name in spec["strayCredentials"]}
    drop |= {name for kind, names in CREDENTIALS.items() if kind != args.provider for name in names}
    env = {**{name: value for name, value in os.environ.items() if name not in drop}, **SESSION_MARK, **launched(args)}
    try:
        return forge.git_env(env)
    except forge.ForgeError as error:
        warn("agent_run_no_git_env", error)
        return env


def configured(env: dict[str, str], workdir: Path, key: str) -> bool:
    try:
        return bool(git("config", key, cwd=workdir, env=env, check=False))
    except OSError:
        return False


def identity(env: dict[str, str], workdir: Path) -> None:
    for key, names, default in IDENTITY:
        if all(env.get(name) for name in names) or configured(env, workdir, key):
            continue
        for name in names:
            if not env.get(name):
                env[name] = default


def write_private(path: Path, data: dict) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(data, handle)


def deny_hook(session: Session, kind: str) -> str:
    hook = Path(session.workdir) / ".harness" / "kit" / "hooks" / "agent-deny.py"
    return shlex.join([sys.executable, str(hook), kind, session.args.disallowed_tools])


def command(session: Session, runner: Agent) -> list[str]:
    names = () if runner.provider["secretOptional"] else CREDENTIALS[runner.kind]
    if in_ci() and names and not any(session.env.get(name) for name in names):
        raise SessionError(msg("agent_run_no_auth", KINDS_TITLES[runner.kind], ", ".join(names)))
    return runner.command(session)
