#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import script_paths  # noqa: E402,F401
import text_templates  # noqa: E402
from areas import deploy_areas, load_map, resolve  # noqa: E402
from ci_common import (BACK_PREFIX, BASE_BRANCH, CUT_PREFIX, HOTFIX_PREFIX, LOADER, RELEASE_BRANCH, RELEASES,  # noqa: E402
                       GitError, annotation, fail, forge, git, git_run, msg, opened_from, opened_releases, release_branches,
                       release_flow, release_role, setting, tracker, unchecked)

PREFIX = "v"
FEAT = re.compile(r"^feat(\([^)]*\))?!?:\s")
LISTED_ISSUES = 20
DEPLOY_JOB, TAG_JOB = "harness-release-deploy", "harness-release-tag"
NUMBER = re.compile(r"\d+\.\d+\.\d+")
PROBE = "harness-version-probe"
JOB_STATUS = {"failed": "failure", "canceled": "cancelled"}
MERGED = re.compile(r"Merge (?:pull request #\d+ from [^/\s]+/|branch ')([^'\s]+)")


def versions(prefix: str, *extra: str) -> list[tuple[tuple[int, int, int], str]]:
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)\.(\d+)\.(\d+)$")
    found = []
    for tag in git("tag", "--list", f"{prefix}*", *extra).splitlines():
        match = pattern.match(tag.strip())
        if match:
            found.append(((int(match[1]), int(match[2]), int(match[3])), tag.strip()))
    return sorted(found)


def tagged(prefix: str = PREFIX) -> set[str]:
    return {name for _, name in versions(prefix)}


def version_file() -> tuple[str, str]:
    return str(setting(RELEASES, "versionFile", "") or ""), str(setting(RELEASES, "versionField", "") or "")


def field_of(node, field: str):
    for key in field.split("."):
        node = node[key]
    return node


def version_span(text: str, path: str, field: str) -> tuple[int, int]:
    try:
        if not path.endswith(".json"):
            found = re.search(field, text, re.MULTILINE)
            if found and found.lastindex and found.group(1) is not None:
                return found.span(1)
        else:
            value = field_of(json.loads(text), field)
            pattern = rf'"{re.escape(field.rsplit(".", 1)[-1])}"\s*:\s*"({re.escape(str(value))})"'
            for found in re.finditer(pattern, text):
                if field_of(json.loads(text[:found.start(1)] + PROBE + text[found.end(1):]), field) == PROBE:
                    return found.span(1)
    except (ValueError, KeyError, TypeError, IndexError, re.error):
        pass
    fail("release_version_unread", path, field)


def version_slot(sha: str) -> tuple[str, str, int, int] | None:
    path, field = version_file()
    if not path:
        return None
    done = git_run("show", f"{sha}:{path}", check=False)
    if done.returncode:
        fail("release_version_unread", path, field)
    return path, done.stdout, *version_span(done.stdout, path, field)


def file_version(sha: str) -> str:
    slot = version_slot(sha)
    return slot[1][slot[2]:slot[3]] if slot else ""


def merged_version(sha: str) -> str:
    if len(git("rev-list", "--parents", "-n", "1", sha).split()) < 3:
        return ""
    head = MERGED.match(git("log", "-1", "--format=%s", sha))
    found = RELEASE_BRANCH.fullmatch(head[1]) if head else None
    return found[2] if found else ""


def written(sha: str, number: str) -> tuple[str, str, str] | None:
    slot = version_slot(sha)
    if not slot:
        return None
    path, text, start, end = slot
    return path, text[:start] + number + text[end:], msg("release_version_commit", PREFIX + number)


def prerelease(branch: str, sha: str, prefix: str) -> dict[str, str]:
    number = RELEASE_BRANCH.fullmatch(branch)[2]
    if prefix + number in tagged(prefix):
        fail("release_version_taken", prefix + number)
    pattern = re.compile(rf"{re.escape(prefix + number)}-rc\.(\d+)")
    rounds = max((int(found[1]) for tag in git("tag", "--list", f"{prefix}{number}-rc.*").split()
                  if (found := pattern.fullmatch(tag))), default=0)
    own = [tag for tag in git("tag", "--points-at", sha).split() if pattern.fullmatch(tag)]
    if own:
        return {"mode": "released", "tag": own[-1], "previous": "", "sha": sha}
    known = versions(prefix)
    return {"mode": "prerelease", "tag": f"{prefix}{number}-rc.{rounds + 1}", "previous": known[-1][1] if known else "", "sha": sha}


