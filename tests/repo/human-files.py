#!/usr/bin/env python3
"""Проба хука .claude/hooks/human-files.py: запись в README.md и AGENTS.md на любом пути отклоняется,
чтение и запись в остальные файлы, в том числе CLAUDE.md, проходят."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / ".claude" / "hooks" / "human-files.py"
TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit", "Bash")

DENIED_PATHS = ("README.md", "AGENTS.md", "/repo/README.md", "payload/AGENTS.md", "docs/README.md",
                "payload/.harness/README.md", "utils/x/AGENTS.md", "C:\\repo\\docs\\README.md")
ALLOWED_PATHS = ("CLAUDE.md", "payload/CLAUDE.md", "MAINTAINING.md", "README.md.bak", "docs/README.markdown",
                 "AGENTS.md/notes.txt", "readme.md")

DENIED_COMMANDS = (
    "echo x > README.md",
    "echo x>>docs/AGENTS.md",
    "printf x 2>&1 >| payload/README.md",
    "echo x &> README.md",
    "cat <<'EOF' > AGENTS.md\nIt's text\nEOF",
    "cat > payload/README.md <<EOF\ntext\nEOF\necho done",
    "echo x | tee -a docs/README.md",
    "sed -i 's/a/b/' AGENTS.md",
    "sed -i.bak -e s/a/b/ docs/README.md",
    "sed --in-place s/a/b/ README.md",
    "perl -pi -e 's/a/b/' README.md",
    "gawk -i inplace '{print}' AGENTS.md",
    "mv notes.md README.md",
    "mv README.md old.md",
    "cp /tmp/x payload/.harness/AGENTS.md",
    "cp README.md /tmp/copy.md",
    "rm -f docs/README.md",
    "ln -sf other.md AGENTS.md",
    "truncate -s 0 README.md",
    "touch utils/AGENTS.md",
    "dd if=/dev/zero of=README.md count=1",
    "find . -name README.md -delete",
    "git checkout HEAD~1 -- README.md",
    "git restore --source=HEAD docs/AGENTS.md",
    "git -C payload mv AGENTS.md OTHER.md",
    "git rm --cached README.md",
    "git stash push -- AGENTS.md",
    "git apply <<'EOF'\ndiff --git a/docs/README.md b/docs/README.md\n--- a/docs/README.md\n+++ b/docs/README.md\nEOF",
    "patch -p1 <<EOF\n--- a/AGENTS.md\n+++ b/AGENTS.md\nEOF",
    "python3 -c \"open('README.md', 'w').write('x')\"",
    "python3 -c \"from pathlib import Path; Path('docs/AGENTS.md').write_text('x')\"",
    "python3 - <<'EOF'\nimport os\nos.remove('AGENTS.md')\nEOF",
    "node -e \"require('fs').writeFileSync('README.md', 'x')\"",
    "bash -c 'echo x > README.md'",
    "eval 'rm AGENTS.md'",
    "cd docs && sudo rm README.md",
    "FOO=1 env BAR=2 rm AGENTS.md",
    "echo ok\nrm README.md",
    "echo $(rm README.md)",
    "ls; echo x > AGENTS.md # заметка",
    "echo 'unbalanced > README.md",
    "git apply AGENTS.patch",
    "echo \"# Title\" > README.md",
    "printf '# x\\n' >> docs/AGENTS.md",
    "git commit -m \"#12 fix\" && rm README.md",
    "bash -c \"echo '# h' > README.md\"",
    "x=\"$(rm README.md)\"",
    "echo \"`rm AGENTS.md`\"",
    "sudo -u root rm README.md",
    "env -u FOO rm AGENTS.md",
    "nice -n 5 rm README.md",
    "timeout -s KILL 5 rm README.md",
    "bash -lc 'rm README.md'",
    "find . -name AGENTS.md -exec rm {} \\;",
    "git stash -- README.md",
    "perl -0777 -pi -e 's/a/b/' AGENTS.md",
    "x=$((1<<2))\nrm README.md",
    "if true; then rm README.md; fi",
    "for f in a; do rm AGENTS.md; done",
    "{ rm README.md; }",
    "! rm README.md",
    "f() { rm AGENTS.md; }; f",
    "coproc rm README.md",
    "echo a\n>README.md",
    "echo a;>/dev/null rm README.md",
    "echo a;</dev/null rm AGENTS.md",
    "echo x | tee >(cat) README.md",
    "rm \\\nREADME.md",
    "echo x > \\\nAGENTS.md",
    "rm READ''ME.md",
    "rm \"README\".md",
    "rm README\\.md",
    "# cat <<EOF\nrm README.md\nEOF",
    "echo '<<EOF ok'\nrm README.md\nEOF",
    "cat <<EOF\n$(rm README.md)\nEOF",
    "bash -c \"bash -c 'bash -c \\\"bash -c \\\\\\\"bash -c rm\\\\\\\\ README.md\\\\\\\"\\\"'\"",
    "find . -fprint README.md -name x",
    "patch -o AGENTS.md src.md fix.patch",
    "patch -p1 -iAGENTS.patch",
    "cd sub && git apply inner.patch",
    "git -C sub apply inner.patch",
    "patch -d sub -p1 < sub/inner.patch",
    "bash -c -- 'rm README.md'",
    "function f { rm README.md; }",
    "rm $'README.md'",
    "stdbuf -o0 rm README.md",
    "flock /tmp/lock rm AGENTS.md",
    "busybox rm README.md",
    "echo x | sponge README.md",
    "git checkout-index -f README.md",
    "python3 -c \"import os; os.system('rm README.md')\"",
    "php -r \"file_put_contents('AGENTS.md', 'x')\"",
    "git commit -m \"$(cat <<EOF\nx\nEOF\n)\" && rm README.md",
    "git -C payload status --short; git apply AGENTS.patch",
    "(cd sub && ls); git apply AGENTS.patch",
    "cd sub && cd - && git apply AGENTS.patch",
    "patch -d sub -p1 --dry-run < /dev/null; patch -p1 < AGENTS.patch",
    "git apply AGENTS.patch && y=$(cd sub && git apply --check x.patch)",
    "env -S 'rm README.md'",
    "flock /tmp/lock -c 'rm README.md'",
    "echo \"$(rm 'README.md')\"",
    "x=$(python3 - <<'EOF'\nopen('README.md', 'w').write('x')\nEOF\n)",
    "x=\"$(bash <<'EOF'\nrm README.md\nEOF\n)\"",
    "bash -c \"bash <<'EOF'\nrm README.md\nEOF\n\"",
    "x=$(cat <<'EOF'\nhi\nEOF\ngit apply AGENTS.patch)",
    "echo `echo \\`rm README.md\\``",
    "env -S'rm README.md'",
    "env --split-string='rm README.md'",
    "flock /tmp/l --command='rm AGENTS.md'",
    "gawk --include=inplace '{print}' README.md",
    "sed -i -e 's/a/b/' -e 's/c/d/' docs/README.md",
    "perl -i -pe 's/OLD/x/' AGENTS.md",
    "git rm ':(literal)README.md'",
    "git checkout -- ':(top)AGENTS.md'",
    "git apply quoted.patch",
    "sudo -iu root rm README.md",
    "sudo -uroot rm README.md",
    "sudo --user root rm AGENTS.md",
    "flock --wait 5 /tmp/l rm README.md",
    "stdbuf --output L rm README.md",
    "sed -i '' 's/a/b/' README.md",
)

ALLOWED_COMMANDS = (
    "cat README.md",
    "grep -n agent AGENTS.md docs/README.md",
    "sed -n '1,20p' README.md",
    "git diff -- README.md AGENTS.md",
    "git log -p -- docs/README.md",
    "git add README.md",
    "head AGENTS.md > /tmp/agents-copy.md",
    "diff <(cat README.md) /tmp/x",
    "python3 -c \"print(open('README.md').read())\"",
    "echo x > CLAUDE.md",
    "sed -i s/a/b/ CLAUDE.md",
    "rm -f docs/notes.md",
    "git checkout develop",
    "git commit -F - <<'EOF'\ndocs: правка\n\nREADME.md не тронут; rm AGENTS.md не выполнялся\nEOF",
    "echo x > notes.md # README.md правит человек",
    "git apply fix.patch",
    "ls docs",
    "git stash show -p -- README.md",
    "perl -Mstrict -ne 'print' README.md",
    "perl -MList::Util=sum -lane 'print' AGENTS.md",
    "find . -name README.md -exec grep -l agent {} +",
    "dd if=README.md of=/tmp/x",
    "echo $# > /tmp/count # README.md",
    "timeout 10 grep -n rm README.md",
    "time grep -c touch AGENTS.md",
    "git ls-files | xargs grep -l mv README.md",
    "env LC_ALL=C grep cp README.md",
    "git apply --stat AGENTS.patch",
    "git apply --check AGENTS.patch",
    "find . -fprint /tmp/out -name README.md",
    "patch -o /tmp/out.md README.md fix.patch",
    "python3 -c \"print(open('README.md').read().count('a'))\"",
    "python3 -c \"import sys; sys.stdout.write(open('README.md').read())\"",
    "python3 -c \"import os; print(os.path.islink('README.md'))\"",
    "cat <<'EOF'\n$(rm README.md)\nEOF",
    "nice " * 30 + "cat README.md",
    "gh pr create --body \"$(cat <<'EOF'\n- отклоняет `echo x > README.md` (см. MAINTAINING.md)\nEOF\n)\"",
    "git commit -m \"$(cat <<'EOF'\nhook: deny $(rm README.md) (x)\nEOF\n)\"",
    "git commit -m \"deny \\`rm README.md\\`\"",
    "git commit -m 'deny `rm README.md` now'",
    "gh pr create --title t --body 'Hook denies `echo x > README.md`.'",
    "gh api repos/o/r/issues -f body='see `rm AGENTS.md` and $(rm README.md)'",
    "y=$(cat README.md - <<'EOF'\nfooter\nEOF\n)",
    "git apply --exclude=README.md fix.patch",
    "git checkout -- . ':!README.md'",
    "sed -i '' 's/old/README.md/' MAINTAINING.md",
    "sed -i .bak -E 's/old/AGENTS.md/' MAINTAINING.md",
    "git commit -m \"hook: catch >(tee README.md) too\"",
    "cat <<'EOF' > /tmp/a\nx\nEOF\ngit commit -m \"README.md: explain <<EOF\"\ngit push",
    "git commit -m \"README.md: use <<EOF\" && cat > /tmp/b <<'EOF'\nbody\nEOF",
    "git stash save README.md",
    "git stash push -- . ':(exclude)AGENTS.md' ':^README.md'",
    "git commit -F - <<\\EOF\nhook: `rm README.md` and $(rm AGENTS.md)\nEOF",
    "sed -i 's/README\\.txt/README.md/' MAINTAINING.md",
    "sed -i -e 's/x/AGENTS.md/' MAINTAINING.md",
    "perl -pi -e 's/OLD/AGENTS.md/' MAINTAINING.md",
    "rsync -a --exclude README.md src/ dst/",
    "rsync -a --exclude=AGENTS.md src/ dst/",
    "cat README.md\n" + "cat <<E\nx\n" * 3000,
)


def run(event: dict, project: str) -> dict | None:
    done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True, text=True,
                          encoding="utf-8", timeout=30, env={**os.environ, "CLAUDE_PROJECT_DIR": project})
    if done.returncode != 0:
        raise AssertionError(f"хук упал: {done.stderr}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def denied(event: dict, project: str) -> bool:
    answer = run(event, project)
    if answer is None:
        return False
    output = answer["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny", answer
    assert "правит только человек" in output["permissionDecisionReason"], answer
    return True


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    problems = []
    count = 0

    def probe(cwd: str, tool: str, data: dict, expected: bool, note: str = "") -> None:
        nonlocal count
        count += 1
        if denied({"tool_name": tool, "tool_input": data, "cwd": cwd}, cwd) != expected:
            problems.append(f"{'не отклонен' if expected else 'отклонен'}{note}: {tool} {json.dumps(data, ensure_ascii=False)}")

    with tempfile.TemporaryDirectory() as cwd:
        subprocess.run(["git", "init", "-q", cwd], check=True)
        # На macOS и Windows git init сам ставит core.ignorecase; пробы ниже ждут регистр Linux.
        subprocess.run(["git", "-C", cwd, "config", "core.ignorecase", "false"], check=True)
        (Path(cwd) / "fix.patch").write_text("--- a/src/x.py\n+++ b/src/x.py\n", encoding="utf-8")
        (Path(cwd) / "AGENTS.patch").write_text("--- a/AGENTS.md\n+++ b/AGENTS.md\n", encoding="utf-8")
        try:
            (Path(cwd) / "link.md").symlink_to("README.md")
            linked = True
        except OSError:
            linked = False
        (Path(cwd) / "quoted.patch").write_text('diff --git "a/\\320\\264/README.md" "b/\\320\\264/README.md"\n',
                                                encoding="utf-8")
        (Path(cwd) / "sub").mkdir()
        (Path(cwd) / "sub" / "inner.patch").write_text("--- a/README.md\n+++ b/README.md\n", encoding="utf-8")
        for path in DENIED_PATHS:
            for tool in TOOLS[:-1]:
                probe(cwd, tool, {"notebook_path" if tool == "NotebookEdit" else "file_path": path}, True)
        for path in ALLOWED_PATHS:
            probe(cwd, "Write", {"file_path": path}, False)
        if linked:
            probe(cwd, "Edit", {"file_path": "link.md"}, True)
        probe(cwd, "Read", {"file_path": "README.md"}, False)
        for command in DENIED_COMMANDS:
            probe(cwd, "Bash", {"command": command}, True)
        for command in ALLOWED_COMMANDS:
            probe(cwd, "Bash", {"command": command}, False)
        subprocess.run(["git", "-C", cwd, "config", "core.ignorecase", "true"], check=True)
        probe(cwd, "Write", {"file_path": "docs/readme.md"}, True, " при core.ignorecase")
        probe(cwd, "Bash", {"command": "rm Agents.md"}, True, " при core.ignorecase")
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    entries = [entry for entry in settings["hooks"].get("PreToolUse", [])
               if any("human-files.py" in hook["command"] for hook in entry["hooks"])]
    if len(entries) != 1 or set(entries[0]["matcher"].split("|")) != set(TOOLS):
        problems.append(f"PreToolUse в .claude/settings.json не подключает хук на {'|'.join(TOOLS)}")
    print("\n".join(problems) or f"human-files: {count} проб, отказы и пропуски верны")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
