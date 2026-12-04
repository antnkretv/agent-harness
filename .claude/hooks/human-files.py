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
FOLDED = {name.lower() for name in PROTECTED}
REASON = "README.md и AGENTS.md правит только человек: предложи текст в ответе, файл не меняй"
FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
PUNCTUATION = "();<>|&\n"
WRAPPERS = {"sudo", "doas", "env", "command", "builtin", "exec", "nohup", "time", "nice", "xargs", "timeout"}
WRITERS = {"tee", "mv", "cp", "rm", "ln", "install", "truncate", "rsync", "unlink", "shred", "touch"}
IN_PLACE = {"sed": "efl", "gsed": "efl", "perl": "MmIxeE"}
GIT_WRITERS = {"checkout", "restore", "mv", "rm", "stash"}
STASH_WRITERS = {"push", "save"}
GIT_PATCHES = {"apply", "am"}
GIT_OPTION_ARGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
SHELL_CODE = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
INTERPRETER = re.compile(r"^(?:python[\d.]*|pypy[\d.]*|node|nodejs|deno|bun|ruby|perl|php)$")
CODE_WRITE = re.compile(r"write|unlink|remove|rmtree|rename|os\.replace|shutil|truncate|link|appendFile|rmSync|copyFile"
                        r"|['\"][wax]b?\+?['\"]|['\"]\+?>")
FIND_WRITE = {"-delete", "-fprint", "-fprintf", "-fls"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
SUBSTITUTION = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|\\?([A-Za-z_][^\s;&|<>()]*))")
HEREDOC_MARK = "__human_files_heredoc_{}__"
PLACEHOLDER = re.compile("^" + HEREDOC_MARK.format(r"(\d+)") + "$")
PATCHING = re.compile(r"\b(?:apply|am|patch)\b")
DIFF_PATH = re.compile(r"^(?:diff --git|---|\+\+\+|rename from|rename to|copy from|copy to) (.+)$", re.MULTILINE)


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
        return name in PROTECTED or (name.lower() in FOLDED and self.fold())

    def path(self, path: str) -> bool:
        full = os.path.join(self.cwd, path)
        return self.name(path) or (os.path.islink(full) and self.name(os.path.realpath(full)))

    def word(self, word: str) -> bool:
        return any(self.path(part) for part in {word, word.split("=", 1)[-1]} if part)

    @staticmethod
    def mentions(text: str) -> bool:
        lowered = text.lower()
        return any(name in lowered for name in FOLDED)

    def code(self, text: str) -> bool:
        return self.mentions(text) and bool(CODE_WRITE.search(text))

    def diff(self, text: str) -> bool:
        return any(self.name(part.removeprefix("a/").removeprefix("b/"))
                   for line in DIFF_PATH.findall(text) for part in line.split() if part != "/dev/null")

    def patched(self, hit: str | None, files: list[str], stdin: list[str]) -> bool:
        return bool(hit) or any(self.diff(body) for body in stdin) or any(self.patch_file(f) for f in files)

    def patch_file(self, word: str) -> bool:
        try:
            with open(os.path.join(self.cwd, word), encoding="utf-8", errors="replace") as stream:
                return self.diff(stream.read(16 * 1024 * 1024))
        except OSError:
            return False

    def shell(self, command: str, depth: int = 0) -> str | None:
        """Причина отказа для команды shell или None."""
        if depth > 3 or not (self.mentions(command) or PATCHING.search(command)):
            return None
        bodies: list[str] = []
        text = strip_comments(strip_heredocs(command, bodies))
        for found in SUBSTITUTION.finditer(text):
            problem = self.shell(found.group(1) or found.group(2) or "", depth + 1)
            if problem:
                return problem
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
            if not all(char in PUNCTUATION for char in token):
                segment.append(token)
            elif "\n" not in token and ">" in token:
                if self.word(following):
                    return f"перенаправление в {following}"
                index += 1
            elif "\n" not in token and "<" in token:
                found = PLACEHOLDER.match(following)
                if found:
                    stdin.append(bodies[int(found.group(1))])
                elif token.endswith("<<<"):
                    stdin.append(following)
                else:
                    inputs.append(following)
                index += 1
            else:
                problem = self.segment(segment, stdin, inputs, depth)
                if problem:
                    return problem
                segment, stdin, inputs = [], [], []
            index += 1
        return self.segment(segment, stdin, inputs, depth)

    def segment(self, words: list[str], stdin: list[str], inputs: list[str], depth: int) -> str | None:
        while words and ASSIGNMENT.match(words[0]):
            words = words[1:]
        if not words:
            return None
        name, args = os.path.basename(words[0]), words[1:]
        if name in WRAPPERS:
            # Опции обертки бывают со значением: команду ищем с каждого слова не-опции.
            for start, word in enumerate(args):
                problem = None if word.startswith("-") else self.segment(args[start:], stdin, inputs, depth)
                if problem:
                    return problem
            return None
        hit = next((a for a in args if self.word(a)), None)
        if name in WRITERS and hit:
            return f"{name} {hit}"
        if name == "dd" and any(a.startswith("of=") and self.path(a[3:]) for a in args):
            return "dd of="
        if name in IN_PLACE and hit and any(in_place(a, IN_PLACE[name]) for a in args):
            return f"{name} -i {hit}"
        if name in {"awk", "gawk"} and hit and ("inplace" in args or "-iinplace" in args):
            return f"{name} -i inplace {hit}"
        if name == "find" and hit:
            return self.find(args, hit, depth)
        if name == "git":
            return self.git(args, stdin, inputs)
        if name == "patch":
            files = [a for a in args if not a.startswith("-")] + inputs
            files += [a.split("=", 1)[1] for a in args if a.startswith("--input=")]
            return "patch затрагивает защищенный файл" if self.patched(hit, files, stdin) else None
        if name in SHELLS or name == "eval":
            flag = next((i for i, a in enumerate(args[:-1]) if SHELL_CODE.match(a)), None)
            nested = [args[flag + 1]] if name in SHELLS and flag is not None else []
            nested += [" ".join(args)] if name == "eval" else []
            nested += stdin if name in SHELLS and all(a.startswith("-") for a in args) else []
            for code in nested:
                problem = self.shell(code, depth + 1)
                if problem:
                    return problem
        if INTERPRETER.match(name) and (any(self.code(a) for a in args) or any(self.code(body) for body in stdin)):
            return f"код {name} пишет в защищенный файл"
        return None

    def find(self, args: list[str], hit: str, depth: int) -> str | None:
        if FIND_WRITE.intersection(args):
            return f"find с записью для {hit}"
        for index, word in enumerate(args):
            if word in FIND_EXEC:
                tail = args[index + 1:]
                end = next((i for i, w in enumerate(tail) if w in {";", "+"}), len(tail))
                problem = self.segment([hit if w == "{}" else w for w in tail[:end]], [], [], depth)
                if problem:
                    return f"find {word} {problem}"
        return None

    def git(self, args: list[str], stdin: list[str], inputs: list[str]) -> str | None:
        index = 0
        while index < len(args) and args[index].startswith("-"):
            index += 2 if args[index] in GIT_OPTION_ARGS else 1
        if index >= len(args):
            return None
        sub, rest = args[index], args[index + 1:]
        hit = next((a for a in rest if self.word(a)), None)
        if sub == "stash" and rest and not (rest[0] in STASH_WRITERS or rest[0].startswith("-")):
            return None
        if sub in GIT_WRITERS and hit:
            return f"git {sub} {hit}"
        if sub in GIT_PATCHES:
            files = [a for a in rest if not a.startswith("-")] + inputs
            return f"git {sub} затрагивает защищенный файл" if self.patched(hit, files, stdin) else None
        return None