def plan(ref: str, major: bool, version: str = "", *,
         prefix: str = PREFIX, initial: str = "", branch: str = "", pinned: bool = False) -> dict[str, str]:
    known = versions(prefix)
    if version:
        tag = prefix + version.removeprefix("v")
        if tag not in tagged(prefix):
            fail("release_no_such_tag", tag)
        found = {"mode": "rollback", "tag": tag, "previous": known[-1][1], "sha": git("rev-parse", f"{tag}^{{commit}}")}
        if not harnessed(tag):
            output_plan(dict(found), prefix=prefix)
            fail("release_rollback_unharnessed", tag)
        return found

    sha = git("rev-parse", f"{ref}^{{commit}}")
    if release_role(branch):
        return prerelease(branch, sha, prefix)
    own = versions(prefix, "--points-at", ref)
    if own and not major:
        return {"mode": "released", "tag": own[-1][1], "previous": "", "sha": sha}
    if pinned and (number := file_version(sha) or merged_version(sha)):
        if prefix + number in tagged(prefix):
            fail("release_version_taken", prefix + number)
        return {"mode": "release", "tag": prefix + number, "previous": known[-1][1] if known else "", "sha": sha}
    if not known:
        if initial:
            return {"mode": "release", "tag": prefix + initial, "previous": "", "sha": sha}
        fail("release_no_tag", prefix, prefix)

    (base_major, base_minor, base_patch), previous = known[-1]
    changes = git("log", "--no-merges", "--format=%s", f"{previous}..{ref}").splitlines()
    if not changes and not major:
        return {"mode": "released", "tag": previous, "previous": "", "sha": sha}
    if major:
        number = (base_major + 1, 0, 0)
    elif any(FEAT.match(subject) for subject in changes):
        number = (base_major, base_minor + 1, 0)
    else:
        number = (base_major, base_minor, base_patch + 1)
    return {"mode": "release", "tag": prefix + ".".join(map(str, number)), "previous": previous, "sha": sha}


def harnessed(tag: str) -> bool:
    return bool(git("cat-file", "-t", f"{tag}:{LOADER}", check=False))


def linked_issues(prs: set[int], *, closing: bool) -> set[str]:
    if not prs or not tracker.name:
        return set()
    try:
        return tracker.closing_issues(prs) if closing else tracker.linked_issues(prs, closing=False)
    except (forge.ForgeError, tracker.TrackerError) as error:
        print(annotation("warning", "release_issues_unread", error), file=sys.stderr)
        return set()


def merged_changes(previous: str, ref: str) -> dict[int, bool]:
    found: dict[int, bool] = {}
    for record in git("log", "--format=%P%x1f%B%x00", f"{previous}..{ref}").split("\0"):
        parents, _, message = record.lstrip("\n").partition("\x1f")
        number = forge.change_in_message(message)
        if number is not None:
            found[number] = found.get(number, False) or len(parents.split()) > 1
    return found


def flow(number: int) -> bool:
    change = forge.change(number)
    return change is not None and release_flow(change.head)


def changes(previous: str, ref: str) -> set[int]:
    found = merged_changes(previous, ref)
    try:
        return {number for number, merge in found.items() if not (merge and flow(number))}
    except forge.ForgeError as error:
        print(annotation("warning", "release_changes_unread", error), file=sys.stderr)
        return set(found)


def contents(previous: str, ref: str) -> tuple[list[int], list[str], list[str]]:
    prs = changes(previous, ref)
    closing = linked_issues(prs, closing=True)
    pending = linked_issues(prs, closing=False) - closing
    return sorted(prs), sorted(closing, key=natural), sorted(pending, key=natural)


