"""Shared types of engine.api."""

from typing import Any, Literal, NotRequired, Protocol, TypeAlias, TypedDict

from core.api.types import ActionContext, ApiError, Finding, GateInput, GateResult, Sourced, TextRef

# --- statuses and modes ---

# failure - проверяемое не прошло, error - выполнить нельзя, pending - результат позже
StepStatus = Literal["success", "failure", "error", "pending"]
"""Status of a step or action."""

# из blocked выводят только ah workflow resume, ah workflow skip и ah workflow cancel: их подает человек, а для дочернего
# запуска - еще и сессия, которая его начала (ADR 0006)
RunState = Literal["running", "waiting", "blocked", "succeeded", "failed", "cancelled"]
"""Run state."""

# headless - только в запуске без человека
RoleMode = Literal["session", "subagent", "headless"]
"""Role mode."""


# --- requirements and step report ---

# Свидетельство: факт из диффа, журнала или текста задачи; вариант задает kind, как в step-report.schema.json.

class PathEvidence(TypedDict):
    kind: Literal["file", "read"]  # файл в диффе или чтение файла
    path: str                      # файл


class CommandEvidence(TypedDict):
    kind: Literal["command"]       # команда в журнале
    command: str                   # команда
    exitCode: int                  # код выхода команды


class QuoteEvidence(TypedDict):
    kind: Literal["quote"]         # цитата задачи
    quote: str                     # дословная цитата


Evidence: TypeAlias = PathEvidence | CommandEvidence | QuoteEvidence
"""Fact from the diff, the journal or the task text."""


# Список приходит принятым отчетом шага, движок ведет его по событиям запуска. Номер неизменен. Повторный отчет правит
# требование по номеру и добавляет новые; требование, которого в отчете нет, остается. Изменились текст или цитата - статус done
# снова open. Статус deferred и dropped отчет не меняет.
class Requirement(TypedDict):
    """Task requirement."""

    id: int                                                    # номер; новое требование получает следующий свободный
    text: str                                                  # формулировка
    quote: str                                                 # дословная цитата задачи, при source acceptance - ответа человека
    status: Literal["open", "done", "deferred", "dropped"]     # deferred и dropped ставит только человек
    steps: NotRequired[list[str]]                              # область: <место>.<шаг>, которые по нему отчитываются  # вывод
    source: NotRequired[Literal["task", "acceptance"]]         # acceptance - цитата из ответа человека на приемке; пусто - task


class Proposal(TypedDict):
    action: Literal["defer", "drop"]  # что агент предлагает человеку
    reason: str                       # почему


class RequirementReport(TypedDict):
    id: int                                        # номер требования
    status: Literal["done", "partial", "none"]     # вывод: значения статуса
    evidence: list[Evidence]                       # свидетельства
    propose: NotRequired[Proposal]                 # предложение отложить или снять


class Quote(TypedDict):
    path: str   # файл на базовой ветке или contract:<владелец>/<шаг>
    quote: str  # дословная цитата


class Conflict(TypedDict):
    rule: Quote   # правило проекта, которое действует
    other: Quote  # противоположная сторона


# номер дает движок, source у такого требования - acceptance
class NewRequirement(TypedDict):
    text: str   # формулировка
    quote: str  # дословная цитата ответа человека


# схема - engine/schemas/step-report.schema.json
class StepReport(TypedDict):
    """Report of an agent step."""

    attempt: str                                       # попытка из задания
    requirements: NotRequired[list[RequirementReport]] # отчет по требованиям в области шага
    added: NotRequired[list[NewRequirement]]           # новые требования из ответа человека
    conflicts: NotRequired[list[Conflict]]             # новые расхождения правил проекта
    paths: NotRequired[list[str]]                      # маски путей, которые задача затронет: пока диффа нет, по ним отбирают правила
    commit: NotRequired[dict[str, Any]]                # поля коммита шага, который правит файлы; форму сверяет действие, которое коммитит
    data: NotRequired[dict[str, Any]]                  # поля формы шага из его контракта


# --- gates ---

