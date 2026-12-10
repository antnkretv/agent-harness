from __future__ import annotations

import argparse
import filecmp
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from platform_messages import msg

SKILLS = ".agents/skills"
RULES = ".agents/rules"
ADAPTERS = ((".claude", ".md", True), (".cursor", ".mdc", False))
AGENT_FOLDERS = {"agents/claude-code": ".claude", "agents/codex": ".codex", "agents/cursor": ".cursor"}
RULE_FOLDERS = tuple(f"{folder}/rules" for folder in sorted(AGENT_FOLDERS.values()))


def linked(path: str | os.PathLike[str]) -> bool:
    try:
        found = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(found.st_mode) or bool(getattr(found, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def glob_pattern(pattern: str) -> str:
    found, index = "", 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            found, index = found + "(?:.*/)?", index + 3
        elif pattern.startswith("**", index):
            found, index = found + ".*", index + 2
        elif pattern[index] == "*":
            found, index = found + "[^/]*", index + 1
        elif pattern[index] == "?":
            found, index = found + "[^/]", index + 1
        elif pattern[index] == "{" and "}" in pattern[index:]:
            end = pattern.index("}", index)
            found += "(?:" + "|".join(glob_pattern(part) for part in pattern[index + 1:end].split(",")) + ")"
            index = end + 1
        else:
            found, index = found + re.escape(pattern[index]), index + 1
    return found


def glob_matches(pattern: str, path: str) -> bool:
    pattern = pattern.strip().removeprefix("./")
    if pattern.endswith("/"):
        pattern += "**"
    expression = re.compile(glob_pattern(pattern))
    return bool(expression.fullmatch(path) or ("/" not in pattern and expression.fullmatch(path.rsplit("/", 1)[-1])))


def chosen_folders(paths) -> set[str]:
    return {folder for module, folder in AGENT_FOLDERS.items() if module in paths}


def agent_folders(root: Path) -> set[str]:
    from manifest import modules_at

    return chosen_folders(modules_at(str(root)))


def ignore_lines(paths) -> str:
    chosen = chosen_folders(paths)
    return "".join(f"/{folder}/skills\n" * skills + f"/{folder}/rules/\n" for folder, _, skills in ADAPTERS if folder in chosen)


def rule_files(root: Path) -> list[Path]:
    found = []
    for walked, folders, names in os.walk(root / RULES) if (root / RULES).is_dir() else ():
        folders[:] = sorted(name for name in folders if not linked(os.path.join(walked, name)))
        found += [Path(walked, name) for name in sorted(names) if name.endswith(".md")
                  and os.path.isfile(os.path.join(walked, name))]
    return found


def wanted(root: Path) -> dict[Path, Path]:
    rules = rule_files(root)
    chosen = agent_folders(root)
    links = {}
    for folder, suffix, skills in ADAPTERS:
        if folder not in chosen:
            continue
        if skills and (root / SKILLS).is_dir():
            links[root / folder / "skills"] = root / SKILLS
        for rule in rules:
            place = rule.parent.relative_to(root / RULES)
            links[root / folder / "rules" / place / (rule.stem + suffix)] = rule
    return links


def tracked_rules(root: Path) -> set[str]:
    from git_command import GitError, git_run

    try:
        found = git_run("ls-files", "-z", "--", *RULE_FOLDERS, cwd=str(root)).stdout
    except GitError as error:
        raise OSError(str(error)) from None
    return {path for path in found.split("\0") if path}


def current(link: Path, target: Path) -> bool:
    if not link.exists():
        return False
    return os.path.samefile(link, target) or (os.name == "nt" and link.is_file() and not linked(link)
                                              and target.is_file() and filecmp.cmp(link, target, shallow=False))


def place(link: Path, target: Path) -> None:
    try:
        os.symlink(os.path.relpath(target, link.parent), link, target_is_directory=target.is_dir())
    except OSError:
        if os.name != "nt":
            raise
        if not target.is_dir():
            if os.path.realpath(target) == os.path.abspath(target):
                os.link(target, link)
            else:
                shutil.copy2(target, link)
            return
        done = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
                              capture_output=True, text=True, errors="replace")
        if done.returncode:
            raise OSError(done.stderr.strip() or done.stdout.strip()) from None


def make(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        place(link, target)
    except OSError:
        if not current(link, target):
            raise


def stale(root: Path, keep: set[Path]) -> list[Path]:
    own, found, chosen = tracked_rules(root), [], agent_folders(root)
    for folder, suffix, _ in ADAPTERS:
        rules = root / folder / "rules"
        for walked, folders, names in os.walk(rules) if rules.is_dir() and not linked(rules) else ():
            folders[:] = [name for name in folders if not linked(os.path.join(walked, name))]
            found += [Path(walked, name) for name in names if name.endswith(suffix) and Path(walked, name) not in keep
                      and Path(walked, name).relative_to(root).as_posix() not in own
                      and (folder in chosen or linked(Path(walked, name)))]
    return found


def into(link: Path, root: Path) -> bool:
    return linked(link) and Path(os.path.realpath(link)).is_relative_to(Path(os.path.realpath(root / ".agents")))


def drop(link: Path) -> None:
    if os.name == "nt" and link.is_dir():
        os.rmdir(link)
    else:
        link.unlink()


def retire(root: Path) -> None:
    chosen = agent_folders(root)
    for folder, _, _ in ADAPTERS:
        if folder in chosen:
            continue
        skills = root / folder / "skills"
        if into(skills, root):
            drop(skills)
        rules = root / folder / "rules"
        for walked, _, names in os.walk(rules) if rules.is_dir() and not linked(rules) else ():
            for name in names:
                if into(Path(walked, name), root):
                    Path(walked, name).unlink()


def ensure(root: Path) -> None:
    retire(root)
    links = wanted(root)
    tops = {root / folder / "rules" for folder, _, _ in ADAPTERS}
    for path in stale(root, set(links)):
        path.unlink(missing_ok=True)
        folder = path.parent
        while folder not in tops and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    for link, target in links.items():
        if link.exists() or linked(link):
            if current(link, target):
                continue
            if link.is_dir() and not linked(link):
                raise OSError(msg("agent_links_occupied", link.relative_to(root)))
            link.unlink(missing_ok=True)
        make(link, target)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    root = Path(parser.parse_args().root)
    try:
        ensure(root)
    except OSError as error:
        print(msg("agent_links_failed", error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
