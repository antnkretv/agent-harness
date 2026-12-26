"""Action types and git hosting extension interface of the git module."""
from typing import Any, Literal, NotRequired, Protocol, TypeAlias, TypedDict

from core.api.types import ActionResult, Empty, Finding, InitIn, InitOut, Slots

Flow = str                            # значение из настройки branch-flows
CommitType = str                      # значение из настройки commit-types
RefTemplate = Literal["commit-title", "branch-name", "release-branch", "hotfix-branch", "back-merge-branch"]
"""Template setting by which parse-ref parses and render-ref builds a name."""
IssueLink = Literal["Closes", "Refs"]
MergeMethod = Literal["squash", "merge", "rebase"]
Verdict = Literal["approve", "changes"]


class ChangeRef(TypedDict):
    number: int                       # номер PR или MR


# Движок повторяет шаг после обрыва и после нового значения посреди запуска. Действие узнает сделанное и второй раз его не делает.

# --- общий код модуля ---

# start: чужая ветка - отказ; тип коммита без записи в type-flows дает flow chore
# Ветка задачи уже есть - берет ее: без своих коммитов ставит на base, с ними не двигает; worktree действует в обоих случаях
class StartIn(TypedDict):
    issue: NotRequired[str]           # ключ задачи; без трекера - нет, ветка без ключа по шаблону branch-name
    type: NotRequired[CommitType]     # тип работы, из него flow ветки по type-flows; сильнее issueType
    issueType: NotRequired[str]       # тип задачи трекера; тип коммита по настройке issueTypes, иначе chore  # вывод
    summary: str                      # заголовок задачи или текст задачи без трекера, из него slug
    base: str                         # база ветки задачи; пусто - настройка base; нет на origin - пушится, в нее откроют PR
    worktree: bool                    # отдельная рабочая копия tree/


class StartOut(TypedDict):
    branch: str                       # имя ветки по шаблону branch-name
    base: str                         # база ветки: вход base, без него настройка base
    taskDir: str                      # .ah/worktrees/<ветка>/
    tree: NotRequired[str]            # путь tree/ при worktree


# parse-ref зовут start и гейт git/commit-format
class ParseRefIn(TypedDict):
    kind: Literal["commit-title", "branch"]   # branch - по шаблонам branch-name, release-branch, hotfix-branch, back-merge-branch
    text: str


# Итог разбора; вариант задает valid и шаблон, который подошел (template).

class InvalidRef(TypedDict):
    valid: Literal[False]
    errors: list[str]                 # что расходится с шаблоном и списками commit-types, branch-flows


class CommitTitleRef(TypedDict):
    valid: Literal[True]
    template: Literal["commit-title"]
    type: CommitType
    summary: str                      # описание
    scope: NotRequired[str]
    breaking: NotRequired[bool]
    key: NotRequired[str]             # ключ задачи в регистре трекера


class TaskBranchRef(TypedDict):
    valid: Literal[True]
    template: Literal["branch-name"]
    flow: Flow
    summary: str                      # slug
    key: NotRequired[str]             # ключ задачи в регистре трекера


class VersionBranchRef(TypedDict):
    valid: Literal[True]
    template: Literal["release-branch", "hotfix-branch"]
    version: str


class BackMergeBranchRef(TypedDict):
    valid: Literal[True]
    template: Literal["back-merge-branch"]
    tag: str


ParseRefOut: TypeAlias = InvalidRef | CommitTitleRef | TaskBranchRef | VersionBranchRef | BackMergeBranchRef
"""Parsed commit title or branch name."""


# render-ref: пустая переменная выпадает вместе со своими скобками и разделителем; им берет имена веток workflow release
class RenderRefIn(TypedDict):
    kind: RefTemplate
    vars: dict[str, str]              # переменные шаблона: Type, Scope, Breaking, IssueKey, IssueKeyLower, Summary, Flow, Slug, Version, Tag


class RenderRefOut(TypedDict):
    name: str                         # имя ветки или заголовок коммита


