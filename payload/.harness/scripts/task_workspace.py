from __future__ import annotations

from contextlib import contextmanager, suppress
import os
from pathlib import Path
import stat
import sys

from ci_common import LOCK, GitError, forge, git, install_kit, kit_stale, linked, msg, record_files, release_branches, tracker, unharnessed
from kit_paths import GITHOOKS_TASK
from manifest import STATE, TASK, common_dir, json_file, methodology, required, task_folder, tasks_dir
from manifest_defaults import COMMITS as COMMIT_TYPES
from tracker import branch_name, slug_of, valid_slug
from pipeline_state import Blocked, locked, waiting, write_json


def zero(sha: str) -> bool:
    return set(sha) == {"0"}


def dirty(path: Path) -> bool:
    return bool(git("status", "--porcelain", "--untracked-files=all", cwd=path))


def kit_only(path: Path, entry: Path, placed: set[str]) -> bool:
    name = entry.as_posix().rstrip("/")
    if name in placed:
        return True
    files = [Path(top, file).relative_to(path).as_posix() for top, _, names in os.walk(path / name)
             if "__pycache__" not in Path(top).parts for file in names]
    return bool(files) and all(file in placed for file in files)


def branch_for(commit_type: str, slug: str, issue: str = "", base: str = "") -> str:
    if commit_type not in COMMIT_TYPES:
        raise Blocked(msg("workspace_type_invalid", commit_type or msg("value_empty"), ", ".join(COMMIT_TYPES)))
    if not valid_slug(slug):
        raise Blocked(msg("workspace_key_invalid", slug))
    if issue:
        return branch_name(commit_type, slug, issue, base)
    name = tracker.issueless_branch(commit_type, slug, base)
    if not name:
        raise Blocked(msg("workspace_key_ambiguous", slug))
    return name


def only(branches: set[str]) -> str:
    if len(branches) > 1:
        raise Blocked(msg("workspace_change_mismatch", ", ".join(sorted(branches))))
    return next(iter(branches), "")


def commits(root: Path, revisions: str) -> list[tuple[str, str, list[str]]]:
    fields = git("log", "--no-merges", "--format=%H%x00%(trailers:key=Task-Branch,valueonly,unfold)%x00%B%x00",
                 revisions, cwd=root).split("\0")
    return [(fields[offset].lstrip("\n"), fields[offset + 2], fields[offset + 1].splitlines())
            for offset in range(0, len(fields) - 1, 3)]


def canonical(branch: str) -> bool:
    return tracker.branch_parts(branch) is not None


def named(branch: str, issue: str = "", key: str = "", kind: str = "", base: str = "") -> bool:
    if issue:
        return tracker.branch_issue(branch) == issue
    if not key:
        return True
    return branch == tracker.issueless_branch(kind, key, base) if kind else tracker.branch_parts(branch) == ("", key)


def issue_type(issue) -> str:
    return next((label for label in getattr(issue, "labels", ()) if label in COMMIT_TYPES), "fix")


RUN_AFTER_MERGE = "./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py run change --until after-merge"
TAKE = "./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/task-worktree.py take {}"
TASK_KEYS = ("branch", "base", "issue", "change", "paths", "terms", "baseSha", "allocationHead", "fork", "phase")


def erased(path: Path, remove) -> list[str]:
    try:
        remove(path)
    except FileNotFoundError:
        return []
    except PermissionError:
        try:
            os.chmod(path, stat.S_IWRITE)
            remove(path)
        except OSError:
            return [str(path)]
    except OSError:
        return [str(path)]
    return []


def remove_tree(path: Path) -> None:
    if not path.exists() and not linked(path):
        return
    busy = []
    for top, folders, files in os.walk(path, topdown=False):
        for name in files:
            busy += erased(Path(top, name), os.unlink)
        for name in folders:
            entry = Path(top, name)
            erased(entry, os.unlink if linked(entry) and os.name != "nt" else os.rmdir)
    erased(path, os.unlink if linked(path) and os.name != "nt" else os.rmdir)
    if busy or path.exists():
        raise Blocked(msg("workspace_busy", path, ", ".join(busy[:20])))