class StepGateInput(GateInput):
    """Gate input on an acceptance step."""

    stage: str                                    # место этапа
    step: str                                     # шаг приемки
    report: StepReport                            # принятый отчет шага
    requirements: list[Requirement]               # требования запуска, к которым уже применен отчет
    task: NotRequired[str]                        # текст задачи: данные с kind: task из workflow.yaml; нет - значения нет
    source: NotRequired[Literal["hooks", "tool.after", "transcript"]]  # откуда события работы шага: хуки requires или сверка fallback


# --- errors ---

# тип события не объявлен или data не проходит схему типа
class EventError(ApiError):
    """Event outside its declaration."""


# текущий запуск - тот, чей шаг исполняется, вне шага - единственный незаконченный запуск ветки рабочей копии процесса; его нет
class NoRun(ApiError):
    """No current run."""


# этап не объявил имя в reads или writes, у имени в writes есть выражение или значение не того типа
class DataError(ApiError):
    """Data outside the declaration of the stage."""


# --- context ---

# файл читается из базовой ветки
class RuleRef(TypedDict):
    """Project rule from the registry."""

    id: str                                 # id записи реестра
    path: str                               # файл правила
    why: Literal["all", "paths"]            # маска на все дерево или пересечение с путями задачи


class DocRef(TypedDict):
    id: str    # id записи knowledge
    path: str  # документ по ссылке, агент открывает его сам


class OverrideRef(TypedDict):
    id: str    # id переопределения
    text: str  # дописка к промпту шага или проверяющего


class StepContext(TypedDict):
    run: str                              # id запуска
    workflow: str                         # workflow
    stage: str                            # место этапа
    step: str                             # шаг
    attempt: str                          # попытка
    role: str                             # роль
    mode: RoleMode                        # режим роли
    inputs: dict[str, Any]                # входы этапа
    data: dict[str, Any]                  # данные из reads этапа по имени; значения нет - null
    base: str                             # база диффа: параметр base шага агента, без него данные с kind: base, затем настройка base
    branch: str                           # параметр branch шага агента, без него ветка запуска
    workdir: str                          # рабочая копия запуска, в ней стоит его ветка: основной клон или tree/
    session: NotRequired[str]             # сессия агента, привязанная к запуску
    taskDir: str                          # .ah/worktrees/<ветка>/
    paths: list[str]                      # пути задачи: параметр paths шага агента, без него - из диффа, а пока диффа нет - из отчета шага
    prompts: list[str]                    # файлы текста шага: общая часть, контракт, процедура, проверяющие
    rules: list[RuleRef]                  # правила проекта по маскам и роли
    knowledge: NotRequired[list[DocRef]]  # документы раздела knowledge реестра по ссылке
    overrides: list[OverrideRef]          # переопределения этого шага
    task: NotRequired[str]                # текст задачи: данные с kind: task из workflow.yaml; нет - значения нет
    requirements: list[Requirement]       # требования в области шага
    skill: NotRequired[str]               # скилл проекта из --skill
    language: NotRequired[str]            # язык, на котором агент пишет людям


# --- expression data ${{ ... }} in workflow.yaml and stage.yaml ---

# шаг, который в этом проходе места не шел, - null целиком
class StepData(TypedDict):
    outcome: StepStatus                   # статус шага
    # Выход действия, у шага wait - данные события. У шага агента - принятый отчет одним уровнем: поля формы из data рядом с общими
    # полями commit, paths, requirements, added и conflicts, поля data нет
    output: Any
    cause: NotRequired[str]               # причина failure или error, для цепочек onFailure  # вывод


# в if шага wait .last.output - данные события-кандидата  # вывод
class LastData(StepData):
    step: str                             # id прошлого шага


# Итог последнего входа: место, которое не шло или на последнем входе пропущено, дает null. Что этап сделал, говорят данные.
class StageData(TypedDict):
    outcome: Literal["success", "failure"] | None   # статус этапа


# движок пишет ее данным с kind: failure, когда место упало; шаг и причина - как в engine/stage.failed
class StageFailure(TypedDict):
    """Last failed place of a run."""

    place: str                                      # место этапа
    step: str                                       # упавший шаг
    reason: str                                     # причина


class WorkflowData(TypedDict):
    """Workflow that runs the step."""

    name: str                             # имя workflow
    settings: dict[str, Any]              # .workflow.settings.<имя>: settings из workflow.yaml поверх них workflows.<имя>.settings конфига


