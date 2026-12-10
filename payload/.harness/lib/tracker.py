from __future__ import annotations

import argparse
import functools
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from manifest_defaults import COMMITS as COMMIT_TYPES  # noqa: E402
from manifest import adapter, required  # noqa: E402
from platform_messages import msg  # noqa: E402
from rest import emit  # noqa: E402


class TrackerError(RuntimeError):
    def __init__(self, why: str, status: int | None = None):
        super().__init__(why)
        self.status = status


class TrackerUnavailable(TrackerError):
    pass


FLOWS = {"feat": "feature", "fix": "bugfix"}
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
SLUG_LIMIT = 64
CYRILLIC = dict(zip(map(chr, (*range(0x430, 0x450), 0x451)),
                    ("a", "b", "v", "g", "d", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u",
                     "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya", "e")))


def gitflow() -> bool:
    return required("git.settings.branchConvention") == "gitflow"


def branch_kinds() -> tuple[str, ...]:
    return ("feature", "bugfix", "hotfix", "chore") if gitflow() else COMMIT_TYPES


def branch_kind(commit_type: str, base: str = "") -> str:
    if not gitflow():
        return commit_type
    if commit_type == "fix" and base.removeprefix("origin/") == required("git.settings.releaseBranch"):
        return "hotfix"
    return FLOWS.get(commit_type, "chore")


def valid_slug(slug: str) -> bool:
    return re.fullmatch(SLUG, slug) is not None and len(slug) <= SLUG_LIMIT


def branch_name(commit_type: str, slug: str, issue: str = "", base: str = "") -> str:
    return f"{branch_kind(commit_type, base)}/{issue + '-' if issue else ''}{slug}"


def slug_of(text: str) -> str:
    words = re.findall(r"[a-z0-9]+", "".join(CYRILLIC.get(letter, letter) for letter in text.lower()))
    slug = ""
    for word in words:
        if len(slug) + len(word) + bool(slug) > SLUG_LIMIT:
            break
        slug = f"{slug}-{word}" if slug else word
    return slug


@dataclass(frozen=True)
class Reference:
    number: str
    closing: bool
    phrase: str


@dataclass(frozen=True)
class IssueBranches:
    id: str
    linked: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Issue:
    key: str
    title: str
    body: str
    url: str
    labels: tuple[str, ...]
    created: str
    open: bool
    assignees: tuple[str, ...] = ()
    author: str = ""


@dataclass(frozen=True)
class IssueNote:
    id: str
    author: str
    created: str
    body: str
    bot: bool = False
    system: bool = False
    updated: str = ""


class Tracker:
    name = ""
    html_comments = True
    key = ""

    def missing(self) -> str:
        return msg("tracker_off")

    def _refuse(self):
        raise TrackerUnavailable(self.missing())

    def repo(self) -> str:
        return ""

    def issue_url(self, number: int | str) -> str:
        return ""

    def issue_ref(self, number: int | str) -> str:
        return str(number)

    def references(self, text: str) -> list[Reference]:
        return []

    def link_phrase(self, number: int | str, closing: bool) -> str:
        return f"{'Closes' if closing else 'Refs'} {self.issue_ref(number)}" if self.name else ""

    def valid_key(self, issue: str) -> bool:
        return (bool(self.key) and re.fullmatch(self.key, issue) is not None
                and not (issue.isdecimal() and (int(issue) == 0 or str(int(issue)) != issue)))

    def branch_parts(self, branch: str) -> tuple[str, str] | None:
        kind, _, rest = branch.partition("/")
        if kind not in branch_kinds():
            return None
        found = re.fullmatch(rf"({self.key})-({SLUG})", rest) if self.key else None
        if found and self.valid_key(found.group(1)) and valid_slug(found.group(2)):
            return found.group(1), found.group(2)
        return ("", rest) if valid_slug(rest) else None

    def branch_issue(self, branch: str) -> str | None:
        parts = self.branch_parts(branch)
        return parts[0] if parts and parts[0] else None

    def issueless_branch(self, commit_type: str, slug: str, base: str = "") -> str:
        name = branch_name(commit_type, slug, base=base)
        return name if valid_slug(slug) and self.branch_issue(name) is None else ""

    def sample_key(self) -> str:
        return ""

    def closing_issues(self, changes: set[int]) -> set[str]:
        return self.linked_issues(changes, closing=True)

    def linked_issues(self, changes: set[int], *, closing: bool) -> set[str]:
        if not self.name:
            return set()
        import forge
        from markdown_text import without_code

        found: set[str] = set()
        for change in sorted(changes):
            try:
                body = forge.change_body(change)
            except forge.ForgeError as error:
                if error.status != 404:
                    raise
                continue
            found |= {reference.number for reference in self.references(without_code(body)) if reference.closing == closing}
        return found

    def issue_branches(self, number: str) -> IssueBranches | None:
        self._refuse()

    def issue(self, key: str) -> Issue | None:
        self._refuse()

    def find_issues(self, label: str, open_only: bool = True, closed_pages: int | None = None) -> list[Issue]:
        self._refuse()

    def search_issues(self, label: str, text: str) -> tuple[list[Issue], bool]:
        self._refuse()

    def create_issue(self, title: str, body: str, labels: Sequence[str]) -> Issue:
        self._refuse()

    def update_issue(self, key: str, body: str, reopen: bool = False) -> None:
        self._refuse()

    def comment_issue(self, key: str, body: str) -> None:
        self._refuse()

    def assign(self, key: str) -> None:
        self._refuse()

    def issue_notes(self, key: str, since: str = "") -> list[IssueNote]:
        self._refuse()

    def login(self) -> str:
        self._refuse()

    def rights(self) -> str:
        self._refuse()


