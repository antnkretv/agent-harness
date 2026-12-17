#!/usr/bin/env python3
"""Правила приемки задачи: из базы, а если в базе нет harness - из ветки со строкой сведения.

База с harness держит правила на время задачи, правка их в ветке не действует. В CI правила ветки не берутся:
там база без harness по-прежнему останавливает аудит.

    python3 .harness/tests/base-rules.py
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
for name in ("CI", "GITHUB_ACTIONS", "GITLAB_CI"):
    os.environ.pop(name, None)
import script_paths  # noqa: E402,F401
import facts_review  # noqa: E402
import pipeline_state  # noqa: E402
import review_evidence  # noqa: E402
from ci_common import BASE_BRANCH, msg  # noqa: E402
from task_workspace import Workspace  # noqa: E402

sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts" / "pipeline"))
import pipeline_cli  # noqa: E402
from pipeline_state import Blocked  # noqa: E402

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


def git(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
                          input=stdin).stdout.strip()


def read(base: str, name: str):
    said = io.StringIO()
    with contextlib.redirect_stderr(said):
        try:
            found = pipeline_state.base_manifest(base, name)
        except Blocked:
            found = None
    return found, said.getvalue()


print("base-rules.py - правила приемки задачи по базе:")
empty = git("hash-object", "-t", "tree", "-w", "--stdin", stdin="")
bare = git("commit-tree", empty, "-m", "chore: до установки")
manifest = ROOT / ".harness" / "project" / "manifest.json"
own = json.loads(manifest.read_text(encoding="utf-8"))

pipelines, said = read(bare, "methodology.json")
report("база без harness: методология из ветки и сведение", (True, True),
       (pipelines is not None and "change" in pipelines["pipelines"], bare in said))
project, _ = read(bare, "project/manifest.json")
report("база без harness: манифест из ветки", own["project"]["name"], (project or {}).get("project", {}).get("name"))

with tempfile.TemporaryDirectory() as folder:
    index = {**os.environ, "GIT_INDEX_FILE": str(Path(folder) / "index")}
    subprocess.run(["git", "read-tree", "HEAD"], cwd=ROOT, env=index, check=True)
    subprocess.run(["git", "rm", "-q", "--cached", ".harness/project/manifest.json", ".harness/ah.py"], cwd=ROOT, env=index, check=True)
    tree = subprocess.run(["git", "write-tree"], cwd=ROOT, env=index, capture_output=True, text=True, check=True).stdout.strip()
partial = git("commit-tree", tree, "-p", "HEAD", "-m", "chore: база без манифеста")
report("база с harness без файла правил: ветка их не задает", (None, ""), read(partial, "project/manifest.json"))

kept = manifest.read_bytes()
try:
    manifest.write_text(json.dumps({**own, "project": {**own["project"], "name": "edited-in-branch"}}, ensure_ascii=False), encoding="utf-8")
    project, said = read("HEAD", "project/manifest.json")
    report("база с harness: правило из базы, правка ветки не действует", (own["project"]["name"], ""),
           ((project or {}).get("project", {}).get("name"), said))
finally:
    manifest.write_bytes(kept)

report("база без harness: хэш правил ревью - по ветке, без отказа", review_evidence.policy_hash(""), review_evidence.policy_hash(bare))

head = git("rev-parse", "HEAD")
said = io.StringIO()
with contextlib.redirect_stderr(said):
    forks = (Workspace(ROOT).harnessed_fork("origin/bare", bare), Workspace(ROOT).harnessed_fork("origin/main", head))
report("копия задачи при базе без harness идет от головы с ним, при базе с ним - от базы", (head, head, True),
       (*forks, "origin/bare" in said.getvalue() and "origin/main" not in said.getvalue()))

seen = []
kept_default, facts_review.task_default = facts_review.task_default, lambda base, key: seen.append(base) or sys.exit(0)
kept_argv, sys.argv = sys.argv, ["pipeline-run.py", "check-ready", "change"]
try:
    with contextlib.suppress(SystemExit):
        pipeline_cli.main()
finally:
    facts_review.task_default, sys.argv = kept_default, kept_argv
report("база по умолчанию - ветка из настроек с одним origin/", [BASE_BRANCH], seen)

reference = "refs/remotes/" + BASE_BRANCH
kept_ref = subprocess.run(["git", "rev-parse", "--verify", "--quiet", reference], cwd=ROOT, capture_output=True, text=True).stdout.strip()
git("update-ref", reference, head)
try:
    planned = subprocess.run([sys.executable, str(ROOT / ".harness/kit/scripts/pipeline/pipeline-run.py"), "plan", "change"], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    report("plan без --base при базе с harness берет правила из базы без сведения", (0, False),
           (planned.returncode, msg("runtime_base_unharnessed", "@").partition("@")[0] in planned.stderr))
finally:
    git("update-ref", reference, kept_ref) if kept_ref else git("update-ref", "-d", reference)

pipeline_state.branch_rules.cache_clear()
review_evidence.policy_hash.cache_clear()
os.environ["CI"] = "true"
try:
    report("в CI база без harness по-прежнему останавливает аудит", (None, ""), read(bare, "methodology.json"))
    with contextlib.suppress(RuntimeError):
        review_evidence.policy_hash(bare)
        report("в CI хэш правил ревью без базы с harness отказывает", True, False)
finally:
    os.environ.pop("CI")

print()
if failed:
    print(f"base-rules: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"base-rules: {checked} проверок пройдено")