class RunData(TypedDict):
    id: str                               # id запуска
    attended: bool                        # рядом есть человек; False - запуск через engine.api.workflows.start(attended=False), все роли в режиме headless (ADR 0008)
    deferred: list[int]                   # вывод: номера требований, которые человек отложил ah workflow requirement defer; производное от requirements для выражений без фильтра списка
    requirements: list[Requirement]       # текущие требования запуска, с уточнениями приемки
    change: NotRequired[int]              # вывод: .run.change - номер открытого PR по последнему действию запуска, которое открыло или прочитало PR


class _ExprContext(TypedDict):
    # В workflow.yaml - входные параметры запуска, в stage.yaml - входы этапа. Значение берут, когда считают выражение: новое
    # действует со следующего шага, а уже использованное возвращает запуск к шагу, который его использовал
    inputs: dict[str, Any]
    data: dict[str, Any]                  # последние значения данных; в stage.yaml - только имена из reads этапа
    # Действующий конфиг: разделы модулей и частей комплекта, у выключенного модуля - null. base посчитан: ключа нет - ветка
    # по умолчанию origin, не известна и она - отказ с кодом 3
    settings: dict[str, Any]
    workflow: WorkflowData                # вывод: настройки workflow только здесь, а не в .settings.<workflow>
    run: RunData                          # вывод: признаки запуска


# порядок этапов: их шагов workflow не видит, что они сделали, говорит .data
class WorkflowExprContext(_ExprContext):
    """Root of a workflow.yaml expression."""

    stages: dict[str, StageData]          # места по id


# соседей этап не видит: .data не говорит, кто записал значение
class StageExprContext(_ExprContext):
    """Root of a stage.yaml expression."""

    # Результаты текущего прохода места; прошлый заход не виден, нужное между заходами - данные. Переход назад внутри места их не
    # стирает. После stage.restarted - только шаги до того, к которому вернулся запуск
    steps: dict[str, StepData]
    last: LastData                        # прошлый исполненный шаг этого прохода


# --- journal ---

# схема конверта - engine/schemas/event.schema.json
class Event(TypedDict):
    """Journal event."""

    time: str                    # ISO 8601 UTC с миллисекундами
    run: str                     # id запуска: GUID из 36 знаков, один на все сессии запуска
    type: str                    # <владелец>/<имя>
    version: int                 # версия типа
    source: str                  # local или <место>:<задание>
    data: dict[str, Any]         # данные по схеме типа
    workflow: NotRequired[str]   # workflow запуска
    stage: NotRequired[str]      # место этапа
    step: NotRequired[str]       # шаг
    branch: NotRequired[str]     # ветка запуска: где он начат, затем - данные с kind: branch; по ней запуск находит следующий вызов
    task: NotRequired[dict[str, Any]]  # задача: входы с task: true, у которых есть значение; нет таких - поля нет
    agent: NotRequired[str]      # агент
    model: NotRequired[str]      # модель


# Длинный текст в строке, которую печатает ah workflow log show и кладет в архив ah workflow log export.
class ExportedText(TextRef):
    """Long text of an exported event."""

    file: str  # путь в каталоге запуска внутри архива


# Данные событий движка, типы - engine/events.json. Длинную строку в любых данных движок до записи заменяет на TextRef.

# message - сообщение человека со скиллом запуска, session - такое же сообщение не от человека, shell - аргумент
# ah workflow run, caller - код, который начал запуск, config - умолчание конфига.
# Аргумент сильнее сообщения, оба сильнее умолчания. Аргумент повторил значение сообщения - источником остается сообщение.
InputsSource = Literal["message", "session", "shell", "caller", "config"]  # вывод: значения
"""Source of an input parameter."""


class System(TypedDict):
    """Machine of a run."""

    os: str       # система с версией и архитектурой
    python: str   # версия Python