def natural(key: str) -> list:
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", key)]


def changed_areas(previous: str, ref: str) -> list[str]:
    carte = load_map()
    raised, _ = resolve(git("diff", "--name-only", "-z", previous, ref).split("\0"), carte)
    return [name for name in deploy_areas(carte) if name in raised]


def issue_links(issues: list[int]) -> str:
    shown = [f"[{tracker.issue_ref(i)}]({tracker.issue_url(i)})" for i in issues[:LISTED_ISSUES]]
    text = ", ".join(shown) if shown else msg("value_absent")
    if len(issues) > LISTED_ISSUES:
        text += " " + msg("release_more", len(issues) - LISTED_ISSUES)
    return text


def title(rollback: bool, success: bool, tag: str) -> str:
    if rollback and success:
        return msg("release_notify_title_rollback", tag)
    if rollback:
        return msg("release_notify_title_rollback_failure", tag)
    if success:
        return msg("release_notify_title_success", tag)
    return msg("release_notify_title_failure", tag)


def output_plan(result: dict[str, str], *, prefix: str = PREFIX, artifact_suffix: str = "") -> None:
    result["version"] = result["tag"].removeprefix(prefix)
    result["artifact"] = result["sha"] + artifact_suffix
    if result["mode"] == "released":
        print(annotation("notice", "release_already", result["tag"]), file=sys.stderr)
    for key, value in result.items():
        name = f"RELEASE_{key.upper()}"
        print(f"{name}={value}")
        if forge.in_ci():
            forge.set_output(name, value)


def command_next(args: argparse.Namespace) -> None:
    release = release_branches()[0]
    branch = args.branch or release
    if branch != release and (args.version or args.major or not release_role(branch)):
        fail("release_production_ref", release, branch)
    output_plan(plan(args.ref, args.major, args.version, branch=branch, pinned=True))


def results(args: argparse.Namespace) -> tuple[str, str]:
    deploy, tagged = (JOB_STATUS.get(value, value or "") for value in (args.deploy, args.tagged))
    if deploy and tagged:
        return deploy, tagged
    try:
        jobs = forge.run_jobs()
    except forge.ForgeError as error:
        print(annotation("warning", "release_jobs_unread", error), file=sys.stderr)
        return deploy, tagged
    return deploy or jobs.get(DEPLOY_JOB, ""), tagged or jobs.get(TAG_JOB, "")


def failed_stage(rollback: bool, deploy: str, tagged: str, build: str | None = None) -> str:
    if tagged == "failure":
        return msg("release_stage_tag")
    if deploy == "failure":
        return msg("release_stage_deploy")
    if build == "failure":
        return msg("release_stage_build")
    if not deploy and not tagged:
        return msg("release_stage_unknown")
    return "" if (deploy if rollback else tagged) == "success" else msg("release_stage_cancelled")


def link(text: str, url: str) -> str:
    return f"[{text}]({url})" if url else text


def report_text(args: argparse.Namespace, rollback: bool, failed: str, *, back_merge: bool = True) -> str:
    values = {"CompareLink": "", "ChangeCount": "", "Areas": "", "Issues": "", "PendingIssues": "",
              "FailedStage": failed, "ReleaseBranch": "", "BaseBranch": "", "CommitCount": "", "BackMergeChange": "",
              "RunLink": link(msg("release_notify_run"), forge.run_url()) if forge.run_url() else ""}
    if args.previous:
        prs, issues, pending = contents(args.previous, args.ref)
        values.update(CompareLink=link(f"{args.previous}...{args.tag}", forge.compare_url(args.previous, args.ref)),
                      ChangeCount=len(prs), Issues=issue_links(issues), PendingIssues=issue_links(pending) if pending else "",
                      Areas=", ".join(changed_areas(args.previous, args.ref)) or msg("value_absent"))
    if not failed and args.mode == "release" and back_merge and amended(args.ref):
        release, base = release_branches()
        opened = back_merge_change(args.tag)
        values.update(ReleaseBranch=release, BaseBranch=base, CommitCount=outside(args.ref),
                      BackMergeChange=link(forge.change_ref(opened.number), opened.url) if opened
                      else msg("release_notify_back_merge_missing"))
    return text_templates.render("notify/release", values)


