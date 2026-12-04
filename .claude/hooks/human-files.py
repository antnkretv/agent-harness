#!/usr/bin/env python3
"""PreToolUse репозитория комплекта: README.md и AGENTS.md в любом каталоге правит только человек.

Отклоняет инструменты правки по пути и типовые записи shell. Что ловится и что нет - MAINTAINING.md,
раздел "Файлы человека"."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys

PROTECTED = ("README.md", "AGENTS.md")
REASON = "README.md и AGENTS.md правит только человек: предложи текст в ответе, файл не меняй"
FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
PUNCTUATION = "();<>|&\n"
WRAPPERS = {"sudo", "env", "command", "builtin", "exec", "nohup", "time", "nice", "xargs", "timeout", "doas"}
WRITERS = {"tee", "mv", "cp", "rm", "ln", "install", "truncate", "dd", "rsync", "unlink", "shred", "touch"}
IN_PLACE = {"sed", "gsed", "perl"}
GIT_WRITERS = {"checkout", "restore", "mv", "rm", "stash"}
GIT_PATCHES = {"apply", "am"}
GIT_OPTION_ARGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
INTERPRETER = re.compile(r"^(?:python[\d.]*|pypy[\d.]*|node|nodejs|deno|bun|ruby|perl|php)$")
CODE_WRITE = re.compile(r"write|unlink|remove|rmtree|rename|os\.replace|shutil|truncate|link|appendFile|rmSync|copyFile"
                        r"|['\"][wax]b?\+?['\"]|['\"]\+?>")
FIND_WRITE = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls"}
HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|\\?([^\s;&|<>()]+))")
DIFF_PATH = re.compile(r"^(?:diff --git|---|\+\+\+|rename from|rename to|copy from|copy to) (.+)$", re.MULTILINE)
PATCHING = re.compile(r"\b(?:apply|am|patch)\b")
PLACEHOLDER = re.compile(r"^__human_files_heredoc_(\d+)__$")


class Guard:
    def __init__(self, cwd: str) -> None:
        self.cwd = cwd or os.getcwd()
        self._fold: bool | None = None

    def fold(self) -> bool:
        """Регистр - как в git: при core.ignorecase readme.md тот же файл, что README.md."""
        if self._fold is None:
            root = os.environ.get("CLAUDE_PROJECT_DIR") or self.cwd
            try:
                done = subprocess.run(["git", "-C", root, "config", "--bool", "core.ignorecase"],
                                      capture_output=True, text=True, timeout=5)
                self._fold = done.stdout.strip() == "true"
            except (OSError, subprocess.SubprocessError):
                self._fold = False
        return self._fold

    def name(self, path: str) -> bool:
        name = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        if name in PROTECTED:
            return True
        return name.lower() in {p.lower() for p in PROTECTED} and self.fold()

    def path(self, path: str) -> bool:
        if self.name(path):
            return True
        full = path if os.path.isabs(path) else os.path.join(self.cwd, path)
        return os.path.islink(full) and self.name(os.path.realpath(full))

    def word(self, word: str) -> bool:
        return any(self.path(part) for part in {word, word.split("=", 1)[-1]} if part)

    @staticmethod
    def mentions(text: str) -> bool:
        lowered = text.lower()
        return any(p.lower() in lowered for p in PROTECTED)

    def code(self, text: str) -> bool:
        return self.mentions(text) and bool(CODE_WRITE.search(text))

    def diff(self, text: str) -> bool:
        return any(self.name(part.removeprefix("a/").removeprefix("b/"))
                   for line in DIFF_PATH.findall(text) for part in line.split() if part != "/dev/null")

    def patch_file(self, word: str) -> bool:
        full = word if os.path.isabs(word) else os.path.join(self.cwd, word)
        try:
            with open(full, encoding="utf-8", errors="replace") as stream:
                return self.diff(stream.read(16 * 1024 * 1024))
        except OSError:
            return False

    def shell(self, command: str, depth: int = 0) -> str | None:
        """Причина отказа для команды shell или None."""
        if depth > 3 or not (self.mentions(command) or PATCHING.search(command)):
            return None
        bodies: list[str] = []
        text = strip_heredocs(command, bodies)
        try:
            tokens = tokenize(text)
        except ValueError:
            return "команду с защищенным именем не удалось разобрать" if self.mentions(command) else None
        segment: list[str] = []
        stdin: list[str] = []
        inputs: list[str] = []
        index = 0
        while index < len(tokens):
            token = tokens[index]
            following = tokens[index + 1] if index + 1 < len(tokens) else ""
            if token and all(char in PUNCTUATION for char in token):
                if ">" in token and "\n" not in token:
                    if self.word(following):
                        return f"перенаправление в {following}"
                    index += 2
                    continue
                if "<" in token and "\n" not in token:
                    found = PLACEHOLDER.match(following)
                    if found:
                        stdin.append(bodies[int(found.group(1))])
                    elif token.endswith("<<<"):
                        stdin.append(following)
                    else:
                        inputs.append(following)
                    index += 2
                    continue
                problem = self.segment(segment, stdin, inputs, depth)
                if problem:
                    return problem
                segment, stdin, inputs = [], [], []
            elif token.startswith("#"):
                while index + 1 < len(tokens) and "\n" not in tokens[index + 1]:
                    index += 1
            else:
                segment.append(token)
            index += 1
        return self.segment(segment, stdin, inputs, depth)

    def segment(self, words: list[str], stdin: list[str], inputs: list[str], depth: int) -> str | None:
        words = [w.lstrip("`") for w in words if w not in {"$", "`"}]
        words = [w for w in words if w]
        while words and (re.match(r"^[A-Za-z_]\w*=", words[0]) or os.path.basename(words[0]) in WRAPPERS):
            wrapper = os.path.basename(words.pop(0))
            while words and wrapper in {"env", "xargs", "timeout", "nice", "sudo", "doas"} \
                    and (words[0].startswith("-") or re.match(r"^[A-Za-z_]\w*=", words[0])
                         or (wrapper == "timeout" and re.match(r"^\d", words[0]))):
                words.pop(0)
        if not words:
            return None
        name = os.path.basename(words[0])
        args = words[1:]
        hit = next((a for a in args if self.word(a)), None)
        if name in WRITERS and hit:
            return f"{name} {hit}"
        if name in IN_PLACE and hit and any(in_place(a) for a in args):
            return f"{name} -i {hit}"
        if name in {"awk", "gawk"} and hit and ("inplace" in args or "-iinplace" in args):
            return f"{name} -i inplace {hit}"
        if name == "find" and hit and FIND_WRITE.intersection(args):
            return f"find с записью для {hit}"
        if name == "git":
            return self.git(args, stdin, inputs)
        if name == "patch":
            files = [a for a in args if not a.startswith("-")] + inputs
            files += [args[i + 1] for i, a in enumerate(args[:-1]) if a == "-i"]
            files += [a.split("=", 1)[1] for a in args if a.startswith("--input=")]
            if hit or any(self.diff(body) for body in stdin) or any(self.patch_file(f) for f in files):
                return "patch затрагивает защищенный файл"
        if name in SHELLS or name == "eval":
            nested = [args[args.index("-c") + 1]] if "-c" in args[:-1] else []
            nested += [" ".join(args)] if name == "eval" else []
            nested += stdin if name in SHELLS and not any(not a.startswith("-") for a in args) else []
            for code in nested:
                problem = self.shell(code, depth + 1)
                if problem:
                    return problem
        if INTERPRETER.match(name) and (any(self.code(a) for a in args) or any(self.code(body) for body in stdin)):
            return f"код {name} пишет в защищенный файл"
        return None

    def git(self, args: list[str], stdin: list[str], inputs: list[str]) -> str | None:
        index = 0
        while index < len(args) and args[index].startswith("-"):
            index += 2 if args[index] in GIT_OPTION_ARGS else 1
        if index >= len(args):
            return None
        sub, rest = args[index], args[index + 1:]
        hit = next((a for a in rest if self.word(a)), None)
        if sub in GIT_WRITERS and hit:
            return f"git {sub} {hit}"
        if sub in GIT_PATCHES:
            files = [a for a in rest if not a.startswith("-")] + inputs
            if hit or any(self.diff(body) for body in stdin) or any(self.patch_file(f) for f in files):
                return f"git {sub} затрагивает защищенный файл"
        return None


def in_place(word: str) -> bool:
    if word.startswith("--"):
        return word.startswith("--in-place")
    return word.startswith("-") and "i" in word.split(".", 1)[0]


def strip_heredocs(command: str, bodies: list[str]) -> str:
    """Тела heredoc выносятся в bodies: в теле - данные, а не команды, и кавычки в нем ломают разбор."""
    lines = command.split("\n")
    kept: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        pending: list[tuple[bool, str]] = []

        def mark(found: re.Match[str]) -> str:
            delimiter = next(g for g in found.groups()[1:] if g is not None)
            pending.append((found.group(1) == "-", delimiter))
            return f"<< __human_files_heredoc_{len(bodies) + len(pending) - 1}__"

        kept.append(HEREDOC.sub(mark, line))
        index += 1
        for tabs, delimiter in pending:
            body: list[str] = []
            while index < len(lines) and (lines[index].lstrip("\t") if tabs else lines[index]) != delimiter:
                body.append(lines[index])
                index += 1
            index += 1
            bodies.append("\n".join(body))
    return "\n".join(kept)


def tokenize(text: str) -> list[str]:
    lexer = shlex.shlex(text, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def verdict(event: dict) -> str | None:
    tool = event.get("tool_name", "")
    data = event.get("tool_input") or {}
    guard = Guard(event.get("cwd", ""))
    if tool in FILE_TOOLS:
        path = data.get("file_path") or data.get("notebook_path") or ""
        return path if path and guard.path(path) else None
    if tool == "Bash":
        return guard.shell(data.get("command", ""))
    return None


def deny(detail: str) -> None:
    json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                      "permissionDecisionReason": f"{REASON} ({detail})"}},
              sys.stdout, ensure_ascii=False)


def main() -> int:
    raw = sys.stdin.read()
    try:
        detail = verdict(json.loads(raw))
    except Exception:
        detail = "хук не разобрал вызов" if Guard.mentions(raw) else None
    if detail:
        deny(detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