# По этому событию запуск восстанавливают без его машины. Агент и модель - общие поля события.
class RunStarted(TypedDict):
    kit: str                            # версия комплекта
    system: System                      # где идет запуск
    workflow: str                       # workflow
    version: int                        # version из workflow.yaml
    stage: NotRequired[str]             # место из --stage, запуск исполняет только его
    skip: NotRequired[list[str]]        # пропущенные места: флаг --skip и конфиг
    inputs: dict[str, Any]              # входные параметры, с которыми запуск начат
    sources: dict[str, InputsSource]    # источник каждого параметра, а с флагами --stage и --skip - еще stage и skip
    # Значения, с которых начинает запуск: поле input данных. У запуска одного места - еще флаги, а без флагов данных -
    # данные прошлого запуска этого workflow в том же хранилище.
    data: NotRequired[dict[str, Any]]
    files: NotRequired[dict[str, TextRef]]  # содержимое файлов, на которые указывают data, как у StageFinished
    config: dict[str, Sourced]              # действующий конфиг: ключ через точку; секретов нет
    snapshot: dict[str, TextRef]            # файлы workflow и его этапов, по которым идет запуск, по пути от каталога workflow


class SessionBound(TypedDict):
    session: str  # идентификатор сессии агента


# Правило session-bind узнало вызов по строке Correlation ID в выводе, а к запуску сессию не привязало. run - вызов начал этот
# запуск, пока сессия вела другой: она начавшая, такое событие у запуска одно, вызов ah workflow run, который запуск продолжил,
# его не пишет. resume, skip и cancel - команда из оболочки любой сессии; событие идет после событий команды, у cancel - после
# конца запуска. Вывода в хуке нет - нет и события.
class SessionCalled(TypedDict):
    command: Literal["run", "resume", "skip", "cancel"]
    session: str  # идентификатор сессии агента


# message - сообщение человека, другие не исполняются. shell - команда из оболочки: чья, говорит engine/session.called после нее,
# без него автор неизвестен - человек в терминале или агент, вывода которого хук не получил
CommandSource = Literal["message", "shell"]
"""Source of a command inside a run."""


class InputChange(TypedDict):
    """New value of a flag of a run that goes on."""

    value: Any             # новое значение
    was: Any               # прежнее
    source: InputsSource   # кто назвал новое


# Действующие флаги запуска - из engine/run.started и всех изменений после него.
class RunResumed(TypedDict):
    by: Literal["run", "next", "report", "resume"]  # вызов, который продолжил запуск
    kit: str                                        # версия комплекта: ее могли обновить посреди запуска
    inputs: NotRequired[dict[str, InputChange]]     # изменившиеся входы и skip; изменений нет - поля нет
    # Данные с input: вход изменился, а этапы их еще не писали. Поля - как у StageFinished.
    data: NotRequired[dict[str, Any]]
    versions: NotRequired[dict[str, int]]
    files: NotRequired[dict[str, TextRef]]


class RunBlocked(TypedDict):
    cause: Literal["maxIterations", "sameFinding", "error", "sameDenial"]  # какой лимит сработал
    reason: str   # причина на английском
    resume: str   # команда продолжения
    change: NotRequired[int]   # номер открытого PR запуска, как .run.change


class RunUnblocked(TypedDict):
    command: Literal["resume", "skip"]
    source: CommandSource


# итог задает сам тип события
class RunFinished(TypedDict):
    """Data of engine/run.finished."""

    output: NotRequired[dict[str, Any]]  # outputs из workflow.yaml, у запуска одного места их нет


class RunFailed(TypedDict):
    reason: str  # причина


class RunCancelled(TypedDict):
    reason: NotRequired[str]  # причина из команды
    source: CommandSource


# Имена workflow и места - поля workflow и stage самого события.

class StageStarted(TypedDict):
    iteration: int                           # номер захода на место
    reads: NotRequired[dict[str, int]]       # версии данных, которые этап читает; у имени без значения версии нет


# Данные лежат в событии конца этапа, поэтому запись и завершение не расходятся: оборванный этап не записал ничего.
# Каждое такое событие - новая версия значений, действует последняя в запуске; null - значения больше нет.
class StageFinished(TypedDict):
    data: NotRequired[dict[str, Any]]        # writes этапа по имени
    versions: NotRequired[dict[str, int]]    # версии записанных данных: 1 - первое значение за запуск
    files: NotRequired[dict[str, TextRef]]   # данные с file: true в workflow.yaml - путь к файлу: его содержимое, файл позже изменится