def command_report(args: argparse.Namespace, *, preamble: tuple[str, ...] = (), back_merge: bool = True) -> None:
    rollback = args.mode == "rollback"
    failed = msg("release_rollback_unharnessed", args.tag) if rollback and not harnessed(args.tag) else \
        failed_stage(rollback, *results(args), build=args.build)
    head = title(rollback, not failed, args.tag)
    body = "\n".join([*preamble, report_text(args, rollback, failed, back_merge=back_merge)])
    if args.body_file:
        with open(args.body_file, "w", encoding="utf-8") as handle:
            handle.write(body + "\n")
    forge.step_summary(f"### {head}\n\n{body}\n")
    if forge.in_ci():
        forge.set_output("title", head)
        forge.set_output("status", ("rollback" if rollback else "release") + ("-failure" if failed else ""))
        forge.set_output("failed", failed)
        forge.set_output("change", "" if rollback else str(forge.change_in_message(git("log", "-1", "--format=%B", args.ref)) or ""))
    print(head)
    print(body)


def command_no_deploy(args: argparse.Namespace) -> None:
    fail("release_deploy_unconnected", args.version)


def outside(ref: str) -> str:
    return git("rev-list", "--count", f"{BASE_BRANCH}..{ref}")


def amended(ref: str) -> bool:
    fork = git("merge-base", BASE_BRANCH, ref, check=False)
    return not fork or git("rev-parse", f"{ref}^{{tree}}") != git("rev-parse", f"{fork}^{{tree}}")


def back_merge_change(tag: str) -> forge.Change | None:
    try:
        return opened_from(BACK_PREFIX + tag)
    except forge.ForgeError as error:
        print(annotation("warning", "release_back_merge_unread", error), file=sys.stderr)
        return None


def versioned(branch: str, current: str, sha: str, message: str) -> bool:
    git_run("fetch", "--quiet", "origin", branch, check=False, auth=True)
    return git("rev-parse", f"{current}^", check=False) == sha and git("log", "-1", "--format=%s", current, check=False) == message


def publish(branch: str, sha: str, base: str, title: str, body: str, *, draft: bool,
            version: tuple[str, str, str] | None = None) -> forge.Change:
    try:
        for change in opened_releases(base) if release_role(branch) else ():
            clash = change.head.partition("/")[0] == branch.partition("/")[0] \
                or RELEASE_BRANCH.fullmatch(change.head)[2] == RELEASE_BRANCH.fullmatch(branch)[2]
            if change.head != branch and clash:
                fail("release_cut_open", forge.change_ref(change.number), change.head)
        opened = opened_from(branch)
        if opened is not None:
            return opened
        try:
            current = forge.branch_head(branch)
        except forge.ForgeError as error:
            if error.status != 404:
                raise
            current = ""
        if not current:
            forge.create_branch(branch, sha)
            current = forge.branch_head(branch)
        if current != sha and not (version and versioned(branch, current, sha, version[2])):
            fail("release_branch_taken", branch, current[:12], sha[:12])
        if version and current == sha:
            forge.commit_file(branch, *version)
        return forge.open_change(branch, base, title, body, draft)
    except forge.ForgeError as error:
        fail("release_write_refused", branch, base, error)