# поля - переменные шаблонов commit-title и commit-message модуля git; вход git.commit и git.squash
class CommitFields(TypedDict):
    """Commit fields of an agent step report."""

    type: str                         # значение из настройки git commit-types
    scope: NotRequired[str]           # пусто - без скобок
    breaking: NotRequired[bool]       # знак ! в заголовке
    summary: str                      # описание заголовка
    body: NotRequired[str]            # тело, предел слов - настройка git commitBodyWords


class CommitIn(TypedDict):
    branch: str                       # ветка задачи; HEAD рабочей копии должен быть на ней, иначе error
    issue: NotRequired[str]           # ключ задачи, переменная IssueKey; без трекера - нет
    message: NotRequired[dict[str, Any]]   # CommitFields из отчета шага: .steps.<шаг>.output.commit; коммитить нечего - любые или нет


class CommitOut(TypedDict):
    commit: str                       # sha; пусто - диффа нет, коммита нет  # вывод
    title: str                        # заголовок по шаблону commit-title; коммита нет - пусто
    files: list[str]                  # файлы коммита


# sync-base и push сначала вливают коммиты этой же ветки с origin: в нее могли влить PR дочернего запуска
# Правки рабочей копии sync-base сохраняет: вливание их задело бы - не вливает, success. Слияние уже начато - отдает его конфликты
class SyncBaseIn(TypedDict):
    branch: str
    base: str


class SyncBaseOut(TypedDict):
    head: str                         # голова после синхронизации
    conflicts: list[str]              # файлы с конфликтом, слияние заканчивает следующий git.commit


# push: force запрещен; коммиты origin с веткой не сливаются - error; пушить нечего - success с той же головой
class PushIn(TypedDict):
    branch: str


class PushOut(TypedDict):
    head: str


class HeadIn(TypedDict):
    branch: str


class HeadOut(TypedDict):
    head: str


# squash схлопывает все коммиты ветки от базы; error: база или ветка выпуска
# push - с lease на голову origin, которую последней запушил комплект; чужой push в ветку - error
# У ветки открытый PR, ее коммиты держит другая ветка, или в ветку на origin влили PR - история остается, squash ничего не пушит,
# выход - голова ветки
# При push: false история ветки, которая уже есть на origin, тоже остается. Чужой push - error, пока его коммитов нет
# в локальной ветке, после вливания история остается
# При открытом PR и коммитах дочерней ветки история остается и при чужом push. Локальная ветка отстала от origin - error
class SquashIn(TypedDict):
    branch: str
    issue: NotRequired[str]           # ключ задачи в заголовке, как у CommitIn
    base: NotRequired[str]            # пусто - настройка base
    message: CommitFields
    push: bool


class SquashOut(TypedDict):
    commit: str
    head: str


class NextVersionIn(TypedDict):
    versionFile: NotRequired[str]     # пусто - версия только в тегах
    versionField: NotRequired[str]    # путь через точки в .json, иначе regex с одной группой
    kind: Literal["release", "hotfix", "prerelease"]
    version: NotRequired[str]         # ручная версия, флаг --version
    branch: NotRequired[str]          # ветка выпуска для prerelease; нет - текущая


class NextVersionOut(TypedDict):
    version: str                      # X.Y.Z или X.Y.Z-rc.N
    tag: str                          # vX.Y.Z...
    fromSha: str                      # коммит для ветки или тега: голова базы, у hotfix - старший выпущенный тег vX.Y.Z без rc, у prerelease - голова ветки выпуска
    content: NotRequired[str]         # файл версии с новой версией - вход write-file; нет без versionFile  # вывод


class WriteVersionIn(TypedDict):
    versionFile: str
    versionField: str
    version: str


class WriteVersionOut(TypedDict):
    commit: str


class HandoffIn(TypedDict):
    branch: str


class HandoffOut(TypedDict):
    takeCommand: str                  # обратная команда ah git take


class TakeIn(TypedDict):
    branch: str


class TakeOut(TypedDict):
    taskDir: str


# cleanup возвращает основной клон на базу, только если он стоит на удаляемой ветке; чужие рабочие копии не трогает; ветки уже нет - success
class CleanupIn(TypedDict):
    merged: list[str]                 # ветки, влитые по данным хостинга