# Упавший шаг - последний со статусом failure за заход. Шаги, которые прошли после него, причину не меняют.
# Ни один шаг не падал - это шаг, чей переход fail кончил этап.
class StageFailed(TypedDict):
    step: str                                # упавший шаг
    reason: str                              # причина failure
    data: NotRequired[dict[str, Any]]        # writes этапа по имени
    versions: NotRequired[dict[str, int]]    # как у StageFinished
    files: NotRequired[dict[str, TextRef]]   # как у StageFinished


# Запуск вернулся к первому шагу идущего места, чей результат от нового значения стал другим: if, with или переход шага, который
# в этом проходе пройден, пропущен или идет, либо приемка сданного шага - в ней появился гейт или сменились его params. Остальное
# при сравнении прежнее. Первый - по порядку в файле. Переход назад внутри места (onFailure, next, switch) сбрасывает для сравнения
# результаты шага, к которому вернулись, и всех шагов после него по файлу, поэтому незаконченный шаг не снимают ради шага, который
# еще пойдет снова. Шаг, который шел несколько раз, берут в последний раз, пропущенный командой не сравнивают. Номера заходов на
# место и шаги прежние. Незаконченный шаг называет поле step события, поля нет - шаг не шел. Другой результат у if
# места - не это событие, а stage.skipped.
class StageRestarted(TypedDict):
    to: str                                  # шаг, к которому вернулся запуск: он и шаги после него идут снова
    changed: list[str]                       # путь выражения: inputs.<вход workflow>, data.<имя>, run.deferred, run.requirements
    attempt: NotRequired[str]                # снятая попытка шага агента, отчет по ней отклоняется


class StageSkipped(TypedDict):
    by: Literal["condition", "flag", "config", "command"]  # if места, --skip, enabled: false, ah workflow skip
    reason: str                                            # условие, имя из флага или причина из команды
    # null из writes этапа, как у StageFinished: пропуск закрывает то, что закрыло бы место; by: config не закрывает ничего
    data: NotRequired[dict[str, None]]
    versions: NotRequired[dict[str, int]]


class StepStarted(TypedDict):
    uses: str                          # действие
    iteration: int                     # номер захода на шаг
    input: NotRequired[dict[str, Any]] # with шага с посчитанными выражениями


# Что дает действие вне запуска: задачу, PR, коммит, мерж, отзыв. Вид объявляет модуль полем artifact действия в module.json,
# по нему выгрузка собирает артефакты запуска и имен модулей не знает.
ArtifactKind = Literal["task", "change", "commit", "merge", "review"]
"""Kind of an artifact."""


# По нему движок узнает открытый PR ветки задачи. Остальные поля выхода у каждого действия свои.
class ChangeArtifact(TypedDict):
    """Fields of an output with the artifact change."""

    number: int                              # номер PR
    state: NotRequired[Literal["open", "closed", "merged"]]   # поля нет - PR открыт


# статус success задает сам тип события
class StepFinished(TypedDict):
    output: NotRequired[dict[str, Any]]      # выход действия или принятый отчет агента
    artifact: NotRequired[ArtifactKind]      # вид артефакта в output; у шага wait - действия, которое он спрашивает


class StepFailedFailure(TypedDict):
    status: Literal["failure"]   # проверяемое не прошло
    findings: list[Finding]      # находки


class StepFailedError(TypedDict):
    status: Literal["error"]     # выполнить нельзя
    cause: str                   # причина


StepFailed: TypeAlias = StepFailedFailure | StepFailedError
"""Data of engine/step.failed."""


class StepRetried(TypedDict):
    retry: int   # номер повтора
    cause: str   # причина error


# новая причина ошибки опроса - новое событие, та же причина его не повторяет
class StepWaiting(TypedDict):
    attempt: NotRequired[str]  # задание агенту
    event: NotRequired[str]    # тип события шага wait
    cause: NotRequired[str]    # причина последней ошибки действия, которое спрашивает шаг wait


# пропускает только ah workflow skip
class StepSkipped(TypedDict):
    reason: str               # причина из команды


# Сообщение человека, пока запуск ждет engine/human.reply, или ah workflow accept. Сообщение, равное accept шага wait, или 1 -
# согласие, равное revise или 2 - обещание замечаний: события нет, замечания - следующее сообщение.

class HumanAccepted(TypedDict):
    accepted: Literal[True]   # ah workflow accept без --changes или ответ, равный accept шага
    source: CommandSource