def command_cut(args: argparse.Namespace) -> None:
    release, base = release_branches()
    source = args.branch or base
    if source not in (release, base):
        fail("release_cut_ref", f"{base}, {release}", source)
    git("fetch", "--quiet", "--tags", "origin", source)
    ref = git("rev-parse", f"origin/{source}^{{commit}}")
    known, wanted = versions(PREFIX), args.version.removeprefix(PREFIX)
    if wanted:
        if not NUMBER.fullmatch(wanted) or PREFIX + wanted in tagged():
            fail("release_version_taken", PREFIX + wanted)
        result = {"mode": "release", "tag": PREFIX + wanted, "previous": known[-1][1] if known else ""}
    elif source == release:
        if not known:
            fail("release_no_tag", PREFIX, PREFIX)
        (major, minor, patch), previous = known[-1]
        result = {"mode": "release", "tag": f"{PREFIX}{major}.{minor}.{patch + 1}", "previous": previous}
    else:
        result = plan(ref, major=args.major)
    if result["mode"] != "release":
        print(annotation("notice", "release_nothing_to_cut", source, result["tag"]), file=sys.stderr)
        return
    branch = (HOTFIX_PREFIX if source == release else CUT_PREFIX) + result["tag"].removeprefix(PREFIX)
    version = written(ref, result["tag"].removeprefix(PREFIX))
    prs, issues, pending = contents(result["previous"], ref) if result["previous"] else ([], [], [])
    title = msg("release_cut_title", result["tag"])
    body = text_templates.render("change/release-cut", {
        "Tag": result["tag"], "PreviousTag": result["previous"], "SHA": ref, "ChangeCount": len(prs),
        "Changes": ", ".join(map(forge.change_ref, prs)) or msg("value_absent"),
        "Areas": ", ".join(changed_areas(result["previous"], ref) if result["previous"] else []) or msg("value_absent"),
        "Issues": ", ".join(map(tracker.issue_ref, issues)) or msg("value_absent"),
        "PendingIssues": ", ".join(map(tracker.issue_ref, pending)),
    })
    print(msg("release_cut_branch", branch, ref))
    if version:
        print(msg("release_version_planned", *version[::2]))
    print(title)
    print()
    print(body)
    if args.push:
        opened = publish(branch, ref, release, title, body, draft=True, version=version)
        print(msg("release_opened", forge.change_ref(opened.number), opened.url))


def command_back_merge(args: argparse.Namespace) -> None:
    release, base = release_branches()
    if not amended(args.ref):
        print(annotation("notice", "release_back_merge_none", release, base), file=sys.stderr)
        return
    behind = outside(args.ref)
    title = msg("release_back_merge_title", args.tag, base)
    body = text_templates.render("change/back-merge", {
        "Tag": args.tag, "SHA": args.ref, "CommitCount": behind, "BaseBranch": base})
    opened = publish(BACK_PREFIX + args.tag, args.ref, base, title, body, draft=False)
    print(msg("release_opened", forge.change_ref(opened.number), opened.url))


def next_arguments(step: argparse.ArgumentParser) -> None:
    step.add_argument("--ref", default="HEAD")
    step.add_argument("--major", action="store_true")
    step.add_argument("--version", default="")
    step.add_argument("--branch", default="")


def report_arguments(report: argparse.ArgumentParser) -> None:
    report.add_argument("--mode", required=True, choices=("release", "prerelease", "rollback"))
    report.add_argument("--tag", required=True)
    report.add_argument("--previous", default="")
    report.add_argument("--ref", default="HEAD")
    outcomes = ("success", "failure", "cancelled", "skipped", *JOB_STATUS)
    report.add_argument("--build", choices=outcomes)
    report.add_argument("--deploy", choices=outcomes)
    report.add_argument("--tagged", choices=outcomes)
    report.add_argument("--body-file", default="")


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)

    step = commands.add_parser("next")
    next_arguments(step)
    step.set_defaults(handler=command_next)

    report = commands.add_parser("report")
    report_arguments(report)
    report.set_defaults(handler=command_report)

    unconnected = commands.add_parser("no-deploy")
    unconnected.add_argument("--version", default="")
    unconnected.set_defaults(handler=command_no_deploy)

    cut = commands.add_parser("cut")
    cut.add_argument("--push", action="store_true")
    cut.add_argument("--branch", default="")
    cut.add_argument("--major", action="store_true")
    cut.add_argument("--version", default="")
    cut.set_defaults(handler=command_cut)

    back = commands.add_parser("back-merge")
    back.add_argument("--tag", required=True)
    back.add_argument("--ref", required=True)
    back.set_defaults(handler=command_back_merge)

    args = parser.parse_args()
    try:
        args.handler(args)
    except GitError as error:
        unchecked(error, msg("release_git_failed"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
