#!/usr/bin/env python3
"""Состав круга ревью: таблица сценариев маршрутизатора.

Маршрутизатор способен снять обязательный проход, а снятый проход автору ждать
не нужно - цена ошибки здесь молчаливо непроверенная работа. Таблица держит его
поведение: отбор по прозе, удержание блокировки, вырождение на непрочитанном
списке файлов, бюджет на текущей голове, счет серии и закрытие прохода апрувом.

    python3 .harness/tests/review-plan.py
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])
runpy.run_path(os.path.join(ROOT, ".harness", "kit", "scripts", "script_paths.py"))
from ci_common import git, methodology
import review_policy as plan
import review_verdict as verdict
import review_local as local
import agent_results as results
from agent_models import Outcome, SessionError
import session_cost
import session_log
import review_inputs
from session_results import session_result

BLOCK = "changes"
OK = "approved"
HEAD = "d0f5e7c1a2b3c4d5e6f708192a3b4c5d6e7f8091"

# Перечня путей здесь нет: таблица, повторяющая манифест, проверяла бы саму себя.
CASES = [
    ("проза круг не поднимает", [], ["docs/features/orders/README.md"], False),
    ("проза и код - поднимает", [], ["docs/README.md", "src/App/Foo.cs"], True),
    ("машинный текст прозой не считается", [], [".agents/skills/ah-develop-issue/SKILL.md"], True),
    ("файл круга прозой не считается", [], [".harness/kit/prompts/review/common.md"], True),
    ("свое исключение прохода", [], ["AGENTS.md"], True),
    ("пустой список файлов - диф непрозаический", [], [], True),
    ("удержание сильнее отбора", [(BLOCK, "aaa1111")], ["docs/README.md"], True),
    ("снятая блокировка отбор не переживает", [(BLOCK, "a"), (OK, "b")], ["docs/README.md"], False),
]

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


def run(marks: list[tuple[str, str]], changed: list[str]) -> tuple[dict, str]:
    return run_rows([(state, f"Ревью архитектуры: {sha}", sha) for state, sha in marks], changed)


def run_rows(rows: list[tuple[str, str, str]], changed: list[str]) -> tuple[dict, str]:
    with contextlib.redirect_stdout(io.StringIO()):
        routes = plan.route([plan.Mark(*row) for row in rows], changed, HEAD)
    decided = {f"run_{item.name}": "true" if item.run else "false" for item in routes}
    return decided, "\n".join(item.stalled for item in routes if item.stalled)


print("review-plan.py - отбор проходов:")
for name, marks, changed, expected in CASES:
    decided, _ = run(marks, changed)
    report(name, "true" if expected else "false", decided.get("run_architecture"))

# Документационный диф оставляет круг одному проходу требований: кода и
# архитектуры в нем нет, а живой документ разбирают именно требования.
decided, _ = run([], ["docs/features/orders/README.md"])
report("проза проход кода снимает", "false", decided.get("run_code"))
report("проза проход требований не снимает", "true", decided.get("run_requirements"))

# Спека - проза отбора: общий с линтом список звал ее машинным текстом.
# Каталога трека тут нет: путь specs/<номер>-слаг падет после его архивации.
decided, _ = run([], [".specify/feature.json", "specs/README.md"])
report("спека прозой считается", "false", decided.get("run_architecture"))
report("спека проход кода снимает", "false", decided.get("run_code"))
report("спека проход требований не снимает", "true", decided.get("run_requirements"))

# Файл поведения агента прозой не становится: правка конституции меняет разбор.
decided, _ = run([], [".specify/memory/constitution.md"])
report("файл поведения прозой не считается", "true", decided.get("run_architecture"))

# Апрув постоянен: новые коммиты прохода с апрувом не поднимают.
decided, _ = run([(OK, "aaa1111")], ["src/App/Foo.cs"])
report("апрув на прошлой голове проход не поднимает", "false", decided.get("run_architecture"))
report("апрув одного прохода соседей не трогает", "true", decided.get("run_code"))

ok_word = verdict.STATE["approve"][1]
block_word = verdict.STATE["changes"][1]

# Отзыв площадка уводит в комментарий, когда учетной записи прогона он запрещен:
# такой апрув удаленный, и проход он закрывает. Локальный разобран ниже.
decided, _ = run_rows([("commented", f"Ревью архитектуры. {ok_word}.", HEAD)],
                      ["src/App/Foo.cs"])
report("удаленный апрув комментарием закрывает проход", "false", decided.get("run_architecture"))

decided, _ = run([(OK, "aaa1111"), (BLOCK, "bbb2222")], ["src/App/Foo.cs"])
report("правки после апрува проход поднимают", "true", decided.get("run_architecture"))

# Вердикт без слова решения и без апрува: отказ остается только от бюджета.
# С апрувом сценарий закрывался бы вторым правилом, и регрессия бюджета
# прошла бы молча.
decided, _ = run_rows([("commented", f"Ревью архитектуры: {HEAD}", HEAD)],
                      ["src/App/Foo.cs"])
report("проход сверх бюджета на этой голове не идет", "false", decided.get("run_architecture"))

decided, _ = run([(OK, HEAD)], ["src/App/Foo.cs"])
report("апрув текущей головы закрывает проход", "false", decided.get("run_architecture"))
marker = next(plan.marker(entry) for entry in plan.passes() if entry["id"] == "architecture")
current = plan.Mark(OK, marker, HEAD, base="base-a", policy="policy-a", task="task-a")
report("другие база, политика и постановка наследуют апрув", OK,
       plan.counts([current], marker, HEAD, "base-b", "policy-b", "task-b")[1])

rounds = [plan.Mark(BLOCK, marker, sha) for sha in ("first", "second")]
report("следующий круг прохода идет от прошлой проверенной головы, застой называет первую голову серии",
       ("second", "first"), plan.counts(rounds, marker, "third")[3:])

series = [(BLOCK, f"sha{n}") for n in range(5)]
_, stalled = run(series, ["src/App/Foo.cs"])
report("серия правок дает сообщение о застое с первой головой серии", True, "sha0" in stalled)

_, stalled = run([(BLOCK, "a"), (OK, "b")] + [(BLOCK, f"sha{n}") for n in range(5)],
                 ["src/App/Foo.cs"])
report("апрув в середине счет серии обнуляет", True, "sha0" in stalled)

# Отказ площадки в запросе правок уводит вердикт в комментарий: удержание держит
# слово в первой строке тела, иначе круг снял бы блокировку без разбора.
decided, _ = run_rows([("commented", f"Ревью архитектуры. {block_word}.", HEAD)], ["src/App/Foo.cs"])
report("правки сверх бюджета не выдают апрув", "false", decided.get("run_architecture"))

# Локальный круг прошлых вердиктов не знает и поднимает все проходы, поэтому его
# апрув выдан не глядя на удержание: закрыть им проход значит потерять находку.
MARK = methodology("tokens.localRound")


def local_head(state: str) -> str:
    """Заголовок локального вердикта, как его видят читатели, у того, кто вердикт пишет.

    Своей копии таблица не держит: разойдясь с публикатором, копия разбирала бы
    вердикт, которого круг уже не пишет.
    """
    stamp = {"SHA": HEAD, "Task": "0" * 64, "Provider": "claude-code"}
    return plan.headline(local.verdict_body({"marker": "Ревью архитектуры"}, MARK, MARK, state, "", stamp,
                                                     session_cost.values({}, None)))


with tempfile.TemporaryDirectory() as folder:
    git("init", "-q", cwd=folder)
    heads = []
    for number in range(3):
        git("-c", "user.name=probe", "-c", "user.email=probe@example.invalid", "commit", "-q", "--allow-empty", "-m", f"c{number}",
            cwd=folder)
        heads.append(git("rev-parse", "HEAD", cwd=folder))
    git("checkout", "-q", "--orphan", "other", cwd=folder)
    git("-c", "user.name=probe", "-c", "user.email=probe@example.invalid", "commit", "-q", "--allow-empty", "-m", "other", cwd=folder)
    rebased = git("rev-parse", "HEAD", cwd=folder)
    rounds = [{"head": heads[0]}, {"head": heads[1]}, {"head": rebased}]
    local.verdicts(rounds, heads[0], ["code"], True)
    local.verdicts(rounds, heads[1], ["code"], True)
    local.verdicts(rounds, heads[1], ["architecture"], True)
    local.verdicts(rounds, rebased, ["code"], True)
    previewed = [{"head": heads[0]}]
    local.verdicts(previewed, heads[0], ["code"], False)
    report("сбор без публикации круг не закрывает: проходы пишет только сбор с --publish", {"head": heads[0]}, previewed[0])
    report("база дельты прохода - голова прошлого круга с его принятым вердиктом из состояния задачи, проход без вердикта - полный дифф",
           ("", heads[0], heads[1], ""),
           (local.round_head(rounds[:1], "code", heads[0], folder), local.round_head(rounds[:2], "code", heads[1], folder),
            local.round_head(rounds, "architecture", heads[2], folder), local.round_head(rounds[:1], "architecture", heads[1], folder)))
    report("круг с головой не из истории текущей пропускается: база - прошлый круг из истории", heads[1],
           local.round_head(rounds, "code", heads[2], folder))

quiet = "".join(f"{number}. неприменимо: дифф не трогает этот класс проверки, доказательств нет\n" for number in range(1, 31))
spoken = quiet + "Суждение: правка ломает обработку пустого ввода."
try:
    results.check_body("probe", spoken)
    fitted = True
except SessionError:
    fitted = False
listed = "1. нет находок\nСуждение:\n" + "".join(f"{number}. довод, который занимает место в пределе суждения\n" for number in range(1, 40))
try:
    results.check_body("probe", listed)
    bypassed = True
except SessionError:
    bypassed = False
report("строки классов не съедают предел суждения, нумерованное суждение в предел входит", (True, False), (fitted, bypassed))
report("прошлое суждение видно следующему кругу без строк классов", "Суждение: правка ломает обработку пустого ввода.",
       review_inputs.without_quiet(spoken.replace("1. неприменимо", "1. Неприменимо")))

head_ok = local_head("approve")
head_block = local_head("changes")

report("решение стоит в хвосте головы - там, где его ищет маршрутизатор", True,
       bool(plan.APPROVE.search(head_ok)) and bool(plan.CHANGES.search(head_block)))
report("локальный вердикт опознан", True, plan.local(head_ok))
report("удаленный вердикт локальным не считается", False, plan.local(f"Ревью архитектуры. {ok_word}."))

decided, _ = run_rows([("commented", head_ok, "aaa1111")], ["src/App/Foo.cs"])
report("локальный апрув проход не закрывает", "true", decided.get("run_architecture"))

decided, _ = run_rows([(BLOCK, "Ревью архитектуры: aaa1111", "aaa1111"),
                       ("commented", head_ok, "bbb2222")], ["src/App/Foo.cs"])
report("локальный апрув удержание не снимает", "true", decided.get("run_architecture"))

decided, _ = run_rows([("commented", head_block, "aaa1111")], ["src/App/Foo.cs"])
report("локальные правки держат", "true", decided.get("run_architecture"))

events = [(entry["id"], "approve", "H1") for entry in plan.passes()]
first, second = plan.passes()[0]["id"], plan.passes()[1]["id"]
events += [(first, "changes", "H2"), (second, "approve", "H2"), (first, "approve", "H3")]
report("правки другого прохода не возвращают снятые апрувы", ("H3", "H2", "H1"),
       tuple(plan.covered(events).get(entry["id"]) for entry in plan.passes()))

code_prompt = Path(ROOT, ".harness", "kit", "prompts", "review", "code.md").read_text(encoding="utf-8")
numbers = results.classes(code_prompt)
answered = "\n".join(f"{number}. нет находок" for number in numbers)
outcome = lambda body: Outcome(structured={"verdict": "approve", "body": body, "comments": []})
report("ответ со строкой на каждый класс принят", True,
       bool(numbers) and results.verdict("claude-code", outcome(answered), numbers=numbers)[0].startswith(answered))
try:
    results.verdict("claude-code", outcome(answered.rsplit("\n", 1)[0]), numbers=numbers)
    refused = ""
except SessionError as error:
    refused = str(error)
report("ответ без строки на класс отклонен с номером класса", True, numbers[-1] in refused)

with tempfile.TemporaryDirectory() as folder:
    work = Path(folder)
    (work / "bin").mkdir()
    (work / "prompt.md").write_text("Классы:\n\n1. первый\n2. второй\n", encoding="utf-8")
    replies = [{"verdict": "approve", "body": "1. нет находок", "comments": []},
               {"verdict": "approve", "body": "1. нет находок\n2. нет находок", "comments": []}]
    read = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "r1", "name": "Read", "input": {"file_path": str(Path(ROOT, "AGENTS.md"))}}]}}
    stub = work / "bin" / "claude"
    stub.write_text("#!" + sys.executable + "\nimport json, sys\nfrom pathlib import Path\n"
                    f"calls = Path({str(work / 'calls')!r})\nsys.stdin.read()\n"
                    "count = int(calls.read_text()) if calls.exists() else 0\ncalls.write_text(str(count + 1))\n"
                    f"replies = {json.dumps(replies, ensure_ascii=False)!r}\n"
                    f"print({json.dumps(read, ensure_ascii=False)!r})\n"
                    "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': '',"
                    " 'structured_output': json.loads(replies)[min(count, 1)]}, ensure_ascii=False))\n",
                    encoding="utf-8")
    stub.chmod(0o755)
    env = {**{name: value for name, value in os.environ.items() if name not in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")},
           "PATH": f"{work / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}", "CI": ""}
    done = subprocess.run([sys.executable, str(Path(ROOT, ".harness", "kit", "scripts", "agent", "agent-run.py")),
                           "--provider", "claude-code", "--mode", "review", "--model", "probe", "--prompt-file",
                           str(work / "prompt.md"), "--log", str(work / "log.jsonl"), "--workdir", ROOT],
                          capture_output=True, text=True, encoding="utf-8", env=env)
    calls = (work / "calls").read_text() if (work / "calls").exists() else "0"
    row = session_result(str(work / "log.jsonl")) or {}
    report("проход без ключа агента идет входом CLI, отклоненный ответ перезапускается один раз и дает вердикт", ("0", "2", False),
           (str(done.returncode), calls, row.get("is_error")))

with tempfile.TemporaryDirectory() as folder:
    work = Path(folder)
    head = work / "head"
    head.mkdir()
    (head / "app.py").write_text("print()\n", encoding="utf-8")
    (work / "input").mkdir()
    (work / "input" / "pr.diff").write_text("", encoding="utf-8")
    prompt, response = work / "code.prompt.md", work / "code.response.md"
    prompt.write_text("Проход code: разбери дифф.\n\n1. первый класс\n", encoding="utf-8")
    reply = "1. нет находок\nVERDICT: approve"
    item = {"id": "code", "prompt": str(prompt), "response": str(response)}
    pass_plan = {"provider": "cursor", "reason": MARK, "head": str(head)}
    stamp = {"SHA": HEAD, "Provider": "cursor", "Task": "0" * 64, "Round": "1", "Reason": "direct"}
    entry = {"id": "code", "marker": "Ревью кода"}
    alone = local.answer(entry, item, pass_plan, MARK, "", str(work), stamp, {})
    response.write_text(reply + "\n", encoding="utf-8")
    manual = local.answer(entry, item, pass_plan, MARK, "", str(work), stamp, {})
    answers = {str(response): session_log.answer_digest(reply)}
    joined = local.answer(entry, item, pass_plan, MARK, "", str(work), stamp, answers)
    report("проход локального круга агента без журнала: без ответа и с файлом, записанным не через --answer -, вердикта нет, с ответом есть",
           ("", "", "approve"), (alone.get("state"), manual.get("state"), joined.get("state") or joined.get("problem")))
    wider = work / "wide.prompt.md"
    wider.write_text(prompt.read_text(encoding="utf-8") + "2. второй класс\n", encoding="utf-8")
    uncovered = local.answer(entry, {**item, "prompt": str(wider)}, pass_plan, MARK, "", str(work), stamp, answers)
    report("ответ прохода локального круга без строки на класс отклонен с номером класса", ("", True),
           (uncovered.get("state"), "2" in uncovered.get("problem", "")))

import facts_change
import facts_review
from types import SimpleNamespace

unopened = SimpleNamespace(pull=None, state={"rounds": [], "session": "s"}, head=HEAD, data={"base": "main"})
report("шаг PR без запроса открывает черновой PR", "draft", getattr(facts_change.opened(unopened, {}, {}), "variant", ""))
readied = SimpleNamespace(pull=SimpleNamespace(draft=False, body="", number=7), state={"rounds": [{"head": HEAD}], "session": "s"},
                          head=HEAD, data={"base": "main"})
report("ручной Ready посреди конвейера не возвращает шаг PR и не закрывает шаг ready", (False, True),
       (getattr(facts_change.opened(readied, {}, {}), "variant", "") == "draft", facts_review.ready(readied, {}, {}) is not None))
import pipeline_next
import pipeline_readiness

marked = []
readiness = object.__new__(pipeline_readiness.Readiness)
readiness.pipeline = SimpleNamespace(change=lambda: SimpleNamespace(state="open", draft=False, number=7, head_sha=HEAD, base_sha=HEAD))
readiness.ready_inputs, readiness.reviewed, readiness.ready_proof = (lambda: None), (lambda: True), (lambda change: None)
kept_forge, pipeline_readiness.forge = pipeline_readiness.forge, SimpleNamespace(mark_ready=marked.append)
report("шаг ready ставит Ready и на запросе, уже снятом с черновика", (0, [7]), (readiness.ready(), marked))
pipeline_readiness.forge = kept_forge
import forge
import text_data
from pipeline_state import Blocked

asked = forge.Note(id="1", author="human", member=True, created="2026-01-02T00:00:00Z", body="бросать RangeError")
answered = forge.Note(id="2", author="human", member=True, created="2026-01-03T00:00:00Z", body="Исправлено\n\n<!-- agent -->")
verdict = forge.Note(id="3", author="human", member=True, created="2026-01-04T00:00:00Z",
                     body=text_data.mark("review/verdict", {"SHA": HEAD}) + "\n\n<!-- agent -->")
outsider = forge.Note(id="4", author="guest", member=False, created="2026-01-05T00:00:00Z", body="спам")
rounded = forge.Note(id="5", author="human", member=True, created="2026-01-06T00:00:00Z",
                     body="Тип: Результат круга\n\n" + text_data.mark("comment/round-result", {"SHA": ""}) + "\n\n<!-- agent -->")
costed = forge.Note(id="6", author="human", member=True, created="2026-01-07T00:00:00Z",
                    body="Разработку вел: x\n\n" + text_data.mark("comment/cost", {"Usage": "{}"}) + "\n\n<!-- agent -->")
replied = forge.Note(id="7", author="human", member=True, created="2026-01-08T00:00:00Z",
                     body="Тип: Ответ\n\nИсправлено\n\n" + text_data.mark("comment/note", {}) + "\n\n<!-- agent -->")
outcomes = []
try:
    for notes in ([asked], [asked, verdict], [asked, answered], [asked, answered, outsider], [asked, verdict, rounded, costed],
                  [asked, verdict, rounded, costed, replied]):
        forge.review_threads, forge.notes = (lambda number: []), (lambda number, notes=notes: notes)
        try:
            readiness.ready_threads(SimpleNamespace(number=7))
            outcomes.append("passed")
        except Blocked:
            outcomes.append("blocked")
finally:
    del forge.review_threads, forge.notes
report("комментарий участника в PR без ответа агента останавливает ready: вердикт, итог круга и отчет стоимости ответом не считаются, заметка ответа - считается",
       ["blocked", "blocked", "passed", "passed", "blocked", "passed"], outcomes)
kept_update, pipeline_next.update = pipeline_next.update, lambda root, change: change(readied.state)
try:
    facts_review.ready_journal(SimpleNamespace(readiness=SimpleNamespace(ready_inputs=lambda: None, ready=lambda: 0), snapshot=dict,
                                               runtime=SimpleNamespace(path=ROOT), change=lambda: readied.pull), {})
finally:
    pipeline_next.update = kept_update
stored, held, shown = {}, [False], []
patched = {"update": lambda root, change: change(stored) or stored, "remember": lambda *args: None,
           "running": lambda root: held[0], "reported": lambda state, outcome: outcome, "evaluate": lambda root, state: shown[0]}
kept_engine, kept_progress = {name: getattr(pipeline_next, name) for name in patched}, pipeline_next.progress
vars(pipeline_next).update(patched)
try:
    replies = []
    for step, hold in ((pipeline_next.Step("review", "запроси круг", key="review/review"), False),
                       (pipeline_next.Step("local-review", "собери локальный круг", key="review/review"), False),
                       (pipeline_next.Step("local-review", "собери локальный круг", key="review/review"), False)):
        shown[:], held[0] = [step], hold
        reply = pipeline_next.on_stop(Path(ROOT), {"entry": {}})
        replies.append("" if not reply else "same" if reply == step.text else "stall")
finally:
    vars(pipeline_next).update(kept_engine)
report("новый подшаг без объявления цикла, второй такой же повтор - с --leave", ["same", "same", "stall"], replies)
stored, moved = {}, ["specify", "clarify", "plan", "plan", "plan"]
vars(pipeline_next).update({**patched, "progress": lambda root, state: moved.pop(0)})
try:
    replies = []
    shown[:], held[0] = [pipeline_next.Step("plan", "спланируй цепочкой Spec Kit", key="develop/plan")], False
    for _ in range(5):
        reply = pipeline_next.on_stop(Path(ROOT), {"entry": {}})
        replies.append("" if not reply else "same" if reply == shown[0].text else "stall")
finally:
    vars(pipeline_next).update({**kept_engine, "progress": kept_progress})
report("остановки шага с прогрессом в копии не копят повтор, без прогресса - копят", ["same", "same", "same", "stall", ""], replies)
from datetime import datetime, timezone
import agent_claude_code

claude = object.__new__(agent_claude_code.ClaudeCode)
asked = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t9", "name": "Agent", "input": {"prompt": "проход code"}}]}}
launch = {"type": "user", "toolUseResult": {"status": "async_launched", "agentId": "a9"},
          "message": {"content": [{"type": "tool_result", "tool_use_id": "t9", "content": "Async agent launched"}]}}
side = {"isSidechain": True, "agentId": "a9", "type": "assistant", "message": {"content": [{"type": "text", "text": "вердикт code"}]}}
notice = {"type": "user", "message": {"content": [{"type": "text", "text": "<task-notification>\n<task-id>a9</task-id>"}]}}
report("ответ фонового субагента засчитывается по уведомлению блоками текста", "вердикт code",
       claude.subagents([asked, launch, side, notice])[0][1])

launched = {"toolUseResult": {"status": "async_launched", "agentId": "a1"}}
returned = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "<task-notification>\n<task-id>a1</task-id>"}}
kept_engine = {name: getattr(pipeline_next, name) for name in patched}
vars(pipeline_next).update(patched)
stored.clear()
with tempfile.TemporaryDirectory() as folder:
    journal = Path(folder, "session.jsonl")
    (Path(folder, "session", "subagents")).mkdir(parents=True)
    Path(folder, "session", "subagents", "agent-a1.jsonl").write_text("{}\n", encoding="utf-8")
    watched = {"entry": {}, "agent": "claude-code", "agents": {"claude-code": {"journals": [str(journal)]}}}
    shown[:], held[0] = [pipeline_next.Step("simplify", "запусти субагента", key="change/simplify")], False
    try:
        waits = []
        for items in ([launched], [launched], [launched, returned]):
            journal.write_text("".join(json.dumps(item) + "\n" for item in items), encoding="utf-8")
            reply = pipeline_next.on_stop(Path(ROOT), watched)
            waits.append("" if not reply else "same" if reply == shown[0].text else "stall")
    finally:
        vars(pipeline_next).update(kept_engine)
    background = {"timestamp": datetime.now(timezone.utc).isoformat(), "toolUseResult": {"backgroundTaskId": "b1"}}
    finished = {"type": "user", "message": {"content": "<task-notification>\n<task-id>b1</task-id>"}}
    shown[:] = [pipeline_next.Step("self-check", "собери голову", key="change/self-check")]
    vars(pipeline_next).update(patched)
    try:
        commands = []
        for items in ([background], [background, finished]):
            journal.write_text("".join(json.dumps(item) + "\n" for item in items), encoding="utf-8")
            reply = pipeline_next.on_stop(Path(ROOT), watched)
            commands.append("" if not reply else "same" if reply == shown[0].text else "stall")
    finally:
        vars(pipeline_next).update(kept_engine)
report("пока фоновый субагент не вернулся, остановки молчат и не считаются повтором; после возврата шаг подается без цикла",
       ["", "", "same"], waits)
report("пока фоновая команда агента не завершена, остановка молчит; после завершения шаг подается без цикла", ["", "same"], commands)
import session_log
import task_workspace

with tempfile.TemporaryDirectory() as folder:
    work, journal = Path(folder), Path(folder, "session.jsonl")
    passes = [{"id": name, "prompt": str(work / f"{name}.prompt.md"), "response": str(work / f"{name}.response.md")}
              for name in ("code", "docs")]
    for item in passes:
        Path(item["prompt"]).write_text(f"проход {item['id']}\n", encoding="utf-8")
    (work / "round.json").write_text(json.dumps({"head_sha": HEAD, "passes": passes}), encoding="utf-8")
    journal.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in (
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Agent", "input": {"prompt": "проход code"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "вердикт code"}]}})), encoding="utf-8")
    watched = SimpleNamespace(data={"path": folder}, state={"agent": "claude-code", "agents": {"claude-code": {"journals": [str(journal)]}}})
    kept_workspace = task_workspace.Workspace
    task_workspace.Workspace = lambda path: SimpleNamespace(review=lambda data, head: work)
    try:
        collected = facts_review.prepared(watched, HEAD)
        older = facts_review.prepared(watched, HEAD, time.time() + 60)
        regrouped = facts_review.prepared(watched, HEAD, 0.0, ("code",))
    finally:
        task_workspace.Workspace = kept_workspace
    report("круг без ответа прохода идет на сбор", str(work), collected)
    rounded = object.__new__(pipeline_next.TaskSession)
    vars(rounded).update(next=lambda: pipeline_next.Step("review", "", key="change/review"), state=watched.state, data={"path": folder},
                         head=HEAD, workspace=SimpleNamespace(review=lambda data, head: work))
    try:
        pipeline_next.answered(rounded, "approve")
        named = ""
    except RuntimeError as error:
        named = str(error)
    report("отказ ручного --answer - в круге называет первый проход без ответа в журнале и ничего не пишет",
           (True, False, False), (passes[1]["prompt"] in named, passes[0]["prompt"] in named, Path(passes[1]["response"]).exists()))
    report("круг старше последнего запроса не идет на сбор", "", older)
    report("круг с другим набором проходов не идет на сбор", "", regrouped)
replaced = SimpleNamespace(**{**vars(readied), "pull": SimpleNamespace(draft=True, body="", number=8)})
report("после шага ready шаг ready закрыт только для этого PR, шаг PR не требует черновик", (None, False, True),
       (facts_review.ready(readied, {}, {}), getattr(facts_change.opened(readied, {}, {}), "variant", "") == "draft",
        facts_review.ready(replaced, {}, {}) is not None))
stale = SimpleNamespace(pull=SimpleNamespace(draft=True, body="", number=7), state={"rounds": [], "session": "s"}, head=HEAD)
report("перед Ready описание пересобирается на текущей голове", "describe", getattr(facts_review.ready(stale, {}, {}), "variant", ""))
import change_cost

with tempfile.TemporaryDirectory() as folder:
    journal = Path(folder, "session.jsonl")
    journal.write_text("".join(json.dumps({"type": "assistant", "timestamp": f"2026-01-02T00:0{n}:00Z", "message": {
        "id": f"m{n}", "model": name, "usage": {"input_tokens": 10, "output_tokens": 5}}}) + "\n"
        for n, name in enumerate(("model-one", "model-two"))), encoding="utf-8")
    spent = {"since": "2026-01-01T00:00:00Z", "agent": "claude-code", "agents": {"claude-code": {"journals": [str(journal)]}}, "rounds": []}
    item, told = change_cost.own(spent, change_cost.review([])), {}
    published = {name: getattr(change_cost.forge, name) for name in ("notes", "reviews", "change_body", "login", "comment")}

    def described(data: dict) -> str:
        text = change_cost.stats(data) if data else "Описание"
        return text + "\n\n" + text_data.mark("change/description", {"Digest": text_data.digest(text), "SHA": HEAD, **({
            "Session": change_cost.key(spent), "Dev": json.dumps(data, sort_keys=True)} if data else {})})

    full = described(item)
    for name, body in {"полное": full, "без имени": full.replace("model-one", "agent").replace("model-two", "agent"), "без блока": described({}),
                       "человека": "Описание"}.items():
        said = []
        vars(change_cost.forge).update(notes=lambda number: [], reviews=lambda number: [], change_body=lambda number: body,
                                       login=lambda: "agent", comment=lambda number, text, *args, **kwargs: said.append(text))
        try:
            change_cost.publish(7, spent)
        finally:
            vars(change_cost.forge).update(published)
        opened = SimpleNamespace(pull=SimpleNamespace(draft=True, body=body, number=7), state=spent, head=HEAD, data={"base": "main"})
        told[name] = ("model-" in "".join(said), len(said), text_data.altered(body), facts_change.opened(opened, {}, {}))
report("имя модели стоит в отчете о затратах, пока агент не убрал его из описания; описание без имени или без блока не отклоняется и закрывает шаг PR",
       {"полное": (True, 1, "", None), "без имени": (False, 1, "", None), "без блока": (False, 1, "", None), "человека": (True, 1, "", None)}, told)
import agent_provider
import shlex

hook = shlex.split(agent_provider.deny_hook(SimpleNamespace(workdir=Path(ROOT), args=SimpleNamespace(disallowed_tools="Bash(git push:*)")), "cursor"))
with tempfile.TemporaryDirectory() as outside:
    called = subprocess.run(hook, input=json.dumps({"tool_name": "Read", "tool_input": {}}), capture_output=True, text=True, cwd=outside)
report("хук запретов сессии агента находит слой из рабочего каталога, откуда бы его ни звал агент",
       (0, ""), (called.returncode, called.stderr.strip()))

stuck = [pipeline_next.Step("review", f"круг не выполнен: таймаут {n}", key="change/review") for n in range(3)]
counted = {"stall": {"key": pipeline_next.place_of(stuck[0]), "count": pipeline_next.STALL}}
report("шаг без головы с меняющимся текстом останавливается на втором повторе", True,
       all(pipeline_next.stalled(counted, step) for step in stuck[1:]))

facts_review.base_manifest = lambda base, name: {"modules": {"agents": {"enabled": True, "settings": {"rounds": 3}}}}
facts_review.task_default.cache_clear()
defaulted = {"entry": facts_review.task_terms("probe-base", {})}
flagged = {"entry": facts_review.task_terms("probe-base", {"rounds": "2"})}
report("предел кругов берется из манифеста базы, флаг --rounds его перекрывает", (3, 2),
       (facts_review.round_limit(SimpleNamespace(state=defaulted)), facts_review.round_limit(SimpleNamespace(state=flagged))))


def bounded(state: dict) -> SimpleNamespace:
    facts = state.setdefault("facts", {})
    return SimpleNamespace(state=state, head=HEAD, now=lambda: "2026-01-01T00:00:00+00:00",
                           remembered=lambda name, default=None: facts.get(name, default), keep=lambda **fields: facts.update(fields))


def limited(rounds: list[dict]):
    found = {"review": ({}, set(), []), "pending": [{"id": "code"}]}
    context = bounded({"entry": {"rounds": "3"}, "rounds": rounds})
    vars(context).update(pull=SimpleNamespace(number=1, url=""), head=HEAD, memo=lambda key, factory: found[key])
    return facts_review.round_outcome(context)


spent = [{"head": f"{n:040x}", "at": "2026-01-01T00:00:00+00:00", "mode": "local", "reason": "direct", "passes": []} for n in range(3)]
retried = [{**spent[0], "mode": "remote", "reason": ""}] * 2 + [{**spent[0], "reason": "unavailable"}, spent[1]]
carried = [{**spent[0], "mode": "remote", "reason": "", "carry": True}, *spent[1:]]
report("предел кругов считает запрошенные круги без опубликованных вердиктов, повторы внешнего круга и перенос - не круги",
       ("end", "act", "act", "act"), (limited(spent).kind, limited(spent[:2]).kind, limited(retried).kind, limited(carried).kind))

extended = bounded({"entry": {"rounds": "2"}, "rounds": []})
facts_review.heard(extended.state)
early = bool(facts_review.limited(extended, 2, extend=True))
silent = bool(facts_review.limited(extended, 2, extend=True))
facts_review.heard(extended.state)
kept = bool(facts_review.limited(extended, 2)), facts_review.round_limit(extended)
answered = facts_review.limited(extended, 2, extend=True)
report("на пределе «Ready» и «черновик» через next круг не дают, «еще круг» через --run review поднимает предел после реплики человека",
       (True, True, (True, 2), "", 3), (early, silent, kept, answered, facts_review.round_limit(extended)))
facts_review.limited(extended, 3)
facts_review.heard(extended.state)
extended.head = "1" * 40
report("ответ человека на пределе прошлой головы предел не поднимает", True, bool(facts_review.limited(extended, 3, extend=True)))
direct = bounded({"entry": {"rounds": "1"}, "rounds": [{**spent[1], "passes": ["code"]}], "agent": "claude-code"})
vars(direct).update(pull=SimpleNamespace(number=1, url=""), steps=[], data={"path": ""},
                    memo=lambda key, factory: {"review": ({}, set(), []), "pending": [{"id": "code"}]}[key])
try:
    facts_review.request_round(direct, None, SimpleNamespace(local=""), head=HEAD)
    capped = ""
except RuntimeError as error:
    capped = str(error)
report("прямой запрос круга сверх предела без ответа человека получает вопрос на пределе", facts_review.msg("gate_round_limit", 1, 1), capped)


def moved(rounds: list[dict], descends: bool):
    found = {"review": ({}, set(), []), "pending": [{"id": "code"}]}
    context = SimpleNamespace(state={"entry": {"rounds": "max"}, "rounds": rounds}, pull=SimpleNamespace(number=1, url=""),
                              head=HEAD, memo=lambda key, factory: found[key], data={"path": str(work)})
    kept = task_workspace.Workspace, facts_review.ancestor
    task_workspace.Workspace = lambda path: SimpleNamespace(review=lambda data, head: work)
    facts_review.ancestor = lambda context, commit, of: descends
    try:
        return facts_review.round_outcome(context)
    finally:
        task_workspace.Workspace, facts_review.ancestor = kept


with tempfile.TemporaryDirectory() as folder:
    work = Path(folder)
    (work / "round.json").write_text("{}", encoding="utf-8")
    left = [{key: value for key, value in spent[0].items() if key != "passes"} | {"head": "1" * 40}]
    report("после коммита поверх несобранного круга конвейер требует собрать его, сбор без вердиктов круг закрывает",
           (("act", "collect", str(work)), "end", "request"),
           ((moved(left, True).kind, moved(left, True).variant, moved(left, True).values.get("LocalWork")),
            moved(left, False).kind, moved([{**left[0], "passes": []}], True).variant))

    redone, waited = [{**left[0], "head": HEAD}] * 3, [{"id": "code"}]
    (work / "round.json").write_text(json.dumps({"head_sha": HEAD, "passes": [{"id": "code"}]}), encoding="utf-8")
    rerun = SimpleNamespace(pull=SimpleNamespace(number=1, url=""), state={"agent": "claude-code", "rounds": redone},
                            data={"path": str(work)}, steps=[("review", {"id": "review", "done": ["reviewed"]})],
                            memo=lambda key, factory: {"review": ({}, set(), []), "pending": waited}[key], now=lambda: "",
                            answer=lambda stage, step, outcome: SimpleNamespace(text=outcome.variant))
    kept_workspace = task_workspace.Workspace
    task_workspace.Workspace = lambda path: SimpleNamespace(review=lambda data, head: work)
    try:
        facts_review.request_round(rerun, None, SimpleNamespace(local=""), head=HEAD)
        refused = ""
    except RuntimeError as error:
        refused = str(error)
    finally:
        task_workspace.Workspace = kept_workspace
    report("повторный запрос круга при готовом плане требует сбор", "collect", refused)
    report("пересдача без сбора кругом не считается", 0, facts_review.requested(redone))

    def rerequested(descends: bool, local: str = "") -> str:
        rerun.state["rounds"] = left
        kept = task_workspace.Workspace, facts_review.ancestor
        task_workspace.Workspace = lambda path: SimpleNamespace(review=lambda data, head: work)
        facts_review.ancestor = lambda context, commit, of: descends
        try:
            facts_review.request_round(rerun, None, SimpleNamespace(local=local), head=HEAD)
            return ""
        except RuntimeError as error:
            return str(error)
        finally:
            task_workspace.Workspace, facts_review.ancestor = kept

    blocked = rerequested(True), "1" * 9 in rerequested(False)
    waited.clear()
    report("прямой запрос круга на новой голове поверх несобранного круга требует его сбор, перенос статусов - нет",
           ("collect", True, ""), (*blocked, rerequested(True, "direct")))


def unfetched(base, name):
    raise Blocked("нет базы")


kept_project, kept_base = facts_review.manifest.project, facts_review.base_manifest
facts_review.base_manifest, facts_review.manifest.project = unfetched, lambda: {"modules": {"agents": {"enabled": True, "settings": {"rounds": 4}}}}
facts_review.task_default.cache_clear()
try:
    unread = facts_review.task_terms("origin/probe-unfetched", {})
finally:
    facts_review.manifest.project, facts_review.base_manifest = kept_project, kept_base
    facts_review.task_default.cache_clear()
report("условия без прочитанной базы берут умолчания из манифеста проекта, а не из пустого", ("4", "local"),
       (unread["rounds"], unread["checks"]))

modes = []
try:
    for review in (False, True):
        facts_review.base_manifest = lambda base, name, review=review: {"modules": {"ci": {"enabled": True, "extensions": {
            "gates": {"enabled": True}, **({"review": {"enabled": True, "settings": {"agent": "codex"}}} if review else {})}}}}
        facts_review.task_default.cache_clear()
        modes += [facts_review.task_terms("probe-base", {})["review"], facts_review.task_terms("probe-base", {"review": "local"})["review"]]
finally:
    facts_review.base_manifest = kept_base
    facts_review.task_default.cache_clear()
report("круг ревью идет в CI только при включенном ci.review, флаг --review local его перекрывает", ["local", "local", "ci", "local"], modes)

from manifest import catalog_spec, module_paths

if "plan/speckit" in module_paths():
    contract = catalog_spec("plan/speckit")["plan"]

    class Probe(SimpleNamespace):
        def remembered(self, name, default=None):
            return self.facts.get(name, default)

        def keep(self, **fields):
            self.facts.update(fields)

        def now(self):
            return "probe"

    def commit(work: Path, title: str) -> None:
        git("-c", "user.name=probe", "-c", "user.email=probe@example.invalid", "commit", "-q", "--allow-empty", "-m", title,
            cwd=work)

    kept_extensions = facts_change.extensions
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        git("init", "-q", cwd=work)
        (work / ".harness").mkdir()
        (work / ".harness" / "kit").symlink_to(Path(ROOT, ".harness", "kit").resolve(), target_is_directory=True)
        (work / ".git" / "info" / "exclude").write_text("/.harness/\n", encoding="utf-8")
        commit(work, "base")
        base = git("rev-parse", "HEAD", cwd=work)
        planning = Probe(state={"entry": {"plan": "true"}}, path=work, data={"base": base}, dirty=False, facts={})
        plain = Probe(state={"entry": {}}, path=work, data={"base": base}, dirty=False, committed=False, facts={})
        plan_text = (work / contract["prompt"]).read_text(encoding="utf-8").strip()
        step = next(step for step in methodology("processes")["develop"]["steps"] if "planned" in step["done"])
        try:
            asking = facts_change.planned(plain, {}, step).variant
            plain.state["plan"] = {"done": True}
            report("без --plan шаг plan идет встроенным уточнением, implement без промпта расширения", ("ask", None, "implement"),
                   (asking, facts_change.planned(plain, {}, step), facts_change.commits(plain, {}, {}).variant))
            track = work / "specs" / "001-probe"
            track.mkdir(parents=True)
            (track / "tasks.md").write_text("# Задачи\n\n- [ ] T001 проба плана\n", encoding="utf-8")
            (work / ".specify").mkdir()
            (work / ".specify" / "feature.json").write_text(json.dumps({"feature_directory": "specs/001-probe"}), encoding="utf-8")
            waiting = facts_change.planned(planning, {}, step)
            report("с --plan шаг plan выдает промпт расширения, пока план не закоммичен",
                   ("plan", plan_text), (getattr(waiting, "variant", ""), getattr(waiting, "values", {}).get("PlanPrompt")))
            (track / "spec.md").write_text("# Спека\n\n## Требования\n\n- проба\n", encoding="utf-8")
            git("add", "-A", cwd=work)
            commit(work, "plan")
            report("план без сессии в Clarifications спеки не готов", "plan", getattr(facts_change.planned(planning, {}, step), "variant", ""))
            (track / "spec.md").write_text("# Спека\n\n## Clarifications\n\n### Session 2026-12-15\n\n- Q: проба -> A: да\n", encoding="utf-8")
            git("add", "-A", cwd=work)
            commit(work, "clarify")
            report("готовый план без сверки постановки шаг plan не закрывает", "plan",
                   getattr(facts_change.planned(planning, {}, step), "variant", ""))
            planning.state["plan"] = {"scope": True}
            implement = facts_change.commits(planning, {}, {}) if facts_change.planned(planning, {}, step) is None else None
            report("закоммиченный план закрывает шаг plan, implement без своих коммитов идет по промпту расширения",
                   (work / contract["implement"]).read_text(encoding="utf-8").strip(),
                   getattr(implement, "values", {}).get("ImplementPlan", "").strip())
            (track / "tasks.md").write_text("# Задачи\n\n- [X] T001 проба плана\n  - [ ] T002\n", encoding="utf-8")
            git("add", "-A", cwd=work)
            commit(work, "partial")
            report("неотмеченная задача с отступом и без описания не дает закрыть implement", "by-plan",
                   getattr(facts_change.commits(planning, {}, {}), "variant", ""))
            (track / "tasks.md").write_text("# Задачи\n\n- [X] T001 проба плана\n  - [x] T002\n", encoding="utf-8")
            git("add", "-A", cwd=work)
            commit(work, "tasks")
            report("коммит после плана с отмеченными задачами закрывает implement", None, facts_change.commits(planning, {}, {}))
            facts_change.extensions = lambda module: {}
            try:
                facts_change.planner({"entry": {"plan": "true"}})
            except RuntimeError:
                refused = True
            else:
                refused = False
            report("с --plan без модуля plan вход отказывает", True, refused)
        finally:
            facts_change.extensions = kept_extensions


with tempfile.TemporaryDirectory() as folder:
    log = Path(folder) / "gates.log"
    printed = ("print('FAIL src/app.test.ts\\n\\nOK   lint (1 s)\\nSKIP prose (0 s) - выключено\\nFAIL build: npm run build (3 s) - код 1'"
               "'\\nГейты проекта: отказов 1 из 3.'); raise SystemExit(1)")
    outcome = pipeline_next.run_command({"command": [sys.executable, "-c", printed]}, {"path": folder}, log)
    report("в промпт шага из отчета гейтов идут только проваленные гейты и путь к журналу",
           ["FAIL build: npm run build (3 s) - код 1", str(log)], outcome["tail"].splitlines())

kept_flow = (pipeline_next.evaluate, pipeline_next.update, pipeline_next.remember, pipeline_next.running)
try:
    stall_state: dict = {"entry": {}}
    heads = iter(["h1", "h2", "h3", "h4"])
    pipeline_next.evaluate = lambda root, state: pipeline_next.Step(id="simplify", text="шаг", key="simplification/simplify",
                                                                    head=next(heads))
    pipeline_next.update = lambda root, change: (change(stall_state), stall_state)[1]
    pipeline_next.remember = lambda *args: None
    pipeline_next.running = lambda root: False
    replies = [pipeline_next.on_stop(Path(ROOT), stall_state) for _ in range(3)]
    stall_state.pop("stall")
    replies.append(pipeline_next.on_stop(Path(ROOT), stall_state))
    report("повтор шага считается по шагу, а не по голове: второй повтор называет --leave, третьего и четвертого нет",
           (True, True, "", ""), (replies[0] == "шаг", "--leave" in replies[1], replies[2], replies[3]))
finally:
    pipeline_next.evaluate, pipeline_next.update, pipeline_next.remember, pipeline_next.running = kept_flow

import pipeline_execution
from pipeline_state import Blocked

with tempfile.TemporaryDirectory() as folder:
    identity = ("-c", "user.name=probe", "-c", "user.email=probe@example.invalid")
    git("init", "-q", cwd=folder)
    git(*identity, "commit", "-q", "--allow-empty", "-m", "first", cwd=folder)
    first = git("rev-parse", "HEAD", cwd=folder)
    git(*identity, "commit", "-q", "--amend", "--allow-empty", "-m", "rewritten", cwd=folder)
    runner = object.__new__(pipeline_execution.Pipeline)
    runner.runtime, runner.args = argparse.Namespace(path=folder), argparse.Namespace(command="verify")
    runner.steps, runner.processes = [{"id": "simplification", "process": "simplification"}], methodology("processes")
    runner.valid, runner.save, runner.external = (lambda record, snapshot: record.get("snapshot") == snapshot), (lambda: None), (lambda step: {})
    snapshot = {"head": git("rev-parse", "HEAD", cwd=folder), "task": "t", "policy": "p", "composition": "c"}
    runner.snapshot = lambda: dict(snapshot)
    outcomes = []
    for name in ("simplify", "checkpoint"):
        step = next(step for step in runner.processes["simplification"]["steps"] if step["id"] == name)
        runner.records = {"simplification/" + name: {"outcome": "success", "snapshot": {**snapshot, "head": first}}}
        try:
            outcomes.append(runner.run_step({}, step, "simplification/" + name))
        except Blocked:
            outcomes.append("blocked")
    report("run и verify: упрощение один раз на задачу при любой голове, остальные шаги - по голове снимка",
           ["success", "blocked", True, False], outcomes + [runner.once("simplification/simplify"), runner.once("simplification/checkpoint")])

with tempfile.TemporaryDirectory() as folder:
    published = Path(folder, "code.md")
    published.write_text("Проход code.\n\n" + text_data.mark("review/verdict", {"SHA": HEAD, "Task": "t", "ReviewType": "code",
                                                                            "ReviewVerdict": "одобрено"}) + "\n", encoding="utf-8")
    counts = []
    for member in (True, False):
        posted = []
        local.forge.notes = lambda number, member=member: [
            forge.Note(id=str(index), author="other", member=member, created="", body=text) for index, text in enumerate(posted)]
        local.forge.comment, local.forge.add_label = (lambda number, text: posted.append(text)), (lambda number, label: None)
        local.forge.login = lambda: "me"
        kept_update, pipeline_next.update = pipeline_next.update, lambda root, change: {}
        try:
            for _ in range(2):
                local.publish(7, [{"id": "code", "state": "approved", "path": str(published)}], "")
        finally:
            pipeline_next.update = kept_update
            del local.forge.notes, local.forge.comment, local.forge.add_label, local.forge.login
        counts.append(len(posted))
    report("круг публикуется один раз при заметке участника с другим логином, чужая копия разметки публикацию не гасит", [1, 2], counts)
    posted, stored = [], {"rounds": [{"head": HEAD, "passes": ["code"]}]}
    local.forge.notes, local.forge.login = (lambda number: []), (lambda: "me")
    local.forge.comment, local.forge.add_label = (lambda number, text: posted.append(text)), (lambda number, label: None)
    kept_update, pipeline_next.update = pipeline_next.update, lambda root, change: (change(stored), stored)[1]
    try:
        for _ in range(2):
            local.publish(7, [{"id": "code", "state": "approved", "path": str(published)}], "")
    finally:
        pipeline_next.update = kept_update
        del local.forge.notes, local.forge.comment, local.forge.add_label, local.forge.login
    report("круг публикуется один раз по состоянию задачи, даже когда площадка еще не отдает новые комментарии",
           (1, 1), (len(posted), len(stored["rounds"][0].get("published", []))))

muted_state = {"entry": {}, "stall": {"key": "develop/plan/plan", "count": 2}, "muted": "develop/plan/plan"}
prompted = {"spoken": lambda root, prompt: None, "closed": lambda root: {}, "live": lambda root: muted_state,
            "update": lambda root, change: (change(muted_state), muted_state)[1], "pipeline_steps": lambda state: []}
kept_prompted = {name: getattr(pipeline_next, name) for name in prompted}
vars(pipeline_next).update(prompted)
try:
    pipeline_next.on_prompt(Path(ROOT), "", "продолжай")
finally:
    vars(pipeline_next).update(kept_prompted)
report("сообщение человека снимает и счет повтора, и молчание хука остановки", (None, None),
       (muted_state.get("stall"), muted_state.get("muted")))

print()
if failed:
    print(f"review-plan: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"review-plan: {checked} проверок пройдено")