class HumanChanges(TypedDict):
    accepted: Literal[False]
    text: str                 # находки человека
    source: CommandSource     # сообщение в сессии или ah workflow accept --changes


HumanReply: TypeAlias = HumanAccepted | HumanChanges
"""Data of engine/human.reply."""


# Список требований движок ведет сам: новые - из полей requirements и added принятого отчета, отложить и снять может
# только человек. Решение вернуло запуск к шагу - его исполняет та же команда.

class RequirementAdded(TypedDict):
    number: int  # номер, который дал движок
    text: str    # формулировка
    quote: str   # дословная цитата задачи или ответа человека


class RequirementDecided(TypedDict):
    number: int  # номер требования
    reason: str  # причина от человека


class StepBranched(TypedDict):
    to: str                                       # следующий шаг, у перехода между местами - место
    via: Literal["onFailure", "switch", "next"]   # какой переход


GateFinished: TypeAlias = GateResult
"""Data of engine/gate.finished."""


class _GateSkippedBase(TypedDict):
    stage: str                                    # место этапа
    step: str                                     # шаг приемки


# Гейт с requires на агенте без этих событий движок сверяет после шага по fallback: события tool.after или действие
# transcript. Сверить нечем - гейт пропускается, ah workflow run из-за этого не отказывает.
class GateSkippedByAgent(_GateSkippedBase):
    by: Literal["agent"]
    gate: str                                     # id гейта
    agent: str                                    # агент шага; пусто - хук его не назвал
    missing: list[str]                            # события requires, которых агент не шлет или хуки не передали
    reason: str                                   # нечем сверить по fallback


class GateSkippedByCondition(_GateSkippedBase):
    by: Literal["condition"]
    gate: str                                     # id гейта или checks: одно событие на все гейты раздела checks
    reason: str                                   # условие if записи acceptance


GateSkipped: TypeAlias = GateSkippedByAgent | GateSkippedByCondition
"""Data of engine/gate.skipped."""


class HookDenied(TypedDict):
    event: str    # общее событие хука
    rule: str     # правило <владелец>/<имя>
    reason: str   # причина


class HookContinued(TypedDict):
    count: int  # решений continue подряд


class AgentTaskAssigned(TypedDict):
    attempt: str     # попытка
    role: str        # роль
    mode: RoleMode   # режим роли
    prompt: str      # контракт шага <владелец>/<имя>
    text: TextRef    # задание целиком, как его получил агент
    head: str        # HEAD рабочей копии; после stage.restarted дифф шага считается от HEAD первого задания этого захода на шаг


class AgentReportAccepted(TypedDict):
    attempt: str  # попытка


class AgentReportRejected(TypedDict):
    gate: str                 # гейт приемки
    message: str              # что не так
    report: TextRef           # отклоненный отчет целиком
    attempt: NotRequired[str] # попытка


class AgentSubagent(TypedDict):
    attempt: str   # попытка шага
    subagent: str  # идентификатор субагента


# --- hooks ---

# Модуль, который ведет агентов, переводит их формат в эти типы.
# Правила хуков действуют только внутри запуска: вне его команда хука завершается с кодом 0 и пустым выводом. Исключений три.
# run-inputs разбирает сообщение со скиллом запуска, от человека или нет, до ah workflow run.
# human-command исполняет сообщение человека, которое начинается с ah workflow <команда человека>. Сессия к запуску не привязана -
# запуск берется как в терминале: --id, иначе единственный незаконченный запуск текущей ветки, его нет или их несколько - deny с тем
# же отказом, что у команды; log prune запуска не требует.
# session-bind узнает сессию, которая вызвала ah workflow run, resume, skip или cancel: в output ее tool.after стоит строка
# Correlation ID этого запуска. После run оно привязывает сессию, после остальных пишет, кто подал команду. Сессия ведет другой
# незаконченный запуск - после run правило ее не привязывает и отвечает context одной фразой: взять этот запуск себе можно
# сообщением со скиллом запуска, фраза его называет. Начал запуск этот вызов - сессия пишется начавшей.

HookEvent = Literal[
    "session.start", "prompt.submit", "tool.before", "tool.after",
    "file.read", "stop", "subagent.start", "subagent.stop",
]

