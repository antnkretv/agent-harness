#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import RELEASES, UNCHECKED, forge, module_paths, msg, release_branches, secrets, setting, title  # noqa: E402
from manifest import catalog_spec, ci_on, event_readers, secrets_use  # noqa: E402
from manifest_defaults import COMMITS as COMMIT_TYPES  # noqa: E402


def wanted_labels() -> dict[str, str]:
    labels = dict.fromkeys(forge.declared_labels(), msg("setup_label_description"))
    if "ci/alerts" in module_paths():
        labels[str(setting("ci/alerts", "label"))] = msg("setup_label_description")
    if {"tracker/github-issues", "tracker/gitlab-issues"} & set(module_paths()):
        labels.update({name: title("issue_type", name) for name in COMMIT_TYPES})
    return labels


def required_secrets() -> dict[str, str]:
    needed: dict[str, str] = {}
    if not ci_on():
        return needed
    paths = module_paths()
    readers = [path for path in paths if catalog_spec(path).get("readsIssues")]
    for path in paths:
        if path.startswith("agents/"):
            continue
        owner = path if path.partition("/")[0] != "tracker" else (readers or [""])[0]
        for secret in secrets(path) if owner else []:
            needed.setdefault(secret, owner)
    return needed


def ensure_labels() -> int:
    present = forge.labels()
    wanted = wanted_labels()
    failed = found = created = 0
    for label, about in sorted(wanted.items()):
        if label in present:
            found += 1
            continue
        try:
            forge.create_label(label, about)
            created += 1
        except forge.ForgeError as error:
            failed += 1
            print(msg("setup_label_failed", label, error), file=sys.stderr)
    print(msg("setup_labels_checked", found, len(wanted), created))
    return failed


def print_secrets() -> None:
    needed = required_secrets()
    if not needed:
        return
    print(msg("setup_secrets_plan"))
    for secret, owner in sorted(needed.items()):
        print(f"  - {secret} ({owner}): {secrets_use(owner) or msg('value_absent')}")
    if where := forge.secrets_where():
        print(where)


def check_secrets() -> int:
    needed = required_secrets()
    if not needed:
        return 0
    try:
        names = forge.secret_names()
    except forge.ForgeError as error:
        print(msg("setup_secrets_unread", error), file=sys.stderr)
        return 1
    scoped: dict[str, set[str]] = {}
    missing = 0
    for secret, owner in sorted(needed.items()):
        environment = str(setting(owner, "environment", "") or "")
        if environment and environment not in scoped:
            try:
                scoped[environment] = forge.secret_names(environment)
            except forge.ForgeError as error:
                print(msg("setup_secrets_unread", error), file=sys.stderr)
                return 1
        if secret in names or secret in scoped.get(environment, set()):
            continue
        missing += 1
        if environment:
            print(msg("setup_secret_missing_env", secret, environment, owner), file=sys.stderr)
        else:
            print(msg("setup_secret_missing", secret, owner), file=sys.stderr)
    print(msg("setup_secrets_checked", len(needed) - missing, len(needed)))
    return missing


def ensure_event_hook() -> int:
    if not set(event_readers()) & set(module_paths()):
        return 0
    try:
        owner = forge.ensure_event_hook()
    except forge.ForgeError as error:
        print(msg("setup_hook_failed", error), file=sys.stderr)
        print(msg("setup_hook_manual"), file=sys.stderr)
        return 1
    if owner:
        print(msg("setup_hook_owner", owner))
    return 0


DEFAULT_BRANCH_WORKFLOWS = {RELEASES: ("release-cut.yml", "release.yml"), "ci/review": ("code-review.yml",),
                            "ci/issue": ("issue.yml",), "ci/alerts": ("alerts.yml",)}


def dispatch_branch() -> int:
    workflows = [name for path, names in DEFAULT_BRANCH_WORKFLOWS.items() if path in module_paths() for name in names]
    if not workflows:
        return 0
    try:
        found = forge.dispatch_branch()
    except forge.ForgeError as error:
        print(msg("setup_unavailable", error), file=sys.stderr)
        return 1
    base = release_branches()[1]
    if found and found != base:
        print(msg("setup_dispatch_branch", found, ", ".join(workflows), base), file=sys.stderr)
        return 1
    return 0


def protect_releases() -> int:
    if RELEASES not in module_paths():
        return 0
    created, refused, narrow = forge.protect_releases()
    if created:
        print(msg("setup_releases_protected", ", ".join(created)))
    if refused:
        print(msg("setup_releases_unprotected", ", ".join(refused)), file=sys.stderr)
    for name, inside in narrow.items():
        print(msg("setup_releases_narrow", name, ", ".join(inside), name), file=sys.stderr)
        if open_branches := forge.unprotected(name[:-1]):
            print(msg("setup_releases_open", ", ".join(open_branches)), file=sys.stderr)
    return len(refused) + len(narrow)


def ensure_alerts_schedule() -> int:
    if "ci/alerts" not in module_paths():
        return 0
    try:
        owner = forge.ensure_alerts_schedule()
    except forge.ForgeError as error:
        print(msg("setup_alerts_schedule_manual", error), file=sys.stderr)
        return 1
    if owner:
        print(msg("setup_alerts_schedule", owner))
    return 0


def main() -> int:
    argparse.ArgumentParser().parse_args()
    print_secrets()
    if forge.missing():
        print(msg("setup_unavailable", forge.missing()), file=sys.stderr)
        return UNCHECKED
    try:
        failed = ensure_labels()
    except forge.ForgeError as error:
        print(msg("setup_unavailable", error), file=sys.stderr)
        return UNCHECKED if isinstance(error, forge.ForgeUnavailable) else 1
    secrets_missing = check_secrets()
    failed += ensure_event_hook()
    failed += ensure_alerts_schedule()
    failed += protect_releases()
    failed += dispatch_branch()
    try:
        problems = forge.setup_problems()
    except forge.ForgeError as error:
        problems = [msg("setup_settings_unread", error)]
    for problem in problems:
        print(problem, file=sys.stderr)
    failed += len(problems)
    steps = forge.owner_steps() if ci_on() else ""
    if steps:
        print()
        print(steps)
    if secrets_missing:
        print(msg("setup_secrets_owner"), file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