def in_place(word: str, valued: str) -> bool:
    """Флаг правки на месте в связке коротких опций; буква опции со значением обрывает связку."""
    if word.startswith("--"):
        return word.startswith("--in-place")
    if not word.startswith("-"):
        return False
    for char in word[1:]:
        if char == "i":
            return True
        if char in valued:
            return False
    return False


def strip_heredocs(command: str, bodies: list[str]) -> str:
    """Тела heredoc выносятся в bodies: в теле - данные, а не команды, и кавычки в нем ломают разбор.
    Оператор без строки-ограничителя ниже heredoc не считается."""
    lines = command.split("\n")
    kept: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        pending: list[tuple[bool, str]] = []

        def mark(found: re.Match[str]) -> str:
            delimiter = next(g for g in found.groups()[1:] if g is not None)
            pending.append((found.group(1) == "-", delimiter))
            return "<< " + HEREDOC_MARK.format(len(bodies) + len(pending) - 1)

        marked = HEREDOC.sub(mark, line)
        index += 1
        found: list[str] = []
        cursor = index
        for tabs, delimiter in pending:
            body: list[str] = []
            while cursor < len(lines) and (lines[cursor].lstrip("\t") if tabs else lines[cursor]) != delimiter:
                body.append(lines[cursor])
                cursor += 1
            if cursor >= len(lines):
                break
            cursor += 1
            found.append("\n".join(body))
        if pending and len(found) == len(pending):
            kept.append(marked)
            bodies.extend(found)
            index = cursor
        else:
            kept.append(line)
    return "\n".join(kept)


def strip_comments(text: str) -> str:
    """Комментарий shell - # в начале слова вне кавычек до конца строки; shlex этого не различает."""
    out: list[str] = []
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            out.append(text[index:index + 2])
            index += 2
            continue
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and (not out or out[-1][-1] in " \t\n;&|()<>"):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        out.append(char)
        index += 1
    return "".join(out)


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