# allow; deny с причиной; context - добавить текст; continue - не дать сессии завершиться
Decision = Literal["allow", "deny", "context", "continue"]
"""Decision of a hook rule."""


# Общее событие хука; поля задает event. subagent у tool.* и file.read - вызов субагента, нет - основная сессия.

class _HookInBase(TypedDict):
    agent: str                             # расширение агента
    session: str                           # идентификатор сессии агента


class SessionHookIn(_HookInBase):
    event: Literal["session.start", "stop"]


class PromptHookIn(_HookInBase):
    event: Literal["prompt.submit"]
    prompt: str                            # сообщение или ответ человека на вопрос с вариантами
    human: bool                            # сообщение от человека, а не от другой сессии или среды
    asked: NotRequired[bool]               # ответ на вопрос агента: слова варианта выбрал агент, поэтому командой и запуском он не
                                           # становится; берется из результата инструмента, а не из его входа


class ToolBeforeHookIn(_HookInBase):
    event: Literal["tool.before"]
    tool: str                              # edit у правки файла, путь - в input.path; у остальных - имя агента
    input: dict[str, Any]                  # вход инструмента
    subagent: NotRequired[str]             # идентификатор субагента


class ToolAfterHookIn(_HookInBase):
    event: Literal["tool.after"]
    tool: str                              # как у tool.before
    input: dict[str, Any]                  # вход инструмента
    exitCode: NotRequired[int]             # код выхода, только у команды оболочки
    output: NotRequired[str]               # вывод команды оболочки; агент его не отдает - поля нет
    subagent: NotRequired[str]             # идентификатор субагента


class FileReadHookIn(_HookInBase):
    event: Literal["file.read"]
    path: str                              # прочитанный файл
    subagent: NotRequired[str]             # идентификатор субагента


class SubagentHookIn(_HookInBase):
    event: Literal["subagent.start", "subagent.stop"]
    subagent: str                          # идентификатор субагента


HookIn: TypeAlias = SessionHookIn | PromptHookIn | ToolBeforeHookIn | ToolAfterHookIn | FileReadHookIn | SubagentHookIn
"""Common hook event."""


# Решение правила хука; поля задает decision.

class HookAllow(TypedDict):
    decision: Literal["allow"]


class HookDeny(TypedDict):
    decision: Literal["deny"]
    reason: str                             # причина


class HookContext(TypedDict):
    decision: Literal["context"]
    context: str                            # текст, который получает агент


class HookContinue(TypedDict):
    decision: Literal["continue"]
    message: str                            # задание шага


HookOut: TypeAlias = HookAllow | HookDeny | HookContext | HookContinue
"""Hook rule decision."""


class RunView(TypedDict):
    """Run bound to the session."""

    run: str                       # id запуска
    state: RunState                # состояние
    stage: str                     # текущее место этапа
    step: str                      # текущий шаг
    attempt: NotRequired[str]      # попытка шага агента
    procedure: NotRequired[bool]   # шаг оборачивает процедуру расширения: ее процесс правила не направляют
    inputs: dict[str, Any]         # входные параметры


# None - правило молчит, итоговое решение сводит диспетчер движка.
# Отказ только по структурным полям события - prompt, session, subagent, путь файла;
# текст команды оболочки в input правило не разбирает. Файл правила и его функция rule - spec/CONVENTIONS.md.
class HookRule(Protocol):
    """Hook rule of an owner."""

    def __call__(self, event: HookIn, run: RunView | None) -> HookOut | None: ...  # None - только у run-inputs, human-command и session-bind


# --- agent extension ---

# Расширение агента - то, у которого в capabilities есть hooks. Остальные возможности объявляет модуль агентов.

class HooksCapability(TypedDict):
    events: dict[HookEvent, list[str]]           # общее событие -> события агента
    decisions: dict[HookEvent, list[Decision]]   # решения, которые агент исполняет
    userFile: str                                  # файл хуков пользователя, сюда пишет ah sync
    sessionField: str                              # поле входа хука с идентификатором сессии
    entry: NotRequired[dict[str, Any]]             # запись события в userFile, ${Command} - команда хука
    head: NotRequired[dict[str, Any]]              # другие обязательные поля userFile


