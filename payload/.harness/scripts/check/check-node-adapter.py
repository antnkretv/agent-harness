#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import ROOT, UNCHECKED, app_prefix, generated_path, get_records, harness_file, msg, tracked  # noqa: E402
from manifest import gated_roles, role_off  # noqa: E402

CONFIGS = ("eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts", "eslint.config.mts")
SOURCE = re.compile(r"\.(ts|tsx|mts|cts)$")
ERROR_LEVELS = (2, "error")


def config_of(folder: str) -> str | None:
    return next((name for name in CONFIGS if os.path.isfile(os.path.join(ROOT, folder, name))), None)


def severity(rule) -> object:
    return rule[0] if isinstance(rule, list) and rule else rule


def options(rule) -> list:
    return rule[1:] if isinstance(rule, list) else []


def covers(given, wanted) -> bool:
    if isinstance(wanted, list):
        return isinstance(given, list) and all(any(covers(item, need) for item in given) for need in wanted)
    if isinstance(wanted, dict):
        return isinstance(given, dict) and given.keys() == wanted.keys() \
            and all(covers(given[key], need) for key, need in wanted.items())
    return given == wanted


def holds(wanted, given) -> bool:
    if severity(given) not in ERROR_LEVELS:
        return False
    declared, used = options(wanted), options(given)
    return covers(used, declared) if declared else not used


def adapter_config(folder: str, config: str, sources: list[str]) -> tuple[dict | None, str]:
    app = os.path.join(ROOT, folder)
    done = subprocess.run(["node", harness_file("scripts/check/eslint-adapter.mjs"), ROOT, app, config],
                          input=json.dumps({"sources": sources}), cwd=app, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        return None, (done.stderr or done.stdout).strip()[-400:]
    return json.loads(done.stdout), ""


class Unread(Exception):
    pass


def check_app(app: dict, files: list[str]) -> list[str]:
    prefix = app_prefix(str(app["path"]))
    folder = prefix.rstrip("/") or "."
    config = config_of(folder)
    if config is None:
        return [msg("node_adapter_no_config", app["id"], folder)]
    sources = [path for path in files if path.startswith(prefix) and SOURCE.search(path)
               and "/node_modules/" not in path and not path.endswith(".d.ts") and not generated_path(path)]
    if not sources:
        return [msg("node_adapter_no_sources", app["id"])]
    found, error = adapter_config(folder, config, [path[len(prefix):] for path in sources])
    if found is None:
        raise Unread(msg("node_adapter_print_failed", app["id"], config, error))
    problems = []
    if not found["sources"]:
        return [msg("node_adapter_no_sources", app["id"])]
    problems += [msg("node_adapter_layer_empty", app["id"], prefix + folder) for folder in found["empty"]]
    for group in found["sources"]:
        source = prefix + group["file"]
        problems += [msg("node_adapter_rule_weakened", app["id"], source, name)
                     for name, rule in (group["imports"] or {}).items() if not holds(rule["wanted"], rule["given"])]
    role = next(name for name, gate in gated_roles(str(app["stack"])).items() if gate == "node-adapter")
    if not found["layers"] and not role_off(app, role):
        problems.append(msg("node_adapter_no_layers", app["id"], config, role, role))
    problems += [msg("node_adapter_rule_weakened", app["id"], probe, name)
                 for probe, rules in found["layers"].items()
                 for name, rule in rules.items() if not holds(rule["wanted"], rule["given"])]
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("node_adapter_cli"))
    parser.add_argument("--app", help=msg("gate_cli_app"))
    args = parser.parse_args()
    apps = [app for app in get_records("apps", []) if app.get("stack") == "node" and args.app in (None, app.get("id"))]
    files = tracked()
    problems, unread = [], []
    for app in apps:
        try:
            problems += check_app(app, files)
        except Unread as error:
            unread.append(str(error))
    for problem in problems + unread:
        print(f"  {problem}")
    if problems or unread:
        print(msg("node_adapter_failed", len(problems) + len(unread)))
        return 1 if problems else UNCHECKED
    return 0


if __name__ == "__main__":
    sys.exit(main())
