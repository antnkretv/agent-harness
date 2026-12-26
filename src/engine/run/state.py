"""State of a run: what its events add up to."""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast

from ..api.types import ChangeArtifact, Proposal, Requirement, RoleMode, RunState
from ..journal.log import Record

Outcome = Literal["success", "failure"]

_PROGRESS = {"step.finished", "step.failed", "stage.started", "agent.report.accepted", "run.unblocked"}


# status: skipped - пропущен командой; None - шаг идет.
@dataclass
class StepRun:
    """One visit to a step inside a visit to its place."""

    step: str
    iteration: int
    uses: str = ""
    input: dict[str, Any] = field(default_factory=dict)
    began: str = ""
    hidden: bool = False                # журнал закрыл в input секрет
    status: Literal["success", "failure", "error", "skipped"] | None = None
    output: Any = None
    cause: str | None = None
    to: str | None = None               # куда ушел переход; None - дальше по порядку
    retries: int = 0
    attempt: str | None = None          # задание, отчет по которому ждут
    mode: RoleMode = "session"
    text: Any = None                    # ссылка на задание
    head: str = ""                      # HEAD первого задания
    session: str | None = None          # сессия, которая взяла запуск после выдачи задания
    waiting: dict[str, Any] | None = None


# Запуск вернулся к шагу: результаты этого шага и шагов после него больше не видны.
@dataclass
class Return:
    """Return of a run to a step of the place it stands on."""

    to: str


@dataclass
class Visit:
    """Visit to a place."""

    place: str
    iteration: int
    steps: list[StepRun | Return] = field(default_factory=list)
    counted: Counter[str] = field(default_factory=Counter)   # заходы на шаги в предел

    @property
    def last(self) -> StepRun | None:
        """Last step that ran, unless the run has returned since."""
        found = self.steps[-1] if self.steps else None
        return found if isinstance(found, StepRun) else None

    @property
    def open(self) -> StepRun | None:
        """Step that is not finished."""
        return self.last if self.last and self.last.status is None else None

    # После упавшего шага другие могли пройти.
    @property
    def failed(self) -> StepRun | None:
        """Last step that failed."""
        return next((run for run in reversed(self.steps) if isinstance(run, StepRun) and run.status == "failure"), None)

    def runs(self, step: str) -> list[StepRun]:
        """Returns every visit to a step."""
        return [run for run in self.steps if isinstance(run, StepRun) and run.step == step]

    # После ошибки и после возврата шаг идет снова тем же заходом.
    def next_iteration(self, step: str) -> tuple[int, bool]:
        """Returns the number of the next visit to a step and whether it repeats a former one."""
        if self.last and self.last.step == step and self.last.status == "error":
            return self.last.iteration, True
        last = max((run.iteration for run in self.runs(step)), default=0)
        returned = max((number for number, run in enumerate(self.steps) if isinstance(run, Return)), default=-1)
        repeated = last > 0 and not any(isinstance(run, StepRun) and run.step == step for run in self.steps[returned + 1:])
        return (last, True) if repeated else (last + 1, False)

    # Шаг между прошлым местом и следующим стартом пропустило условие: прежний его результат тоже не виден.
    def results(self, order: Sequence[str], at: str | None = None) -> dict[str, StepRun]:
        """Returns the last visible visit to each step when the run comes to a step."""
        found: dict[str, StepRun] = {}
        place = 0
        for run in [*self.steps, *([StepRun(at, 0)] if at else [])]:
            if isinstance(run, Return):
                place = _index(order, run.to)
                for name in order[place:]:
                    found.pop(name, None)
                continue
            here = _index(order, run.step)
            for name in order[place:here]:
                found.pop(name, None)
            if run.status is not None:
                found.pop(run.step, None)   # последний шаг прохода - последний в словаре
                found[run.step] = run
            place = _index(order, run.to) if run.to else here + 1
        return found


# Команда человека повтор не забывает.
@dataclass
class Rejected:
    """Finding that rejected a report, with what it was found in."""

    step: str
    finding: str
    state: str      # хеш диффа и отчета
    message: str
    count: int