class AgentCapabilities(TypedDict):
    """Capabilities the engine reads."""

    hooks: HooksCapability
    skillPrefix: str                  # слово вызова скилла перед его именем: / или $


# Вход и выход действий, которые движок зовет у расширения агента: parse-hook, render-hook, run и transcript. Права роли и модель
# расширение берет из своих настроек.

class HookCall(TypedDict):
    agent: str                        # имя расширения без модуля
    event: str                        # событие в формате агента
    payload: dict[str, Any]           # JSON входа хука как его дал агент


class RenderHookIn(TypedDict):
    call: HookCall
    decision: HookOut


class HookReply(TypedDict):
    stdout: str                       # ответ в формате агента
    exitCode: int


class RunIn(TypedDict):
    role: str
    prompt: str                       # задание шага целиком
    attempt: str
    servers: list[str]                # серверы MCP, разрешенные роли


# шаг, агент и модель - общие поля конверта события (ADR 0009)
class Usage(TypedDict):  # вывод
    """Usage of a model."""
    inputTokens: int                  # токены входа
    outputTokens: int                 # токены выхода
    cacheTokens: NotRequired[int]     # токены кеша, если агент их сообщает
    cost: NotRequired[float]          # стоимость в USD, если агент ее сообщает


class RunOut(TypedDict):
    exitCode: int
    session: str                      # идентификатор сессии для transcript и других действий расширения
    model: NotRequired[str]           # модель, движок пишет ее в конверт события usage
    usage: NotRequired[Usage]         # расход режима headless для события usage


class TranscriptIn(TypedDict):
    session: str                      # пусто - сессия, которая зовет команду


class ToolCall(TypedDict):
    tool: str                         # как у хука tool.before
    input: dict[str, Any]
    exitCode: NotRequired[int]
    subagent: NotRequired[str]        # идентификатор субагента; нет - основная сессия
    time: str


class SubagentSpan(TypedDict):
    id: str                           # идентификатор субагента
    start: str                        # начало, RFC 3339
    end: NotRequired[str]             # конец; нет - субагент не завершился


class TranscriptOut(TypedDict):
    calls: list[ToolCall]
    subagents: list[SubagentSpan]
    model: NotRequired[str]           # модель сессии для конверта события usage
    usage: NotRequired[Usage]         # расход сессии для события usage; источник для режимов session и subagent


# role-servers: общее действие, движок отдает серверы роли расширению агента в режиме headless
class RoleServersIn(TypedDict):
    role: str                         # роль шага


# --- actions ---

class InRunContext(ActionContext):
    """Context of an action called by a run step."""

    run: str                            # id запуска
    workflow: str                       # workflow запуска
    stage: str                          # место этапа
    step: str                           # шаг
    inputs: dict[str, Any]              # входы этапа
    attempt: NotRequired[str]           # попытка шага агента
    agent: NotRequired[str]             # агент, который ведет шаг


# detect: есть ли продукт. У методологии - действие, у остальных - условие в extension.json.

class DetectIn(TypedDict):
    agent: str | None                                   # агент, который ведет шаг
    procedure: NotRequired[str]                         # процедура, ради которой спрашивают  # вывод


class DetectOut(TypedDict):
    present: bool  # продукт есть
    reason: str    # причина, ah workflow run печатает ее при отказе


# event: доставка события. Движок зовет действие event каждого подключенного модуля, который его объявил, после записи в журнал;
# сбой доставки на запуск не влияет.

class EventIn(TypedDict):
    event: Event  # событие после записи в журнал
    text: str     # текст по шаблону владельца события


# logs: журналы запусков вне машины. ah workflow log show и export зовут действие logs каждого подключенного модуля, который его
# объявил; имен модулей движок не знает. Модуль отдает каталог состояния как есть, читает его хранилище. Ответ failure или error
# команду не роняет: запуски этой машины она выводит, а причину пишет предупреждением в stderr.

class LogsIn(TypedDict):
    change: NotRequired[int]      # PR задачи
    branch: NotRequired[str]      # ветка задачи


class RemoteState(TypedDict):
    source: str                       # <место>:<задание>
    path: str                         # скачанный каталог состояния


class LogsOut(TypedDict):
    states: list[RemoteState]         # каталоги состояния запусков вне машины