class Workspace:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.common = common_dir(self.root)
        self.main = self.common.parent
        self.directory = tasks_dir(self.root)
        self.layout = methodology("tasks.paths")
        self.directory.mkdir(parents=True, exist_ok=True)

    def folder(self, branch: str) -> Path:
        git("check-ref-format", "refs/heads/" + branch, cwd=self.root)
        return self.directory / branch

    def record(self, branch: str) -> Path:
        return self.folder(branch) / TASK

    def lock(self, branch: str, name: str):
        folder = self.folder(branch)
        if not folder.is_dir():
            raise Blocked(msg("workspace_record_invalid", branch))
        return locked(folder / f"{name}.lock")

    def allocation(self):
        return locked(self.directory / ".allocation.lock")

    def place(self, data: dict, name: str, head: str = "") -> Path:
        relative = data["paths"]["tree"] if name == "tree" else self.layout[name].replace("{head}", head[:12])
        return Path(os.path.normpath(self.folder(data["branch"]) / relative))

    def tree_of(self, branch: str) -> Path:
        return Path(os.path.normpath(self.folder(branch) / self.layout["tree"]))

    def review(self, data: dict, head: str) -> Path:
        return self.place(data, "review", head)

    def session_dir(self, data: dict) -> Path:
        return self.place(data, "session")

    def owner(self, path: Path) -> str:
        folder = task_folder(path)
        return folder.relative_to(self.directory).as_posix() if folder else ""

    def location(self, data: dict) -> Path:
        path = self.place(data, "tree")
        if path == self.tree_of(data["branch"]) or self.registered(path):
            return path
        raise Blocked(msg("workspace_record_invalid", data["branch"]))

    def primary(self, path: Path) -> bool:
        directory = git("rev-parse", "--path-format=absolute", "--git-dir", cwd=path, check=False) if path.exists() else ""
        return bool(directory) and Path(directory).resolve() == self.common

    def adopt_copy(self, data: dict, path: Path) -> None:
        data["paths"] = {**data["paths"], "tree": self.relative(data["branch"], path)}
        self.save(data)

    def handoff(self) -> dict:
        wanted = self.owner(self.root)
        branch = git("branch", "--show-current", cwd=self.root)
        if not branch or wanted and branch != wanted:
            raise Blocked(msg("workspace_detached", self.root, wanted or msg("value_absent")))
        with self.allocation(), self.lock(branch, "pipeline"), self.lock(branch, "task"):
            data = self.read(branch)
            previous = self.location(data)
            head = git("rev-parse", "HEAD", cwd=self.root)
            if data.get("phase") != "active" or not self.attached(self.root, branch, head):
                raise Blocked(msg("workspace_record_invalid", branch))
            if previous != self.root and previous.exists() and (
                    git("branch", "--show-current", cwd=previous) or dirty(previous)
                    or Workspace(previous).common != self.common or git("rev-parse", "HEAD", cwd=previous) != head):
                raise Blocked(msg("workspace_record_invalid", branch))
            self.adopt_copy(data, self.root)
            self.hooked(self.root, True)
            if previous != self.root and previous.exists() and not self.owner(previous):
                self.hooked(previous, False)
            self.validate(self.root)
            return {"branch": branch, "path": str(self.root), "back": TAKE.format(branch)}

    def take(self, branch: str) -> dict:
        with self.allocation(), self.lock(branch, "pipeline"), self.lock(branch, "task"):
            tree = self.location(self.read(branch))
            if not tree.exists():
                git("worktree", "prune", cwd=self.root)
                return {"released": branch}
            self.validate(tree)
            if self.primary(tree):
                return {"kept": branch, "path": str(tree)}
            changed = git("status", "--porcelain", "--untracked-files=all", cwd=tree)
            if changed:
                raise Blocked(msg("workspace_dirty", f"{tree} ({'; '.join(changed.splitlines())})"))
            git("switch", "--quiet", "--detach", cwd=tree)
            if not self.owner(tree):
                self.hooked(tree, False)
            return {"released": branch, "path": str(tree)}

    def worktrees(self) -> list[dict]:
        return [dict(field.partition(" ")[::2] for field in record.split("\0") if field)
                for record in git("worktree", "list", "--porcelain", "-z", cwd=self.root, auth=True).split("\0\0")]

    def attached(self, path: Path, branch: str, head: str) -> bool:
        registered = self.registered(path)
        return ("locked" not in registered and registered.get("branch") == "refs/heads/" + branch
                and registered.get("HEAD") == head)

    def registered(self, path: Path) -> dict:
        return next((fields for fields in self.worktrees()
                     if fields.get("worktree") and Path(fields["worktree"]).resolve() == path.resolve()), {})

    def follow(self, data: dict, pull) -> None:
        base = "origin/" + pull.base
        if data["base"] != base and data.get("change") in (0, pull.number):
            base_sha = git("rev-parse", "--verify", "--quiet", base + "^{commit}", cwd=self.root, check=False) or data["baseSha"]
            data.update(base=base, baseSha=base_sha)
            self.save(data)

    def unbound(self, data: dict, change: int, *, release: bool = True) -> bool:
        number = data.get("change")
        if number in (0, change):
            return True
        pull = forge.change(number)
        if release:
            return self.released(data, pull)
        return bool(pull and pull.state == "closed" and pull.head == data["branch"])

    def released(self, data: dict, pull) -> bool:
        if not pull or pull.state != "closed" or pull.head != data["branch"]:
            return False
        data["change"] = 0
        self.save(data)
        return True

    def owned(self, branch: str, base_sha: str, head: str) -> bool:
        return all(marks == [branch] for _, _, marks in commits(self.root, base_sha + ".." + head))

    def switch(self, path: Path, branch: str, expected: str = "") -> None:
        if dirty(path):
            raise Blocked(msg("workspace_main_dirty", path))
        current = git("rev-parse", "--verify", "--quiet", "refs/heads/" + branch, cwd=self.root, check=False)
        if expected and current and current != expected:
            raise Blocked(msg("workspace_head_changed", branch))
        git("switch", "--quiet", *([branch] if current else ["-c", branch, expected]), cwd=path)

    def recover(self, data: dict, path: Path) -> None:
        branch, expected = data["branch"], data["allocationHead"]
        if path != self.location(data) or linked(path):
            raise Blocked(msg("workspace_record_invalid", branch))
        if self.primary(path) and git("branch", "--show-current", cwd=path) != branch:
            self.switch(path, branch, expected)
        elif not path.exists():
            if os.name == "nt":
                git("config", "core.longpaths", "true", cwd=self.root)
            if self.registered(path):
                if not self.attached(path, branch, expected):
                    raise Blocked(msg("workspace_record_invalid", branch))
                git("worktree", "remove", "--force", str(path), cwd=self.root, auth=True)
            current = git("rev-parse", "--verify", "refs/heads/" + branch, cwd=self.root, check=False)
            if current and current != expected:
                raise Blocked(msg("workspace_head_changed", branch))
            if current:
                git("worktree", "add", str(path), branch, cwd=self.root, auth=True)
            else:
                git("worktree", "add", "-b", branch, str(path), expected, cwd=self.root, auth=True)
        if not self.attached(path, branch, expected) or git("rev-parse", "HEAD", cwd=path) != expected or dirty(path):
            raise Blocked(msg("workspace_record_invalid", branch))
        self.placed(path)
        data["phase"] = "active"
        self.save(data)

    def folders(self) -> list[Path]:
        found = []
        for top, folders, files in os.walk(self.directory):
            tree = self.layout["tree"]
            if TASK in files or tree in folders and not (Path(top) / tree / TASK).is_file():
                found.append(Path(top))
                folders.clear()
            folders[:] = [name for name in folders if not name.startswith(".")]
        return sorted(found)

    def records(self) -> list[dict]:
        rows = []
        for folder in self.folders():
            with suppress(FileNotFoundError, ValueError, KeyError, Blocked):
                rows.append(self.load(folder.relative_to(self.directory).as_posix()))
        return rows

    def load(self, branch: str) -> dict:
        record = self.record(branch)
        if not record.is_file():
            raise Blocked(msg("workspace_record_invalid", branch))
        data = json_file(record)
        if data.get("branch") != branch:
            raise Blocked(msg("workspace_record_invalid", branch))
        data["path"] = str(self.place(data, "tree"))
        return data

    def read(self, branch: str) -> dict:
        data = self.load(branch)
        self.location(data)
        return data

    def save(self, data: dict) -> None:
        record = self.record(data["branch"])
        current = json_file(record)
        current.update({key: value for key, value in data.items() if key in TASK_KEYS})
        record.parent.mkdir(parents=True, exist_ok=True)
        write_json(record, current)
        forge.remember_change(data["branch"], data.get("change") or 0, data.get("issue") or "")

    def validate(self, path: Path, *, phases: tuple = ("active",)) -> dict:
        branch = git("branch", "--show-current", cwd=path)
        if not branch:
            raise Blocked(msg("workspace_detached", path, self.owner(path) or msg("value_absent")))
        data = self.read(branch)
        if (data.get("phase", "active") not in phases
                or Path(data["path"]).resolve() != path.resolve()):
            raise Blocked(msg("workspace_record_invalid", branch))
        if path.resolve() != self.root and Workspace(path).common != self.common:
            raise Blocked(msg("workspace_record_invalid", branch))
        return data

    def open_changes(self, branch: str) -> list:
        found = [forge.change(number) for number in forge.open_changes(branch)]
        if any(pull is None for pull in found):
            raise Blocked(msg("workspace_change_mismatch", branch))
        return [pull for pull in found if pull.head == branch and pull.state == "open"]

    def finish(self, change: int) -> None:
        branch = git("branch", "--show-current", cwd=self.root)
        if not branch or not self.record(branch).is_file():
            return
        with self.allocation():
            data = self.validate(self.root)
            if data.get("change") != change:
                raise Blocked(msg("workspace_change_mismatch", data["branch"]))
            self.run_mark(data["branch"], False)
            if not self.owner(self.root):
                self.hooked(self.root, False)

    def find(self, issue: str = "", key: str = "", kind: str = "", base: str = "") -> str:
        if not (issue or key):
            return ""
        return only({data["branch"] for data in self.records()
                     if named(data["branch"], issue, key, kind, base or data["base"])})

    def prepare(self, *, issue: str = "", key: str = "", kind: str = "", base: str = "", change: int = 0,
                resume_merged: bool = False) -> dict | None:
        pull = forge.change(change) if change else None
        with self.allocation():
            if pull and pull.state == "merged" and not self.record(pull.head).is_file():
                return None
            if resume_merged and pull and pull.state == "merged":
                data = self.read(pull.head)
                if (data.get("change") != change or base and base != "origin/" + pull.base
                        or not named(pull.head, issue, key, kind, "origin/" + pull.base)):
                    raise Blocked(msg("workspace_change_mismatch", pull.head))
                self.validate(Path(data["path"]))
                self.follow(data, pull)
                return data
            branch = git("branch", "--show-current", cwd=self.root)
            if branch and self.record(branch).is_file():
                data = self.validate(self.root)
                if (pull and (pull.state != "open" or pull.head != branch or getattr(pull, "cross_repo", False))
                        or base and base != ("origin/" + pull.base if pull else data["base"])
                        or not named(branch, issue, key, kind, base or data["base"])
                        or change and (not pull or not self.unbound(data, change, release=False))):
                    raise Blocked(msg("workspace_change_mismatch", branch))
                with self.lock(branch, "task"):
                    if git("remote", "get-url", "origin", cwd=self.root, check=False):
                        git("fetch", "--prune", "origin", cwd=self.root, auth=True)
                        self.sync_head(branch, self.root, pull)
                    if pull:
                        self.unbound(data, change)
                        self.follow(data, pull)
                    return data
        return self.start(issue=issue, key=key, kind=kind, change=change, flags={"base": base}, heard=False)

    def bind(self, change: int) -> None:
        branch = git("branch", "--show-current", cwd=self.root)
        with self.allocation():
            data = self.validate(self.root)
            pull = forge.change(change)
            if not pull or pull.state != "open" or pull.head != branch or not self.unbound(data, change):
                raise Blocked(msg("workspace_change_mismatch", branch))
            self.attach(data, pull)

    def adopt(self, pull) -> None:
        if pull.state != "open":
            return
        with self.allocation():
            if not self.record(pull.head).is_file():
                return
            data = self.load(pull.head)
            if data.get("phase", "active") == "active" and not data.get("change"):
                self.attach(data, pull)

    def attach(self, data: dict, pull) -> None:
        data["change"] = pull.number
        self.follow(data, pull)
        self.save(data)

    @contextmanager
    def pipeline_session(self):
        data = self.validate(self.root)
        with self.lock(data["branch"], "pipeline"):
            with self.allocation():
                self.run_mark(self.validate(self.root)["branch"], True)
            yield

    def start(self, *, issue: str = "", key: str = "", kind: str = "", change: int = 0, flags: dict | None = None,
              heard: bool = True) -> dict:
        from pipeline_next import conditions

        terms = conditions(self.root, flags or {}, heard)
        for result in self.reap():
            print(result, file=sys.stderr)
        pull = forge.change(change) if change else None
        if change and (not pull or pull.state != "open"):
            raise Blocked(msg("workspace_change_mismatch", str(change)))
        if not (pull or issue or kind and key):
            raise Blocked(msg("workspace_identity_required"))
        base = terms.get("base") or "origin/" + (pull.base if pull else required("git.settings.baseBranch"))
        if not base.startswith("origin/") or not git("remote", "get-url", "origin", cwd=self.root, check=False):
            raise Blocked(msg("workspace_base_invalid", base))
        git("check-ref-format", "refs/heads/" + base[7:], cwd=self.root)
        git("fetch", "--prune", "origin", cwd=self.root, auth=True)
        base_sha = git("rev-parse", "--verify", base + "^{commit}", cwd=self.root)
        found = None
        if issue:
            if not tracker.valid_key(issue):
                raise Blocked(msg("workspace_issue_invalid", issue))
            found, read = tracker.readable(issue)
            if read and not found:
                raise Blocked(msg("workspace_issue_unavailable", issue))
            if found and not found.open:
                raise Blocked(msg("workspace_issue_closed", issue))
            if found and any(person != tracker.login() for person in found.assignees):
                raise Blocked(msg("workspace_issue_assigned", issue))
        if pull and not named(pull.head, issue, key, kind, base):
            raise Blocked(msg("workspace_change_mismatch", pull.head))
        branch = pull.head if pull else self.find(issue, key, kind, base) or self.issue_branch(issue)
        if not branch:
            slug = key or (slug_of(found.title) if found else issue.lower())
            if not slug:
                raise Blocked(msg("workspace_title_slug_empty", issue))
            branch = branch_for(kind or issue_type(found), slug, issue, base)
        record, path = self.record(branch), self.tree_of(branch)
        try:
            opened = self.open_changes(branch)
        except forge.ForgeUnavailable as error:
            if change:
                raise
            print(msg("workspace_forge_offline", error), file=sys.stderr)
            opened = []
        if len(opened) > 1 or change and [pull.number for pull in opened] != [change]:
            raise Blocked(msg("workspace_change_mismatch", branch))
        if opened:
            pull = opened[0]
            remote = git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + branch, cwd=self.root, check=False)
            if (pull.head != branch or pull.head_sha != remote or "origin/" + pull.base != base
                    or getattr(pull, "cross_repo", False)):
                raise Blocked(msg("workspace_change_mismatch", branch))
        with self.allocation():
            if record.exists():
                data = self.read(branch)
                expected_base = "origin/" + opened[0].base if opened else data["base"]
                if expected_base != base:
                    raise Blocked(msg("workspace_record_invalid", branch))
                if opened and not self.unbound(data, opened[0].number, release=False):
                    raise Blocked(msg("workspace_change_mismatch", branch))
                path = self.location(data)
                with self.lock(branch, "task"):
                    if data.get("phase") == "allocating":
                        self.recover(data, path)
                    elif self.primary(path) and git("branch", "--show-current", cwd=path) != branch:
                        self.switch(path, branch, "" if git("rev-parse", "--verify", "--quiet", "refs/heads/" + branch,
                                                            cwd=self.root, check=False) else "origin/" + branch)
                    self.validate(path)
                    self.sync_head(branch, path, opened[0] if opened else None)
                    if opened:
                        self.unbound(data, opened[0].number)
                        self.follow(data, opened[0])
                    data["change"] = opened[0].number if opened else data.get("change", 0)
                    self.save(data)
                    return data
            from facts_review import task_terms

            given = task_terms(base, terms)
            apart = given["worktree"] == "true"
            if apart and (path.exists() or linked(path)):
                raise Blocked(msg("workspace_collision", branch, path))
            if not apart and dirty(self.main):
                raise Blocked(msg("workspace_main_dirty", self.main))
            local = git("rev-parse", "--verify", "--quiet", "refs/heads/" + branch, cwd=self.root, check=False)
            remote = git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + branch, cwd=self.root, check=False)
            if not opened and (local or remote) and not (canonical(branch) and self.owned(branch, base_sha, local or remote)):
                raise Blocked(msg("workspace_collision", branch, path))
            local = self.sync_head(branch, pull=opened[0] if opened else None)
            fork = local or remote or self.harnessed_fork(base, base_sha)
            tree = self.layout["tree"] if apart else self.relative(branch, self.main)
            data = {"branch": branch, "base": base, "issue": issue, "change": opened[0].number if opened else 0,
                    "phase": "allocating", "paths": {"tree": tree}, "terms": given,
                    "baseSha": base_sha, "allocationHead": fork,
                    **({"fork": fork} if fork != base_sha and not (local or remote) else {})}
            self.save(data)
            data = self.load(branch)
            path = Path(data["path"])
            self.session_dir(data).mkdir(parents=True, exist_ok=True)
            self.recover(data, path)
            head = local or remote
            if head and not opened and self.absorbed(base_sha, head):
                git("merge", "--quiet", "--no-edit", base_sha, cwd=path, auth=True)
            return data

    def harnessed_fork(self, base: str, base_sha: str) -> str:
        if not unharnessed(base_sha):
            return base_sha
        head = git("rev-parse", "--verify", "HEAD^{commit}", cwd=self.main, check=False)
        if not head or not git("cat-file", "-t", f"{head}:{LOCK}", cwd=self.main, check=False):
            return base_sha
        print(msg("workspace_base_unharnessed", base, head[:12]), file=sys.stderr)
        return head

    def issue_branch(self, issue: str) -> str:
        if not issue:
            return ""
        refs = git("for-each-ref", "--format=%(refname:short)", "refs/remotes/origin/", cwd=self.root).splitlines()
        return only({branch for branch in (ref.removeprefix("origin/") for ref in refs) if tracker.branch_issue(branch) == issue})

    def sync_head(self, branch: str, path: Path | None = None, pull=None) -> str:
        local = git("rev-parse", "--verify", "--quiet", "refs/heads/" + branch, cwd=self.root, check=False)
        remote = git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + branch, cwd=self.root, check=False)
        if pull and (pull.head != branch or pull.head_sha != remote or getattr(pull, "cross_repo", False)):
            raise Blocked(msg("workspace_change_mismatch", branch))
        holder = self.holder(branch)
        if holder and (path is None or "locked" in holder
                       or Path(holder["worktree"]).resolve() != path.resolve()):
            raise Blocked(msg("workspace_branch_busy", branch, holder["worktree"]))
        if path is not None and (not holder or holder.get("HEAD") != local):
            raise Blocked(msg("workspace_record_invalid", branch))
        if local and remote and local != remote:
            fork = git("merge-base", local, remote, cwd=self.root, check=False)
            if fork == local:
                if path is None:
                    git("update-ref", "refs/heads/" + branch, remote, local, cwd=self.root)
                else:
                    self.fast_forward(path, local, remote)
                local = remote
            elif fork != remote:
                raise Blocked(msg("workspace_branch_diverged", branch))
        return local or remote

    def fast_forward(self, path: Path, local: str, target: str) -> None:
        if dirty(path):
            raise Blocked(msg("workspace_dirty", path))
        added = [Path(name) for name in git("diff", "--no-renames", "--name-only", "--diff-filter=A", "-z", local,
                                            target, cwd=path).split("\0") if name]
        if added:
            roots = sorted({":(literal)" + new.parts[0] for new in added})
            ignored = [Path(name) for name in git("ls-files", "--others", "--ignored", "--exclude-standard",
                                                  "--directory", "-z", "--", *roots, cwd=path).split("\0") if name]
            placed = set(record_files(str(path)))
            if any((new == old or new in old.parents or old in new.parents) and not kit_only(path, old, placed)
                   for new in added for old in ignored):
                raise Blocked(msg("workspace_dirty", path))
        git("reset", "--keep", target, cwd=path)
        self.placed(path)

    def placed(self, path: Path) -> None:
        installed = install_kit(str(path)) if not self.primary(path) or kit_stale(str(path)) else None
        if installed is not None and installed.returncode:
            raise Blocked(msg("workspace_install_failed", path, (installed.stderr or installed.stdout).strip()))
        self.hooked(path, True)

    def hooked(self, path: Path, held: bool) -> None:
        current = git("config", "--worktree", "--get", "core.hooksPath", cwd=path, check=False)
        if held and current != GITHOOKS_TASK:
            git("config", "extensions.worktreeConfig", "true", cwd=path)
            git("config", "--worktree", "core.hooksPath", GITHOOKS_TASK, cwd=path)
        elif not held and current == GITHOOKS_TASK:
            git("config", "--worktree", "--unset", "core.hooksPath", cwd=path)

    def absorbed(self, base_sha: str, head: str) -> bool:
        merged = git("merge-tree", "--write-tree", base_sha, head, cwd=self.root, check=False, auth=True)
        return bool(merged) and merged.splitlines()[0] == git("rev-parse", base_sha + "^{tree}", cwd=self.root)

    def contains(self, head: str, sha: str) -> bool:
        return git("rev-list", "--count", head + ".." + sha, cwd=self.root, check=False) == "0"

    def landed(self, pull, chain: tuple[int, ...] = ()) -> None:
        base = "origin/" + pull.base
        if git("rev-parse", "--verify", "--quiet", base + "^{commit}", cwd=self.root, check=False):
            git("merge-base", "--is-ancestor", pull.merge_sha, base, cwd=self.root)
            return
        for number in forge.merged_changes(pull.base):
            parent = forge.change(number) if number not in (*chain, pull.number) else None
            if parent and parent.state == "merged" and parent.merge_sha and parent.head == pull.base:
                git("fetch", "origin", parent.fetch_ref, cwd=self.root, auth=True)
                if self.contains(parent.head_sha, pull.merge_sha):
                    return self.landed(parent, (*chain, pull.number))
        raise Blocked(msg("workspace_base_gone", pull.base, pull.number))

    def caught_up(self, pull) -> str:
        current = git("rev-parse", "--verify", "--quiet", "refs/heads/" + pull.head, cwd=self.root, check=False)
        if current != pull.head_sha and not git("rev-parse", "--verify", "--quiet", pull.head_sha + "^{commit}",
                                                cwd=self.root, check=False):
            git("fetch", "origin", pull.fetch_ref, cwd=self.root, auth=True)
        if current and current != pull.head_sha:
            if not self.contains(pull.head_sha, current):
                raise Blocked(msg("workspace_behind_diverged", pull.head, pull.number))
        return current

    @contextmanager
    def session(self, path: Path):
        with self.lock(self.validate(path)["branch"], "task"):
            yield self.validate(path)
            self.validate(path)

    def merged(self, branch: str):
        number = json_file(self.record(branch)).get("change")
        numbers = [number] if number else forge.merged_changes(branch)
        pulls = [forge.change(number) for number in numbers]
        return next((pull for pull in pulls if pull and pull.state == "merged" and pull.head == branch), None)

    def broken(self, folder: Path) -> bool:
        if not (folder / TASK).is_file():
            return True
        try:
            tree = self.place(json_file(folder / TASK), "tree")
        except KeyError:
            return True
        return not self.primary(tree) and not (tree / ".git").is_file()

    def cleanup(self, branch: str, *, observed=None, fetched: bool = False) -> dict:
        if os.environ.get("HARNESS_TASK_BRANCH"):
            raise Blocked(msg("workspace_cleanup_author"))
        folder = self.folder(branch)
        if self.releasing(branch):
            raise Blocked(msg("workspace_record_invalid", branch))
        data = self.load(branch) if self.record(branch).is_file() and not self.broken(folder) else None
        pull = observed or self.merged(branch)
        if not pull or pull.state != "merged" or not pull.merge_sha:
            raise Blocked(msg("workspace_merge_required", branch))
        if not folder.is_dir() and not git("rev-parse", "--verify", "--quiet", "refs/heads/" + branch,
                                           cwd=self.root, check=False) and not self.holder(branch):
            return {"branch": branch, "change": pull.number, "phase": "retired"}
        if self.root.is_relative_to(folder.resolve()):
            raise Blocked(msg("workspace_current", folder))
        path = None
        if folder.is_dir():
            with self.lock(branch, "pipeline"), self.lock(branch, "task"):
                if command := self.unfinished(branch):
                    raise Blocked(msg("workspace_pipeline_incomplete", branch, command))
                path = self.retirable(data, pull, fetched) if data else None
        if data is None:
            return self.wreck(branch, pull, fetched)
        with self.allocation():
            return self.retire(data, path, pull)

    def retirable(self, data: dict, pull, fetched: bool) -> Path:
        branch = data["branch"]
        path = self.location(data)
        held = not self.primary(path) or git("branch", "--show-current", cwd=path) == branch
        if data.get("change") not in (0, pull.number):
            raise Blocked(msg("workspace_change_mismatch", branch))
        self.follow(data, pull)
        if not fetched:
            git("fetch", "--prune", "origin", cwd=self.root, auth=True)
        self.landed(pull)
        current = self.caught_up(pull)
        if held and current and current != pull.head_sha and self.attached(path, branch, current):
            self.fast_forward(path, current, pull.head_sha)
        if held:
            self.validate(path, phases=("active", "retiring"))
            if not self.attached(path, branch, pull.head_sha):
                raise Blocked(msg("workspace_record_invalid", branch))
            if dirty(path):
                raise Blocked(msg("workspace_dirty", path))
            if git("rev-parse", "HEAD", cwd=path) != pull.head_sha:
                raise Blocked(msg("workspace_head_changed", branch))
        if not self.absorbed(pull.merge_sha, pull.head_sha):
            raise Blocked(msg("workspace_unpreserved", pull.number))
        data.update(phase="retiring", change=pull.number)
        self.save(data)
        return path

    def wreck(self, branch: str, pull, fetched: bool) -> dict:
        holder = self.holder(branch)
        folder = self.folder(branch)
        if holder and Path(holder["worktree"]).resolve().is_relative_to(folder.resolve()):
            if (Path(holder["worktree"]) / ".git").is_file():
                raise Blocked(msg("workspace_record_invalid", branch))
            holder = {}
        if holder:
            raise Blocked(msg("workspace_branch_busy", branch, holder["worktree"]))
        if not fetched:
            git("fetch", "--prune", "origin", cwd=self.root, auth=True)
        self.landed(pull)
        current = self.caught_up(pull)
        if not self.absorbed(pull.merge_sha, pull.head_sha):
            raise Blocked(msg("workspace_unpreserved", pull.number))
        with self.allocation():
            self.purge(branch)
            if current:
                git("update-ref", "-d", "refs/heads/" + branch, current, cwd=self.root)
        return {"branch": branch, "change": pull.number, "phase": "retired"}

    def retire(self, data: dict, path: Path, pull) -> dict:
        branch = data["branch"]
        if path != self.location(data):
            raise Blocked(msg("workspace_record_invalid", branch))
        current = git("rev-parse", "--verify", "refs/heads/" + branch, cwd=self.root, check=False)
        if current and current != pull.head_sha:
            raise Blocked(msg("workspace_head_changed", branch))
        if self.primary(path):
            self.to_base(branch, data["base"])
        elif self.registered(path):
            git("worktree", "remove", "--force", str(path), cwd=self.root, auth=True)
        self.purge(branch)
        if current:
            git("update-ref", "-d", "refs/heads/" + branch, pull.head_sha, cwd=self.root)
        return {"branch": branch, "change": pull.number, "phase": "retired"}

    def releasing(self, branch: str) -> bool:
        return json_file(self.record(branch)).get("terms", {}).get("pipeline") == "release"

    def release(self, terms: dict) -> dict:
        branch, base = release_branches()
        with self.allocation():
            if not self.record(branch).is_file():
                if dirty(self.main):
                    raise Blocked(msg("workspace_main_dirty", self.main))
                git("fetch", "--prune", "origin", cwd=self.root, auth=True)
                head = git("rev-parse", "--verify", f"origin/{branch}^{{commit}}", cwd=self.root)
                self.save({"branch": branch, "base": "origin/" + base, "issue": "", "change": 0, "phase": "active",
                           "paths": {"tree": self.relative(branch, self.main)},
                           "terms": {**{key: value for key, value in terms.items() if key != "base"}, "pipeline": "release"},
                           "baseSha": head, "allocationHead": head})
            if git("branch", "--show-current", cwd=self.main) != branch:
                current = git("rev-parse", "--verify", "--quiet", "refs/heads/" + branch, cwd=self.root, check=False)
                self.switch(self.main, branch, "" if current else f"origin/{branch}")
            return self.load(branch)

    def released_folder(self, branch: str) -> None:
        if not dirty(self.main):
            self.to_base(branch, "origin/" + release_branches()[1])
        with self.allocation():
            remove_tree(self.folder(branch))

    def to_base(self, branch: str, base: str) -> None:
        if git("branch", "--show-current", cwd=self.main) == branch:
            git("switch", "--quiet", base.removeprefix("origin/"), cwd=self.main)
            self.hooked(self.main, False)

    def relative(self, branch: str, path: Path) -> str:
        return Path(os.path.relpath(path, self.folder(branch))).as_posix()

    def state(self, branch: str) -> Path:
        return self.folder(branch) / self.layout["session"] / STATE

    def run_mark(self, branch: str, value: bool) -> None:
        with waiting(self.folder(branch) / "state.lock"):
            path = self.state(branch)
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json(path, {**json_file(path), "run": value})

    def unfinished(self, branch: str) -> str:
        data = json_file(self.state(branch))
        if data.get("run"):
            return RUN_AFTER_MERGE
        if data.get("since") and not data.get("done") and not data.get("superseded"):
            from pipeline_engine import default_entry
            from pipeline_next import NEXT

            return NEXT.format(default_entry()["pipeline"]) + " --report -"
        return ""

    def purge(self, branch: str) -> None:
        folder = self.folder(branch).resolve()
        trees = [fields["worktree"] for fields in self.worktrees()
                 if fields.get("worktree") and Path(fields["worktree"]).resolve().is_relative_to(folder)]
        for tree in sorted(trees, reverse=True):
            if (Path(tree) / ".git").is_file():
                git("worktree", "remove", "--force", tree, cwd=self.root, auth=True)
        remove_tree(folder)
        git("worktree", "prune", cwd=self.root)
        for parent in folder.parents:
            if parent == self.directory or not parent.is_relative_to(self.directory):
                break
            with suppress(OSError):
                parent.rmdir()

    def holds(self, path: Path) -> bool:
        return any(Path(data["path"]).resolve() == path.resolve() for data in self.records())

    def holder(self, branch: str) -> dict:
        return next((fields for fields in self.worktrees() if fields.get("branch") == "refs/heads/" + branch), {})

    def vacated(self, path: Path, branch: str) -> bool:
        return self.primary(path) and not self.holder(branch)

    def unreferenced(self, branch: str) -> bool:
        return not any(git("rev-parse", "--verify", "--quiet", ref + branch, cwd=self.root, check=False)
                       for ref in ("refs/heads/", "refs/remotes/origin/"))

    def abandoned(self, data: dict) -> bool:
        return (data.get("phase") == "active" and not data.get("change") and self.vacated(Path(data["path"]), data["branch"])
                and self.unreferenced(data["branch"]))

    def stray(self, branch: str) -> bool:
        data = json_file(self.record(branch))
        return (self.broken(self.folder(branch)) and not data.get("change") and not self.holder(branch)
                and not self.unfinished(branch) and self.unreferenced(branch))

    def reap_folder(self, branch: str, results: list[str], fetched: bool) -> bool:
        if self.broken(self.folder(branch)):
            if self.stray(branch):
                with self.allocation():
                    if self.stray(branch):
                        self.purge(branch)
                        results.append(msg("workspace_record_dropped", branch))
                return fetched
            pull = self.merged(branch)
            if not pull:
                return fetched
            if not fetched:
                git("fetch", "--prune", "origin", cwd=self.root, auth=True)
            self.cleanup(branch, observed=pull, fetched=True)
            return True
        data = self.load(branch)
        path = Path(data["path"])
        if path.exists() and self.primary(path) and self.holder(branch):
            return fetched
        number = data.get("change")
        if not number:
            if self.abandoned(data):
                with self.allocation():
                    if (self.record(branch).is_file() and self.abandoned(self.load(branch))
                            and not git("ls-remote", "--heads", "origin", "refs/heads/" + branch, cwd=self.root, auth=True)):
                        self.purge(branch)
                        results.append(msg("workspace_record_dropped", branch))
                return fetched
            if git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + branch, cwd=self.root, check=False):
                opened = self.open_changes(branch)
                if len(opened) == 1:
                    with self.allocation():
                        if self.record(branch).is_file():
                            current = self.load(branch)
                            current["change"] = opened[0].number
                            self.save(current)
            return fetched
        pull = forge.change(number)
        with self.allocation():
            if not self.record(branch).is_file():
                return fetched
            current = self.load(branch)
            released = self.released(current, pull)
        if released:
            return self.reap_folder(branch, results, fetched)
        if pull and pull.state == "merged":
            if self.vacated(path, branch):
                with self.allocation():
                    current = self.load(branch) if self.record(branch).is_file() else {}
                    if current and not self.unfinished(branch):
                        self.purge(branch)
                        results.append(msg("workspace_record_merged", number, branch))
                return fetched
            if not fetched:
                git("fetch", "--prune", "origin", cwd=self.root, auth=True)
            self.cleanup(branch, observed=pull, fetched=True)
            return True
        return fetched

    def reap(self) -> list[str]:
        git("worktree", "prune", cwd=self.root)
        results, fetched = [], False
        for folder in self.folders():
            branch = folder.relative_to(self.directory).as_posix()
            if self.releasing(branch):
                continue
            try:
                fetched = self.reap_folder(branch, results, fetched)
            except forge.ForgeUnavailable as error:
                results.append(msg("workspace_forge_offline", error))
                break
            except (Blocked, GitError, OSError, ValueError, KeyError, forge.ForgeError) as error:
                if folder.is_dir():
                    results.append(str(error))
        return results


