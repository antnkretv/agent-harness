#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import script_paths  # noqa: E402,F401
from ci_common import app_prefix, get_records, msg  # noqa: E402

SERVICE = {
    "docs": ("docs/", "specs/", "README.md", "AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "REVIEW.md"),
    "agents": (".agents/", ".claude/", ".codex/", ".specify/", ".cursor/"),
}
SHARED = (
    ((".harness/kit/hooks/", ".harness/kit/lib/hook.sh"), ("agents",)),
    ((".github/workflows/", ".gitlab/", ".gitlab-ci.yml", ".harness/kit/githooks/"), "deploy"),
    ((".github/workflows/issue-agent.yml", ".github/workflows/code-review.yml", ".github/workflows/alert-triage.yml",
      ".gitlab/ci/events.yml", ".gitlab/ci/review.yml", ".gitlab/ci/review-round.yml", ".gitlab/ci/agent.yml"), ()),
    ((".harness/kit/utils/mcp-stand/",), ()),
    ((".harness/kit/scripts/",), ("docs", "agents")),
    ((".vale.ini", ".vale/"), ("docs",)),
    # Без templates/ здесь путь попал бы под общий префикс .harness/ и поднимал все приложения.
    ((".harness/kit/prompts/", ".harness/kit/templates/", ".harness/kit/methodology.json",
      ".harness/project/lock.json"), ("docs", "agents")),
    ((".github/pull_request_template.md", ".gitlab/merge_request_templates/", ".github/ISSUE_TEMPLATE.md",
      ".harness/issue-template.md"), ("docs",)),
    ((".harness/",), "deploy"),
)


def load_map() -> dict:
    areas = {name: {"deploy": False, "prefixes": list(prefixes)} for name, prefixes in SERVICE.items()}
    for app in get_records("apps", []):
        areas[app["id"]] = {"deploy": True, "prefixes": [app_prefix(app["path"])],
                            "uses": [app_prefix(path) for path in app.get("uses", [])]}
    return {"areas": areas, "shared": [{"prefixes": list(prefixes), "consumers": consumers} for prefixes, consumers in SHARED]}


def longest(path: str, entries: list[tuple]) -> list:
    hits = [(len(prefix), entry) for entry, prefixes in entries for prefix in prefixes if path.startswith(prefix)]
    top = max((size for size, _ in hits), default=-1)
    return [entry for size, entry in hits if size == top]


def owners(path: str, areas: dict) -> set[str]:
    users = {name for name, spec in areas.items() if any(path.startswith(prefix) for prefix in spec.get("uses", []))}
    return set(longest(path, [(name, spec["prefixes"]) for name, spec in areas.items()])) | users


def shared_hits(path: str, shared: list) -> list[dict]:
    return longest(path, [(entry, entry["prefixes"]) for entry in shared])


def expand(consumers, areas: dict, deploy: set[str]) -> set[str]:
    if consumers == "all":
        return set(areas)
    if consumers == "deploy":
        return set(deploy)
    if isinstance(consumers, str):
        raise ValueError(msg("areas_unknown_consumers", repr(consumers)))
    unknown = set(consumers) - set(areas)
    if unknown:
        raise ValueError(msg("areas_unknown_areas", sorted(unknown)))
    return set(consumers)


def deploy_areas(carte: dict) -> list[str]:
    return [name for name, spec in carte["areas"].items() if spec.get("deploy")]


def resolve(changed: list[str], carte: dict) -> tuple[set[str], list[str]]:
    areas = carte["areas"]
    deploy = set(deploy_areas(carte))
    raised: set[str] = set()
    trace: list[str] = []

    for path in changed:
        if not path:
            continue
        shared = shared_hits(path, carte["shared"])
        if shared:
            targets = set().union(*(expand(entry["consumers"], areas, deploy) for entry in shared))
            raised |= targets
            named = ", ".join(sorted(targets)) if targets else msg("areas_no_consumers")
            trace.append(msg("areas_shared_layer", path, named))
            continue
        found = owners(path, areas)
        if not found:
            raised |= set(deploy)
            trace.append(msg("areas_unmapped", path))
            continue
        raised |= found
        trace.append(msg("areas_area", path, ", ".join(sorted(found))))

    return raised, trace


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("areas_cli"))
    parser.add_argument("--file", help=msg("areas_cli_file"))
    parser.add_argument("--explain", action="store_true", help=msg("areas_cli_explain"))
    args = parser.parse_args()

    source = open(args.file, encoding="utf-8") if args.file else sys.stdin
    changed = [line.strip() for line in source if line.strip()]
    if args.file:
        source.close()

    carte = load_map()
    raised, trace = resolve(changed, carte)

    if args.explain:
        for line in trace:
            print(line, file=sys.stderr)

    for name in carte["areas"]:
        print(f"{name}={'true' if name in raised else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