class CleanupOut(TypedDict):
    removed: list[str]
    kept: list[str]                   # голова не сохранена в базе PR, в копии есть незакоммиченные правки, копия чужая или заперта


# --- git-хостинг ---

class Comment(TypedDict):
    id: str
    author: str
    body: str


class Thread(TypedDict):
    id: str
    resolved: bool
    path: NotRequired[str]
    line: NotRequired[int]
    comments: list[Comment]


class Change(TypedDict):
    number: int
    url: str
    state: Literal["open", "closed", "merged"]
    draft: bool
    labels: list[str]
    base: str
    head: str                         # ветка
    headSha: str
    mergeSha: NotRequired[str]        # коммит мержа у state merged, кто бы ни влил
    files: list[str]
    body: str
    comments: list[Comment]
    reviews: list[Comment]
    threads: list[Thread]
    issue: NotRequired[str]           # ключ задачи, с которой связан PR; нет - связи нет


# Поиск PR: по номеру, по ветке или без них - PR ветки задачи. У ветки нет PR - failure, хостинг не ответил - error.

class GetChangeByNumber(TypedDict):
    number: int


class GetChangeByBranch(TypedDict):
    branch: str


GetChangeIn: TypeAlias = GetChangeByNumber | GetChangeByBranch | Empty
"""Input of get-change."""


# open-change: у ветки уже есть открытый PR - обновляет его заголовок, тело, базу и связь, блоки git.comment в описании остаются
# created: false и у PR, который открыл оборванный вызов: события change.opened у него нет
# number - обновить только этот PR: он уже влит или закрыт - success без правок: ветка не пушится, новый PR не открывается
class OpenChangeIn(TypedDict):
    number: NotRequired[int]
    branch: str
    base: str
    title: str                        # заголовок по шаблону commit-title
    slots: Slots                      # значения слотов шаблона change-body; готовый текст агент не передает; без значения строка выпадает
    draft: bool                       # только у нового PR
    issue: NotRequired[str]
    link: NotRequired[IssueLink]      # Refs - при требовании, которое отложил человек


class OpenChangeOut(TypedDict):
    number: int
    url: str
    created: bool                     # False - PR уже был (идемпотентность)
    state: NotRequired[Literal["open", "closed", "merged"]]   # нет - PR открыт
    link: Literal["Closes", "Refs", ""]   # связь с задачей; пусто - без трекера


class CloseChangeIn(TypedDict):
    number: int
    slots: Slots                      # слоты шаблона close-change; без значения строка выпадает, пустой комментарий - error


# merge вливает в базу PR, она бывает и не базой проекта. failure: конфликт, база ушла вперед, голова уже другая;
# error: PR закрыт без мержа, нет прав или одобрения, которое требует защита ветки. PR уже влит, кто бы ни влил, - success с его коммитом
class MergeIn(TypedDict):
    number: int
    headSha: str                      # ожидаемая голова
    method: MergeMethod


class MergeOut(TypedDict):
    sha: str


class SetBaseIn(TypedDict):
    number: int
    base: str


# ответ в тред ревью - действие reply-thread; без marker повтор узнают по последнему комментарию PR: он свой и с тем же текстом
class CommentIn(TypedDict):
    number: int
    marker: NotRequired[str]          # короткий id: обновить текст с этим маркером вместо нового, прячет его расширение
    place: NotRequired[Literal["comment", "description"]]  # нет - comment; description - блок в описании PR, нужен marker
    slots: Slots
    template: str                     # id шаблона <владелец>/<имя>


class CommentOut(TypedDict):
    id: str
    url: str


# повтор ничего не меняет: метка уже на месте или уже снята, события на хостинге нет
class LabelIn(TypedDict):
    number: int
    add: list[str]
    remove: list[str]


# submit-review: готовый отзыв учетной записи CI на ту же голову новее after - второй не публикуется, в ответе его id
class SubmitReviewIn(TypedDict):
    number: int
    headSha: str
    after: NotRequired[str]           # id отзыва прошлого круга, как у GetReviewIn
    verdict: Verdict
    body: str
    findings: list[Finding]           # находки проверяющих; в построчные комментарии переводит расширение