def readable(key: str, read=None) -> tuple[object, bool]:
    try:
        return (read or (lambda: active().issue(key)))(), True
    except TrackerError as error:
        if not isinstance(error, TrackerUnavailable) and error.status not in (401, 403):
            raise
        print(msg("tracker_issue_unreadable", key, error), file=sys.stderr)
        return None, False


@functools.lru_cache(maxsize=None)
def active() -> Tracker:
    return adapter("tracker") or Tracker()


def __getattr__(name: str):
    if name.startswith("_") or not hasattr(Tracker, name):
        raise AttributeError(name)
    return getattr(active(), name)


def operate(adapter: Tracker, args: argparse.Namespace) -> int:
    if args.command == "issue":
        found = adapter.issue(args.key)
        if found is None:
            print(msg("tracker_issue_missing", args.key), file=sys.stderr)
            return 1
        emit(asdict(found))
    elif args.command == "notes":
        emit([asdict(note) for note in adapter.issue_notes(args.key)])
    elif args.command == "find":
        emit([asdict(issue) for issue in adapter.find_issues(args.label)])
    elif args.command == "login":
        print(adapter.login())
    elif args.command == "assign":
        adapter.assign(args.key)
    else:
        from authorship import sign, unsigned
        from template_files import ISSUE_TITLE, title_match
        from text_data import unmarked
        from text_gate import refusal

        with open(args.body_file, encoding="utf-8") as handle:
            body = handle.read()
        if args.command == "comment":
            body = sign(body)
        if args.command == "create" and not title_match(ISSUE_TITLE, args.title.strip()):
            print(msg("textlint_issue_title", args.title.strip()), file=sys.stderr)
            return 1
        if reason := refusal(body, document=args.command != "comment"):
            print(reason, file=sys.stderr)
            return 1
        if not adapter.html_comments:
            body = unmarked(unsigned(body))
        if args.command == "comment":
            adapter.comment_issue(args.key, body)
        elif args.command == "create":
            created = adapter.create_issue(args.title, body, args.label)
            print(msg("tracker_created", adapter.issue_ref(created.key), created.url))
        else:
            adapter.update_issue(args.key, body)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("tracker_cli"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe-branch", help=msg("tracker_cli_probe_branch"))
    branch = commands.add_parser("branch-issue", help=msg("tracker_cli_branch_issue"))
    branch.add_argument("branch")
    commands.add_parser("issue", help=msg("tracker_cli_issue")).add_argument("key")
    commands.add_parser("notes", help=msg("tracker_cli_notes")).add_argument("key")
    commands.add_parser("find", help=msg("tracker_cli_find")).add_argument("--label", required=True)
    commands.add_parser("login", help=msg("tracker_cli_login"))
    commands.add_parser("assign", help=msg("tracker_cli_assign")).add_argument("key")
    for write in (commands.add_parser("comment", help=msg("tracker_cli_comment")),
                  commands.add_parser("update", help=msg("tracker_cli_update"))):
        write.add_argument("key")
        write.add_argument("--body-file", required=True, help=msg("tracker_cli_body_file"))
    create = commands.add_parser("create", help=msg("tracker_cli_create"))
    create.add_argument("--title", required=True)
    create.add_argument("--body-file", required=True, help=msg("tracker_cli_body_file"))
    create.add_argument("--label", action="append", default=[], help=msg("tracker_cli_label"))
    args = parser.parse_args()
    adapter = active()
    if args.command in ("issue", "notes", "find", "comment", "update", "create", "login", "assign"):
        try:
            if args.command not in ("issue", "notes", "assign"):
                return operate(adapter, args)
            code, read = readable(args.key, lambda: operate(adapter, args))
            return code if read else 0
        except TrackerError as error:
            print(error, file=sys.stderr)
            return 1
        except OSError as error:
            print(error, file=sys.stderr)
            return 1
    if args.command == "branch-issue":
        found = adapter.branch_issue(args.branch) or ""
    else:
        key = adapter.sample_key()
        found = branch_name("feat", "probe", key) if key else ""
    if not found:
        return 1
    print(found)
    return 0


if __name__ == "__main__":
    import tracker

    sys.exit(tracker.main())