def check_local(root: Path, message: str = "") -> dict | None:
    runner = os.environ.get("HARNESS_TASK_BRANCH")
    if os.environ.get("HARNESS_TASK_DETACHED") and not runner:
        return None
    branch = git("branch", "--show-current", cwd=root)
    workspace = Workspace(root)
    if not (workspace.record(branch).is_file() if branch else workspace.holds(root)):
        if not runner:
            return None
        if branch:
            raise Blocked(msg("workspace_unassigned", branch))
    data = workspace.validate(root)
    if os.environ.get("HARNESS_TASK_BRANCH", branch) != branch:
        raise Blocked(msg("workspace_branch_invalid", branch))
    if message:
        git("interpret-trailers", "--in-place", "--if-exists", "replace", "--trailer", "Task-Branch: " + data["branch"], message, cwd=root)
    return data


def inherited_commits(root: Path, base: str, branches: set[str]) -> set[str]:
    heads = set()
    for branch in sorted(branches):
        for number in forge.merged_changes(branch):
            pull = forge.change(number)
            if (not pull or pull.state != "merged" or pull.cross_repo or pull.head != branch
                    or not pull.merge_sha or not pull.head_sha
                    or git("merge-base", pull.merge_sha, base, cwd=root, check=False) != pull.merge_sha):
                continue
            if not git("rev-parse", "--verify", "--quiet", pull.head_sha + "^{commit}", cwd=root, check=False):
                git("fetch", "--quiet", "--no-tags", "origin", pull.fetch_ref, cwd=root, auth=True)
                if not git("rev-parse", "--verify", "--quiet", pull.head_sha + "^{commit}", cwd=root, check=False):
                    continue
            heads.add(pull.head_sha)
    return set(git("log", "--no-merges", "--format=%H", *sorted(heads), "--not", base, cwd=root).splitlines()) if heads else set()


def check_ci(root: Path, base: str, branch: str) -> None:
    if not branch or branch.startswith("release/"):
        return
    entries = commits(root, base + "..HEAD")
    foreign = {marks[0] for _, _, marks in entries if len(marks) == 1 and marks[0] != branch}
    inherited = inherited_commits(root, base, foreign) if foreign else set()
    for sha, body, marks in entries:
        if branch not in marks and sha in inherited:
            continue
        if marks and marks != [branch]:
            raise Blocked(msg("workspace_ci_invalid", branch))
