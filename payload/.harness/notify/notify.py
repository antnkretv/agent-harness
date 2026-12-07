#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

import forge  # noqa: E402
from manifest import extensions, secrets, setting  # noqa: E402
from platform_messages import msg  # noqa: E402

MODULE = "notifications"
POLICIES = ("fatal", "warn")
CHANNELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "channels")
SKIPPED = 3
NEEDED = ("NOTIFY_KIND", "NOTIFY_TITLE", "NOTIFY_BODY")


class NotifyError(RuntimeError):
    pass


def channels(kind: str) -> list[tuple[str, str]]:
    enabled = extensions(MODULE)
    routes = setting(MODULE, "events", {})
    named = routes.get(kind) if isinstance(routes, dict) else None
    if named is None:
        named = list(enabled)
    elif isinstance(named, str):
        named = [named]
    elif not isinstance(named, list):
        raise NotifyError(msg("notify_route_shape", kind, named))
    plan = []
    for name in named:
        if name not in enabled:
            raise NotifyError(msg("notify_route_off", kind, name))
        policy = setting(f"{MODULE}/{name}", "onFailure", "fatal")
        if policy not in POLICIES:
            raise NotifyError(msg("notify_unknown_policy", name, policy))
        plan.append((name, policy))
    return plan


def secret_names() -> list[str]:
    found: list[str] = []
    for name in extensions(MODULE):
        found += [secret for secret in secrets(f"{MODULE}/{name}") if secret not in found]
    return found


def deliver(name: str) -> int:
    # Свое имя модуля: channels/forge.py не перекрывает lib/forge.py при import forge.
    spec = importlib.util.spec_from_file_location(f"notify_channel_{name}", os.path.join(CHANNELS, name + ".py"))
    channel = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(channel)
    return channel.deliver()


def send() -> int:
    missing = [name for name in NEEDED if not os.environ.get(name)]
    if missing:
        print(msg("notify_need_var", missing[0]), file=sys.stderr)
        return 1
    kind = os.environ["NOTIFY_KIND"]
    plan = channels(kind)
    if not plan:
        print(msg("notify_no_channels", kind))
    failed = 0
    for name, policy in plan:
        try:
            code = deliver(name)
        except (Exception, SystemExit) as error:
            print(error, file=sys.stderr)
            code = 1
        if code == SKIPPED:
            print(msg("notify_skipped", kind, name))
        elif code:
            print(forge.annotation("error" if policy == "fatal" else "warning", msg("notify_failed", kind, name)),
                  file=sys.stderr)
            failed |= policy == "fatal"
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("notify_cli"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("secrets", help=msg("notify_cli_secrets"))
    commands.add_parser("send", help=msg("notify_cli_send"))
    args = parser.parse_args()
    if args.command == "secrets":
        for number, name in enumerate(secret_names(), 1):
            print(f"secret-{number}={name}")
        return 0
    try:
        return send()
    except NotifyError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