class Run:
    """Run as its events tell it."""

    def __init__(self, id_: str, records: Iterable[Record] = ()) -> None:
        self.id = id_
        self.workflow = ""
        self.source = "local"
        self.attended = True
        self.agent: str | None = None              # расширение агента, которое назвал вызов
        self.stage: str | None = None
        self.inputs: dict[str, Any] = {}
        self.sources: dict[str, Any] = {}
        self.skip: list[str] = []
        self.snapshot: dict[str, Any] = {}
        self.hidden: list[str] = []                # файлы снимка, в которых журнал закрыл секрет
        self.config: dict[str, Any] = {}
        self.data: dict[str, Any] = {}
        self.versions: dict[str, int] = {}
        self.flagged: list[str] = []               # данные, которые назвал флаг запуска одного места
        self.past: list[str] = []                  # данные такого запуска, которые дал прошлый
        self.given: set[str] = set()               # данные, которые дал вход, а этапы еще не писали
        self.requirements: list[Requirement] = []
        self.proposals: dict[int, Proposal] = {}   # что агент предложил человеку сделать с требованием
        self.outcomes: dict[str, Outcome | None] = {}
        self.entries: Counter[str] = Counter()     # заходы на места за запуск
        self.counted: Counter[str] = Counter()     # заходы на места в предел
        self.visit: Visit | None = None
        self.left: tuple[str, str] | None = None   # последнее законченное место и его итог
        self.to: str | None = None                 # место, к которому ведет переход
        self.blocked: dict[str, Any] | None = None
        self.ended: RunState | None = None
        self.reason: str | None = None
        self.failure: str | None = None            # причина последнего упавшего места
        self.causes: dict[str, str] = {}           # причины мест, последний заход на которые упал
        self.rejected: Rejected | None = None
        self.sessions: list[str] = []
        self.starter: str | None = None
        self.delegated: set[str] = set()           # попытки, которые начал субагент
        self.working: set[str] = set()             # субагенты, о конце которых хук не сказал
        self.continues = 0
        self.denied: tuple[list[Any], int] = ([], 0)   # отказы последнего вызова агента и сколько раз подряд они те же
        self._denying: list[Any] = []
        self._refused = False                      # старт субагента, о котором скажет следующее событие, отклонен
        self.branch = ""
        self.task: dict[str, Any] = {}             # входы, которые называют задачу
        self.standing = ""                         # ветка, на которой рабочую копию оставил последний шаг
        self.paths: list[str] = []                 # пути, которые назвал отчет, пока диффа нет
        self.moved = False                         # ветку создал сам запуск
        self.change: int | None = None             # открытый PR
        self.merged = False                        # PR, который видел запуск, влит
        self.procedures: set[tuple[str, str]] = set()   # процедуры, которые запуск прошел
        self.apply(records)

    @property
    def status(self) -> RunState:
        """State of the run."""
        if self.ended:
            return self.ended
        if self.blocked:
            return "blocked"
        return "waiting" if self.step and self.step.waiting is not None else "running"

    @property
    def step(self) -> StepRun | None:
        """Step that is not finished."""
        return self.visit.open if self.visit else None

    @property
    def at(self) -> tuple[str | None, str | None]:
        """Place the run is in and its step that is not finished."""
        return self.visit.place if self.visit else None, self.step.step if self.step else None

    # Сессию называет хук. Без человека агента запускает сам комплект, и молчание хуков там - ошибка задания.
    @property
    def unhooked(self) -> bool:
        """No hook has told the session of a run with a human."""
        return self.attended and not self.sessions

    @property
    def deferred(self) -> list[int]:
        """Numbers of the requirements a human has deferred."""
        return [item["id"] for item in self.requirements if item["status"] == "deferred"]

    def apply(self, records: Iterable[Record]) -> None:
        """Adds events to the state."""
        for record in records:
            event = record.event
            prefix, _, name = event["type"].partition("/")
            self.moved = self.moved or bool(self.branch and event.get("branch", "") != self.branch)
            self.branch, self.task = event.get("branch", ""), event.get("task", self.task)
            if prefix != "engine":
                continue
            if name in _PROGRESS:
                self.continues, self.denied = 0, ([], 0)
            handler = getattr(self, "_" + name.replace(".", "_"), None)
            if handler:
                handler(event["data"], record)

    def decide(self, number: int, status: Literal["deferred", "dropped"]) -> None:
        """Takes the decision of a human about a requirement."""
        self.requirements = [{**item, "status": status} if item["id"] == number else item for item in self.requirements]
        self.proposals.pop(number, None)

    # --- запуск ---

    def _run_started(self, data: dict[str, Any], record: Record) -> None:
        self.workflow, self.source = data["workflow"], record.event["source"]
        self.attended, self.agent = record.marks.get("attended", True), record.marks.get("agent")
        self.hidden = record.marks.get("hidden", [])
        self.flagged, self.past = record.marks.get("flagged", []), record.marks.get("past", [])
        self.stage, self.snapshot, self.config = data.get("stage"), data["snapshot"], data["config"]
        self.inputs, self.sources = dict(data["inputs"]), dict(data["sources"])
        off = f"workflows.{self.workflow}.stages.{{}}.enabled"
        self.skip = [name for name in data.get("skip", []) if self.config.get(off.format(name), {}).get("value") is not False]
        self._written(data | {"versions": dict.fromkeys(data.get("data", {}), 1)})
        self.given = set(data.get("data", {}))
        self.requirements = record.marks.get("requirements", [])   # с решениями человека, из того же запуска, что и past

    def _run_resumed(self, data: dict[str, Any], record: Record) -> None:
        self.working.clear()   # сессию могли оборвать вместе с субагентами
        for name, change in data.get("inputs", {}).items():
            self.sources[name] = change["source"]
            if name == "skip":
                self.skip = change["value"]
            else:
                self.inputs[name] = change["value"]
        self.flagged, self.past = record.marks.get("flagged", self.flagged), record.marks.get("past", self.past)
        given = self.given
        self._written(data)
        self.given = given | set(data.get("data", {}))

    def _run_blocked(self, data: dict[str, Any], record: Record) -> None:
        self.blocked, self.reason = data, data["reason"]

    # Счет заходов начинается заново.
    def _run_unblocked(self, data: dict[str, Any], record: Record) -> None:
        self.blocked = self.reason = None
        self.counted.clear()
        if self.visit:
            self.counted[self.visit.place] = 1
            self.visit.counted.clear()
            if self.visit.open:
                self.visit.counted[self.visit.open.step] = 1

    def _run_finished(self, data: dict[str, Any], record: Record) -> None:
        self.ended = "succeeded"

    def _run_failed(self, data: dict[str, Any], record: Record) -> None:
        self.ended, self.reason = "failed", data["reason"]

    def _run_cancelled(self, data: dict[str, Any], record: Record) -> None:
        self.ended, self.reason = "cancelled", data.get("reason")

    # --- места ---

    def _stage_started(self, data: dict[str, Any], record: Record) -> None:
        place = record.event["stage"]
        self.visit = Visit(place, data["iteration"])
        self.entries[place] += 1
        self.counted[place] += 1
        self.to = None

    def _stage_finished(self, data: dict[str, Any], record: Record) -> None:
        self.causes.pop(record.event["stage"], None)
        self._leave(record, "success")

    def _stage_failed(self, data: dict[str, Any], record: Record) -> None:
        self.failure = self.causes[record.event["stage"]] = data["reason"]
        self._leave(record, "failure")

    def _stage_skipped(self, data: dict[str, Any], record: Record) -> None:
        self._leave(record, None)

    def _stage_restarted(self, data: dict[str, Any], record: Record) -> None:
        if self.visit:
            self.visit.steps.append(Return(data["to"]))

    # --- шаги ---

    def _step_started(self, data: dict[str, Any], record: Record) -> None:
        if self.visit is None:
            return
        step, before = record.event["step"], self.visit.runs(record.event["step"])
        found = StepRun(step, data["iteration"], data["uses"], data.get("input", {}), record.event["time"],
                        record.marks.get("hidden", False))
        # Тот же заход, начатый заново, держит HEAD первого задания и в предел не идет.
        again = [run for run in before if run.iteration == found.iteration]
        found.head = next((run.head for run in again if run.head), "")
        if not again:
            self.visit.counted[step] += 1
        self.visit.steps.append(found)

    def _step_retried(self, data: dict[str, Any], record: Record) -> None:
        if self.step:
            self.step.retries = data["retry"]

    def _step_waiting(self, data: dict[str, Any], record: Record) -> None:
        if self.step:
            self.step.waiting = data

    def _step_finished(self, data: dict[str, Any], record: Record) -> None:
        self.standing = record.marks.get("standing", self.standing)
        step = self.step
        if step is None:
            return
        step.status, step.output, step.attempt = "success", data.get("output"), None
        self.rejected = None
        output = data.get("output") or {}
        if step.uses == "agent":
            self.requirements = reported(self.requirements, output)
            self.paths = output.get("paths") or self.paths
            if procedure := step.input.get("procedure"):
                self.procedures.add((procedure["from"], procedure["name"]))
            self._proposed(output)
        if data.get("artifact") == "change" and isinstance(output.get("number"), int):
            change = cast(ChangeArtifact, output)
            self.change = change["number"] if change.get("state", "open") == "open" else None
            self.merged = self.merged or change.get("state") == "merged"
        elif data.get("artifact") == "merge":
            self.change, self.merged = None, True

    def _step_failed(self, data: dict[str, Any], record: Record) -> None:
        self.standing = record.marks.get("standing", self.standing)
        step = self.step
        if step:
            step.status, step.attempt = data["status"], None
            step.cause = data.get("cause") or summary(data.get("findings", []))

    def _step_skipped(self, data: dict[str, Any], record: Record) -> None:
        if self.visit:
            step, last = record.event["step"], self.visit.last
            if last is None or last.step != step or last.status not in (None, "error"):
                last = StepRun(step, 1)
                self.visit.steps.append(last)
            last.status, last.attempt = "skipped", None

    def _step_branched(self, data: dict[str, Any], record: Record) -> None:
        step = record.event.get("step")
        if step is None:
            self.to = data["to"]
            if record.marks.get("reset"):
                self.counted.clear()
        elif self.visit:
            last = self.visit.last
            if last is None or last.step != step or last.to is not None:   # шаг из одного выбора другого события не дает
                iteration, repeated = self.visit.next_iteration(step)
                last = StepRun(step, iteration, status="success")
                self.visit.steps.append(last)
                self.visit.counted[step] += not repeated
            last.to = data["to"]

    # --- агент и человек ---

    def _agent_task_assigned(self, data: dict[str, Any], record: Record) -> None:
        self.continues = 0   # о новом задании хук stop напоминает снова
        self.working.clear()   # о конце субагента, который пережил задание, хук мог не записать
        self._refused = False
        if self.step:
            self.step.session = None
            self.step.attempt, self.step.mode, self.step.head = data["attempt"], data["mode"], self.step.head or data["head"]
            self.step.text = data["text"]

    def _agent_report_rejected(self, data: dict[str, Any], record: Record) -> None:
        if self.step and self.visit:
            self.step.attempt = self.step.waiting = None
            self.visit.counted[self.step.step] += 1
        self._proposed(record.marks)
        finding, state = record.marks["finding"], record.marks["state"]
        old, step = self.rejected, f"{record.event.get('stage')}.{record.event.get('step')}"
        same = old is not None and (old.step, old.finding, old.state) == (step, finding, state)
        if old is None or old.state != state:   # новый дифф или отчет - прогресс
            self.continues, self.denied = 0, ([], 0)
        self.rejected = Rejected(step, finding, state, data["message"], old.count + 1 if old and same else 1)

    def _requirement_deferred(self, data: dict[str, Any], record: Record) -> None:
        self.decide(data["number"], "deferred")

    def _requirement_dropped(self, data: dict[str, Any], record: Record) -> None:
        self.decide(data["number"], "dropped")

    def _agent_subagent_started(self, data: dict[str, Any], record: Record) -> None:
        self.delegated.add(data["attempt"])
        if not self._refused:   # субагент, которому отказано в запуске, конца не пришлет
            self.working.add(data["subagent"])
        self._refused = False

    def _agent_subagent_finished(self, data: dict[str, Any], record: Record) -> None:
        self.working.discard(data["subagent"])

    def _session_bound(self, data: dict[str, Any], record: Record) -> None:
        self.working.clear()
        self.agent = record.event.get("agent", self.agent)
        self.sessions = [*(session for session in self.sessions if session != data["session"]), data["session"]]
        if self.step:
            self.step.session = data["session"]

    def _session_called(self, data: dict[str, Any], record: Record) -> None:
        if data["command"] == "run":
            self.starter = data["session"]

    def _hook_continued(self, data: dict[str, Any], record: Record) -> None:
        self.continues = data["count"]

    # Отказ на сообщение - ответ человеку, агент его не повторяет.
    def _hook_denied(self, data: dict[str, Any], record: Record) -> None:
        if data["event"] == "prompt.submit":
            return
        self._refused = data["event"] == "subagent.start"
        self._denying.append(data)
        if record.marks.get("more"):   # тот же вызов отклонило не одно правило
            return
        now, self._denying = self._denying, []
        self.denied = (now, self.denied[1] + 1 if self.denied[0] == now else 1)

    # --- общее ---

    def _written(self, data: Mapping[str, Any]) -> None:
        """Takes new values of the data."""
        self.data.update(data.get("data", {}))
        self.versions.update(data.get("versions", {}))
        self.given -= set(data.get("data", {}))

    # Новый отчет о требовании заменяет прежнее предложение.
    def _proposed(self, output: Mapping[str, Any]) -> None:
        """Takes what an agent proposes to do with the requirements."""
        for item in output.get("requirements") or []:
            if "text" not in item:
                self.proposals.pop(item["id"], None)
                if "propose" in item and any(known["id"] == item["id"] and known["status"] == "open" for known in self.requirements):
                    self.proposals[item["id"]] = item["propose"]

    def _leave(self, record: Record, outcome: Outcome | None) -> None:
        """Ends the visit to a place."""
        place = record.event["stage"]
        self.outcomes[place] = outcome
        self._written(record.event["data"])
        self.left, self.visit, self.to = (place, outcome or "skipped"), None, None