class SubmitReviewOut(TypedDict):
    id: str


# get-review: последний отзыв учетной записи CI на голову headSha: его узнают по скрытой пометке комплекта, автор - бот или участник проекта
class GetReviewIn(TypedDict):
    number: int
    headSha: str
    after: NotRequired[str]           # id отзыва: он сам и отзывы до него не считаются; пусто - считается любой
    beforeLabel: NotRequired[str]     # метка: считаются отзывы до ее последней установки по истории PR; пусто или ее не ставили - любой


class ReviewFinding(Finding):
    thread: NotRequired[str]          # id треда замечания для reply-thread


class GetReviewOut(TypedDict):
    id: str                           # пусто - отзыва нет
    verdict: Verdict | Literal[""]    # пусто - отзыва нет
    body: str
    findings: list[ReviewFinding]     # замечания отзыва; у замечания без строки в диффе треда нет


class ThreadAnswer(TypedDict):
    thread: str
    body: str


# reply-thread: такой же ответ комплекта в треде уже есть - второй не пишет
class ReplyThreadIn(TypedDict):
    number: int
    answers: list[ThreadAnswer]       # ответы шага fix на треды одним вызовом


class ResolveThreadIn(TypedDict):
    number: int
    thread: str


class CreateBranchIn(TypedDict):
    name: str
    sha: str


class CreateTagIn(TypedDict):
    name: str
    sha: str
    message: NotRequired[str]


class WriteFileIn(TypedDict):
    branch: str
    path: str
    content: str
    message: str                      # заголовок по шаблону commit-title; остальное дает шаблон commit-message


class WriteFileOut(TypedDict):
    commit: str


class FileUrlIn(TypedDict):
    path: str
    ref: NotRequired[str]
    line: NotRequired[int]


class FileUrlOut(TypedDict):
    url: str


class ChangeOpened(TypedDict):
    """Data of the git/change.opened event."""
    number: int
    url: str
    branch: str
    draft: bool


class ChangeMerged(TypedDict):
    """Data of the git/change.merged event."""
    number: int
    sha: str                          # коммит мержа
    base: str


# метод на каждое действие by: extension
class Hosting(Protocol):
    """Interface of git.* extensions."""
    def get_change(self, i: GetChangeIn, /) -> ActionResult[Change]: ...
    def open_change(self, i: OpenChangeIn, /) -> ActionResult[OpenChangeOut]: ...
    # PR уже не черновик - success
    def mark_ready(self, i: ChangeRef, /) -> ActionResult[Empty]: ...
    def close_change(self, i: CloseChangeIn, /) -> ActionResult[Empty]: ...
    def merge(self, i: MergeIn, /) -> ActionResult[MergeOut]: ...
    # после смены базы workflow зовет шаг sync-base
    def set_base(self, i: SetBaseIn, /) -> ActionResult[Empty]: ...
    def comment(self, i: CommentIn, /) -> ActionResult[CommentOut]: ...
    def label(self, i: LabelIn, /) -> ActionResult[Empty]: ...
    def submit_review(self, i: SubmitReviewIn, /) -> ActionResult[SubmitReviewOut]: ...
    def get_review(self, i: GetReviewIn, /) -> ActionResult[GetReviewOut]: ...
    def reply_thread(self, i: ReplyThreadIn, /) -> ActionResult[CommentOut]: ...
    def resolve_thread(self, i: ResolveThreadIn, /) -> ActionResult[Empty]: ...
    def create_branch(self, i: CreateBranchIn, /) -> ActionResult[Empty]: ...
    def create_tag(self, i: CreateTagIn, /) -> ActionResult[Empty]: ...
    def write_file(self, i: WriteFileIn, /) -> ActionResult[WriteFileOut]: ...
    def file_url(self, i: FileUrlIn, /) -> ActionResult[FileUrlOut]: ...
    def init(self, i: InitIn, /) -> ActionResult[InitOut]: ...
