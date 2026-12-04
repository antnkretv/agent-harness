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
PIECES = re.compile(r"&>>|&>|>>|>\||>&|<&|<>|<<<|<<-|<<|>|<|&&|\|\||;;|\|&|[;|&()\n]")
KEYWORDS = {"if", "then", "do", "else", "elif", "while", "until", "function", "{", "}", "!", "coproc"}
# Обертка и ее опции со значением: команда - первое слово после опций.
WRAPPERS = {
    "sudo": {"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-T", "-U", "--user", "--group", "--close-from",
             "--chdir", "--host", "--prompt", "--role", "--type", "--command-timeout", "--other-user"},
    "doas": {"-u", "-C"},
    "env": {"-u", "-C", "--unset", "--chdir"},
    "nice": {"-n", "--adjustment"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "xargs": {"-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s", "--arg-file", "--delimiter", "--max-args",
              "--max-lines", "--max-procs", "--replace", "--eof", "--max-chars", "--process-slot-var"},
    "time": {"-f", "-o", "--format", "--output"},
    "exec": {"-a"},
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "ionice": {"-c", "-n", "-p", "-P", "-u", "--class", "--classdata", "--pid", "--pgid", "--uid"},
    "flock": {"-w", "-E", "--wait", "--timeout", "--conflict-exit-code"},
    "command": set(),
    "builtin": set(),
    "nohup": set(),
    "setsid": set(),
    "chronic": set(),
    "busybox": set(),
}
# Обертка, у которой перед командой стоит одно позиционное слово: длительность или файл блокировки.
WRAPPER_OPERAND = {"timeout", "flock"}
# Опция обертки, значение которой - строка команды shell.
WRAPPER_CODE = {"env": ("-S", "--split-string"), "flock": ("-c", "--command")}
WRITERS = {"tee", "mv", "cp", "rm", "ln", "install", "truncate", "rsync", "unlink", "shred", "touch", "sponge", "ed"}
PATH_FILTERS = {"rsync": {"--exclude", "--include", "--filter", "-f"}, "apply": {"--exclude", "--include"}}
IN_PLACE = {"sed": "efl", "gsed": "efl", "perl": "MmIxeE"}
GIT_WRITERS = {"checkout", "checkout-index", "restore", "mv", "rm", "stash"}
STASH_WRITERS = {"push"}
GIT_PATCHES = {"apply", "am"}
APPLY_READS = {"--stat", "--numstat", "--summary", "--check"}
GIT_OPTION_ARGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
SHELL_CODE = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
INTERPRETER = re.compile(r"^(?:python[\d.]*|pypy[\d.]*|node|nodejs|deno|bun|ruby|perl|php)$")
CODE_WRITE = re.compile(r"(?<!stdout\.)(?<!stderr\.)write|unlink|remove|rmtree|rename|os\.replace|shutil|truncate"
                        r"|symlink|(?<!is)link\(|link_to|appendFile|rmSync|copyFile|file_put_contents|\.touch\("
                        r"|system\(|subprocess|popen|spawn|exec\w*\("
                        r"|open\([^)]*,\s*['\"][wax+]|mode\s*=\s*['\"][wax+]|['\"]\+?>")
FIND_OUTPUTS = {"-fprint", "-fprint0", "-fprintf", "-fls"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
SUBSTITUTION = re.compile(r"(?<!\\)\$\(([^()]*)\)|(?<!\\)`((?:[^`\\]|\\.)*)`")
PROCESS = re.compile(r"(?<!\\)[<>]\(([^()]*)\)")
HEREDOC = re.compile(r"<<(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|\\?([A-Za-z_][^\s;&|<>()'\"]*))")
HEREDOC_MARK = "__human_files_heredoc_{}__"
PLACEHOLDER = re.compile(HEREDOC_MARK.format(r"(\d+)"))
PATCHING = re.compile(r"\b(?:apply|patch)\b|\bgit\b.*\bam\b")
DIFF_PATH = re.compile(r"^(?:diff --git|---|\+\+\+|rename from|rename to|copy from|copy to) (.+)$", re.MULTILINE)
PATHSPEC_MAGIC = re.compile(r"^:(?:\([^)]*\)|[/!^]*)")
PATHSPEC_EXCLUDE = re.compile(r"^:(?:[/]*[!^]|\([^)]*\bexclude\b)")
DEPTH = 4


class Guard:
    def __init__(self, cwd: str) -> None:
        self.cwd = cwd or os.getcwd()
        # Каталоги, от которых читаются файлы патчей: исходный и названные cd, git -C и patch -d. Набор
        # только растет: порядок команд и подоболочки не важны, лишний каталог дает лишь лишнюю сверку.
        self.bases = [self.cwd]
        # Тела heredoc всего вызова: метка тела во вложенной команде ссылается на этот же список.
        self.bodies: list[tuple[str, bool]] = []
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
        if PATHSPEC_EXCLUDE.match(path):
            return False
        name = PATHSPEC_MAGIC.sub("", path).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        return name in PROTECTED or (name.lower() in FOLDED and self.fold())

    def path(self, path: str) -> bool:
        full = os.path.join(self.cwd, path)
        return self.name(path) or (os.path.islink(full) and self.name(os.path.realpath(full)))

    def word(self, word: str) -> bool:
        return any(self.path(part) for part in {word, word.split("=", 1)[-1]} if part)

    @staticmethod
    def mentions(text: str) -> bool:
        """Имя ищется и разорванным кавычками или экранированием: READ''ME.md."""
        lowered = re.sub(r"[\\'\"]", "", text).lower()
        return any(name in lowered for name in FOLDED)

    def code(self, text: str) -> bool:
        return self.mentions(text) and bool(CODE_WRITE.search(text))

    def diff(self, text: str) -> bool:
        """Пути заголовков патча; git берет в кавычки путь с особыми символами: "a/\\320\\264/README.md"."""
        return any(self.name(part.strip('"').removeprefix("a/").removeprefix("b/"))
                   for line in DIFF_PATH.findall(text) for part in line.split() if part != "/dev/null")

    def patched(self, hit: str | None, files: list[str], stdin: list[str]) -> bool:
        return bool(hit) or any(self.diff(body) for body in stdin) or any(self.patch_file(f) for f in files)

    def enter(self, folder: str) -> None:
        if len(self.bases) < 32:
            self.bases += [os.path.join(base, folder) for base in self.bases]

    def patch_file(self, word: str) -> bool:
        for base in self.bases:
            try:
                with open(os.path.join(base, word), encoding="utf-8", errors="replace") as stream:
                    if self.diff(stream.read(16 * 1024 * 1024)):
                        return True
            except OSError:
                continue
        return False

    def shell(self, command: str, depth: int = 0) -> str | None:
        """Причина отказа для команды shell или None."""
        whole = command + "".join("\n" + self.bodies[int(n)][0] for n in PLACEHOLDER.findall(command))
        if not (self.mentions(whole) or PATCHING.search(whole)):
            return None
        if depth > DEPTH:
            return "вложенность команды глубже разбора" if self.mentions(whole) else None
        known = len(self.bodies)
        text = prepare(command, self.bodies)
        # $(...) и `...` раскрываются и в двойных кавычках, <(...) и >(...) - только вне кавычек.
        found = sorted([*SUBSTITUTION.finditer(quotes_blanked(text, "'")),
                        *PROCESS.finditer(quotes_blanked(text, "'\""))], key=lambda f: f.start())
        found = [f for i, f in enumerate(found) if i == 0 or f.start() >= found[i - 1].end()]
        nested = [text[f.start(g):f.end(g)].replace("\\`", "`") if f.re is SUBSTITUTION and g == 2
                  else text[f.start(g):f.end(g)] for f in found for g in range(1, f.re.groups + 1)
                  if f.group(g) is not None]
        nested += [f.group(1) or f.group(2) or "" for body, expands in self.bodies[known:] if expands
                   for f in SUBSTITUTION.finditer(body)]
        for code in nested:
            problem = self.shell(code, depth + 1)
            if problem:
                return problem
        for f in reversed(found):
            text = text[:f.start()] + " __human_files_substitution__ " + text[f.end():]
        try:
            tokens = tokenize(text)
        except ValueError:
            return "команду с защищенным именем не удалось разобрать" if self.mentions(whole) else None
        segment: list[str] = []
        stdin: list[str] = []
        inputs: list[str] = []
        index = 0
        while index < len(tokens):
            token = tokens[index]
            following = tokens[index + 1] if index + 1 < len(tokens) else ""
            if not PIECES.fullmatch(token):
                segment.append(token)
            elif ">" in token:
                if self.word(following):
                    return f"перенаправление в {following}"
                index += 1
            elif "<" in token:
                heredoc = PLACEHOLDER.fullmatch(following)
                if heredoc:
                    stdin.append(self.bodies[int(heredoc.group(1))][0])
                elif token == "<<<":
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
        words = unwrap(words)
        if not words:
            return None
        name, args = os.path.basename(words[0]), words[1:]
        if name == "cd" and args and args[-1] != "-":
            self.enter(args[-1])
        if name == "rsync":
            args = without_filters(args, PATH_FILTERS["rsync"])
        hit = next((a for a in args if self.word(a)), None)
        if name in WRITERS and hit:
            return f"{name} {hit}"
        if name == "dd" and any(a.startswith("of=") and self.path(a[3:]) for a in args):
            return "dd of="
        edited = next((a for a in edited_files(name, args) if self.word(a)), None) if name in IN_PLACE else None
        if edited and any(in_place(a, IN_PLACE[name]) for a in args):
            return f"{name} -i {edited}"
        if name in {"awk", "gawk"} and hit and {"inplace", "-iinplace", "--include=inplace"}.intersection(args):
            return f"{name} -i inplace {hit}"
        if name == "find":
            return self.find(args, hit, depth)
        if name == "git":
            return self.git(args, stdin, inputs)
        if name == "patch":
            outputs = option_values(args, "-o", "--output")
            if outputs:
                return "patch -o в защищенный файл" if any(self.path(o) for o in outputs) else None
            for folder in option_values(args, "-d", "--directory"):
                self.enter(folder)
            files = [a for a in args if not a.startswith("-")] + inputs + option_values(args, "-i", "--input")
            return "patch затрагивает защищенный файл" if self.patched(hit, files, stdin) else None
        if name in SHELLS or name == "eval":
            flag = next((i for i, a in enumerate(args) if SHELL_CODE.match(a)), None)
            code = [a for a in args[flag + 1:] if a != "--"][:1] if flag is not None else []
            nested = code if name in SHELLS else []
            nested += [" ".join(args)] if name == "eval" else []
            nested += stdin if name in SHELLS and all(a.startswith("-") for a in args) else []
            for code in nested:
                problem = self.shell(code, depth + 1)
                if problem:
                    return problem
        if INTERPRETER.match(name) and (any(self.code(a) for a in args) or any(self.code(body) for body in stdin)):
            return f"код {name} пишет в защищенный файл"
        return None

    def find(self, args: list[str], hit: str | None, depth: int) -> str | None:
        if hit and "-delete" in args:
            return f"find -delete {hit}"
        if any(args[i] in FIND_OUTPUTS and self.word(args[i + 1]) for i in range(len(args) - 1)):
            return "find -fprint в защищенный файл"
        for index, word in enumerate(args):
            if hit and word in FIND_EXEC:
                tail = args[index + 1:]
                end = next((i for i, w in enumerate(tail) if w in {";", "+"}), len(tail))
                problem = self.segment([hit if w == "{}" else w for w in tail[:end]], [], [], depth)
                if problem:
                    return f"find {word} {problem}"
        return None

    def git(self, args: list[str], stdin: list[str], inputs: list[str]) -> str | None:
        index = 0
        while index < len(args) and args[index].startswith("-"):
            if args[index] == "-C" and index + 1 < len(args):
                self.enter(args[index + 1])
            index += 2 if args[index] in GIT_OPTION_ARGS else 1
        if index >= len(args):
            return None
        sub, rest = args[index], without_filters(args[index + 1:], PATH_FILTERS.get(args[index], set()))
        hit = next((a for a in rest if self.word(a)), None)
        if sub == "stash" and rest and not (rest[0] in STASH_WRITERS or rest[0].startswith("-")):
            return None
        if sub in GIT_WRITERS and hit:
            return f"git {sub} {hit}"
        if sub in GIT_PATCHES and not (APPLY_READS.intersection(rest) and "--apply" not in rest):
            files = [a for a in rest if not a.startswith("-")] + inputs
            return f"git {sub} затрагивает защищенный файл" if self.patched(hit, files, stdin) else None
        return None


def unwrap(words: list[str]) -> list[str]:
    """Снимает присваивания, ключевые слова shell и обертки с их опциями: остается сама команда."""
    while words:
        if ASSIGNMENT.match(words[0]) or words[0] in KEYWORDS:
            words = words[2:] if words[0] == "function" else words[1:]
            continue
        wrapper = os.path.basename(words[0])
        if wrapper not in WRAPPERS:
            return words
        words = words[1:]
        for operand in (wrapper in WRAPPER_OPERAND, False):
            while words and (words[0].startswith("-") or (wrapper == "env" and ASSIGNMENT.match(words[0]))):
                code = option_values(words[:2], *WRAPPER_CODE[wrapper])[:1] if wrapper in WRAPPER_CODE else []
                if code:
                    return ["sh", "-c", code[0]]
                words = words[option_width(words[0], WRAPPERS[wrapper]):]
            words = words[1:] if operand else words
    return words


def option_width(word: str, valued: set[str]) -> int:
    """Сколько слов занимает опция: 2, если значение идет отдельным словом. В связке коротких опций
    значение начинается за первой буквой опции со значением: -iu root - два слова, -uroot - одно."""
    if word in valued:
        return 2
    if word.startswith("--") or not word.startswith("-"):
        return 1
    for position, char in enumerate(word[1:], start=2):
        if "-" + char in valued:
            return 2 if position == len(word) else 1
    return 1


def without_filters(args: list[str], filters: set[str]) -> list[str]:
    """Аргументы без шаблонов путей у фильтров --exclude и --include: шаблон не путь записи."""
    return [a for i, a in enumerate(args) if a.split("=", 1)[0] not in filters
            and (i == 0 or args[i - 1] not in filters)]


def option_values(args: list[str], short: str, long: str) -> list[str]:
    values = [args[i + 1] for i in range(len(args) - 1) if args[i] in {short, long}]
    values += [a[len(short):] for a in args if a.startswith(short) and len(a) > len(short)]
    return values + [a.split("=", 1)[1] for a in args if a.startswith(long + "=")]


def edited_files(name: str, args: list[str]) -> list[str]:
    """Файлы sed и perl без текста программы: замена s/x/README.md/ - не путь записи. Программа - значение
    -e или -f, у perl и связки вроде -pe; без них у sed программа - первый аргумент не-опция. Пустой или
    начатый с точки аргумент сразу за -i у sed - суффикс копии BSD: sed -i '' ..."""
    files: list[str] = []
    script = name != "perl"
    skip = False
    previous = ""
    for word in args:
        bsd_suffix = name != "perl" and previous == "-i" and (not word or word.startswith("."))
        previous = word
        if skip or bsd_suffix:
            skip = False
        elif word in {"-e", "--expression", "-f", "--file"} or (name == "perl" and re.match(r"^-[^-MmIx]*[eE]$", word)):
            skip, script = True, False
        elif word.startswith(("--expression=", "--file=")) or (name != "perl" and word[:2] in {"-e", "-f"}):
            script = False
        elif not word.startswith("-"):
            files.append(word)
    return files[1:] if script else files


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


def prepare(command: str, bodies: list[tuple[str, bool]]) -> str:
    """Один проход с учетом кавычек: склеивает продолжения строк, убирает комментарии и выносит тела
    heredoc в bodies (текст, раскрывает ли shell в нем подстановки). Оператор << без строки-ограничителя
    ниже heredoc не считается."""
    command = command.replace("\\\n", "")
    last: dict[str, int] = {}
    for number, line in enumerate(command.split("\n")):
        last[line] = last[line.lstrip("\t")] = number
    out: list[str] = []
    pending: list[tuple[bool, str, bool]] = []
    quote = ""
    opened = 0
    index = 0
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'":
            out.append(command[index:index + 2])
            index += 2
            continue
        if quote == "'" or (quote == '"' and char not in "<\n\""):
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = "" if char == quote else char
            opened = len(out)
        elif char == "$" and not quote and command[index + 1:index + 2] in ("'", '"'):
            index += 1
            continue
        elif char == "#" and not quote and (not out or out[-1][-1] in " \t\n;&|()<>"):
            end = command.find("\n", index)
            index = len(command) if end < 0 else end
            continue
        elif command.startswith("<<", index) and not command.startswith("<<<", index):
            # heredoc бывает и внутри "$(cat <<'EOF' ... )": так пишут тексты коммитов и PR. В остальном
            # тексте в двойных кавычках << - просто текст.
            found = HEREDOC.match(command, index)
            delimiter = next((g for g in found.groups()[1:] if g is not None), None) if found else None
            substituted = not quote or "$(" in "".join(out[opened:])
            if found and substituted and last.get(delimiter, -1) > command.count("\n", 0, index):
                expands = found.group(4) is not None and command[found.start(4) - 1] != "\\"
                pending.append((found.group(1) == "-", delimiter, expands))
                out.append("<< " + HEREDOC_MARK.format(len(bodies) + len(pending) - 1) + " ")
                index = found.end()
                continue
        elif char == "\n" and pending:
            lines = command[index + 1:].split("\n")
            used = 0
            for tabs, delimiter, expands in pending:
                body: list[str] = []
                while used < len(lines) and (lines[used].lstrip("\t") if tabs else lines[used]) != delimiter:
                    body.append(lines[used])
                    used += 1
                used += 1
                bodies.append(("\n".join(body), expands))
            pending = []
            out.append("\n")
            index += 1 + sum(len(line) + 1 for line in lines[:used])
            continue
        out.append(char)
        index += 1
    return "".join(out)


def quotes_blanked(text: str, kinds: str) -> str:
    """Текст той же длины, где содержимое кавычек из kinds заменено пробелами: подстановки там не ищутся."""
    out = list(text)
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            index += 2
            continue
        if quote in kinds and quote and char != quote:
            out[index] = " "
        elif char in "'\"" and quote in ("", char):
            quote = "" if quote else char
        index += 1
    return "".join(out)


def tokenize(text: str) -> list[str]:
    """Слова и операторы; склеенные shlex операторы вроде ;> или \\n< делятся на отдельные."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    tokens: list[str] = []
    for token in lexer:
        tokens += PIECES.findall(token) if token and all(c in PUNCTUATION for c in token) else [token]
    return tokens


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
    sys.stdout.reconfigure(encoding="utf-8")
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