# Поле requirements формы шага - сами требования, общее поле отчета - сведения о них.
def reported(requirements: Sequence[Requirement], output: Mapping[str, Any]) -> list[Requirement]:
    """Returns the requirements after a report of an agent."""
    found = {item["id"]: item for item in requirements}

    def fresh(text: str, quote: str, source: Literal["task", "acceptance"], **fields: Any) -> None:
        number = max(found, default=0) + 1
        found[number] = {**fields, "id": number, "text": text, "quote": quote, "status": "open", "source": source}  # type: ignore[typeddict-item]

    for item in output.get("requirements") or []:
        old = found.get(item["id"])
        if "text" not in item:
            if old and old["status"] in ("open", "done"):
                found[old["id"]] = {**old, "status": "done" if item["status"] == "done" else "open"}
        elif old is None:
            fresh(item["text"], item["quote"], item.get("source", "task"), **({"steps": item["steps"]} if "steps" in item else {}))
        else:
            changed = (old["text"], old["quote"]) != (item["text"], item["quote"])
            status = "open" if old["status"] == "done" and changed else old["status"]
            found[old["id"]] = {**old, "text": item["text"], "quote": item["quote"], "status": status}
            if "steps" in item:
                found[old["id"]]["steps"] = item["steps"]
    for item in output.get("added") or []:
        fresh(item["text"], item["quote"], "acceptance")
    return list(found.values())


def summary(findings: Sequence[Mapping[str, Any]]) -> str:
    """Returns the findings of a step with their places as one text."""
    return "; ".join(_place(finding) + finding["message"]["text"] for finding in findings)


def _index(order: Sequence[str], step: str) -> int:
    return order.index(step) if step in order else len(order)


def _place(finding: Mapping[str, Any]) -> str:
    """Returns the file and the line of a finding the way ah gate prints them."""
    locations = finding.get("locations")
    if not locations:
        return ""
    physical = locations[0]["physicalLocation"]
    line = physical.get("region", {}).get("startLine")
    return f"{physical['artifactLocation']['uri']}{f':{line}' if line else ''}: "
