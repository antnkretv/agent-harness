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
    problems = []
    with tempfile.TemporaryDirectory() as cwd:
        (Path(cwd) / "fix.patch").write_text("--- a/src/x.py\n+++ b/src/x.py\n", encoding="utf-8")
        (Path(cwd) / "AGENTS.patch").write_text("--- a/AGENTS.md\n+++ b/AGENTS.md\n", encoding="utf-8")
        (Path(cwd) / "link.md").symlink_to("README.md")
        cases = [(tool, {key: path}, True) for path in DENIED_PATHS
                 for tool, key in (("Edit", "file_path"), ("Write", "file_path"), ("MultiEdit", "file_path"),
                                   ("NotebookEdit", "notebook_path"))]
        cases += [("Write", {"file_path": path}, False) for path in ALLOWED_PATHS]
        cases += [("Edit", {"file_path": "link.md"}, True), ("Read", {"file_path": "README.md"}, False)]
        cases += [("Bash", {"command": command}, True) for command in DENIED_COMMANDS]
        cases += [("Bash", {"command": "git apply AGENTS.patch"}, True)]
        cases += [("Bash", {"command": command}, False) for command in ALLOWED_COMMANDS]
        subprocess.run(["git", "init", "-q", cwd], check=True)
        for tool, data, expected in cases:
            if denied({"tool_name": tool, "tool_input": data, "cwd": cwd}, cwd) != expected:
                problems.append(f"{'не отклонен' if expected else 'отклонен'}: {tool} {json.dumps(data, ensure_ascii=False)}")
        subprocess.run(["git", "-C", cwd, "config", "core.ignorecase", "true"], check=True)
        folded = [("Write", {"file_path": "docs/readme.md"}), ("Bash", {"command": "rm Agents.md"})]
        cases += [(tool, data, True) for tool, data in folded]
        for tool, data in folded:
            if not denied({"tool_name": tool, "tool_input": data, "cwd": cwd}, cwd):
                problems.append(f"не отклонен при core.ignorecase: {tool} {json.dumps(data, ensure_ascii=False)}")
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    entries = [entry for entry in settings["hooks"].get("PreToolUse", [])
               if any("human-files.py" in hook["command"] for hook in entry["hooks"])]
    if len(entries) != 1 or set(entries[0]["matcher"].split("|")) != set(TOOLS):
        problems.append(f"PreToolUse в .claude/settings.json не подключает хук на {'|'.join(TOOLS)}")
    print("\n".join(problems) or f"human-files: {len(cases)} проб, отказы и пропуски верны")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
