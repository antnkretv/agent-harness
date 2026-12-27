"""Action types and tracker extension interface of the tracker module."""
from typing import Any, Literal, NotRequired, Protocol, TypedDict

from core.api.types import ActionResult, Empty, InitIn, InitOut, Slots

# reopened - команда переоткрыть; без такого статуса у трекера задача после нее читается и ищется как open
Status = Literal["open", "in-progress", "closed", "reopened"]


class IssueRef(TypedDict):
    key: str                          # ключ в регистре трекера: 42, PROJ-101
    url: NotRequired[str]


class Comment(TypedDict):
    id: str
    author: str
    body: str
    fromHuman: bool                   # человек, а не бот комплекта


class Issue(TypedDict):
    key: str
    url: str
    title: str
    body: str                         # текст людей: данных комплекта и связи с PR в нем нет
    status: Status
    type: NotRequired[str]            # переменная Type заголовка: поле трекера или метка, bug - Bug, enhancement и feature - Feature
    priority: NotRequired[str]        # переменная Priority
    area: NotRequired[str]            # переменная Area: компонент или метка области
    labels: list[str]
    assignees: list[str]
    comments: list[Comment]
    editedByHuman: NotRequired[bool]  # последнюю правку заголовка или текста сделал человек, а не агент или комплект; нет - неизвестно


class FindIn(TypedDict):
    label: NotRequired[str]
    text: NotRequired[str]
    status: NotRequired[Status]


class FindOut(TypedDict):
    issues: list[IssueRef]


class TitleVars(TypedDict):
    Summary: str
    Type: NotRequired[str]
    Priority: NotRequired[str]
    Area: NotRequired[str]


# повтор возвращает открытую задачу владельца токена с тем же заголовком и текстом, если поиск трекера ее уже показывает
class CreateIn(TypedDict):
    title: TitleVars                  # заголовок собирает расширение по настройке title
    body: str
    labels: NotRequired[list[str]]


class UpdateIn(TypedDict):
    key: str
    title: NotRequired[TitleVars]
    body: NotRequired[str]
    labels: NotRequired[list[str]]    # добавляются, прежние метки остаются


class FindOrCreateIn(TypedDict):
    dedupKey: str                     # например alertname/<component>[/<group>]
    create: CreateIn


class FindOrCreateOut(TypedDict):
    issue: IssueRef
    created: bool
    reopened: bool


# без маркера повтор возвращает последний комментарий задачи, если его с тем же текстом написал комплект
class CommentIn(TypedDict):
    key: str
    marker: NotRequired[str]          # короткий идентификатор, его прячет расширение; свой комментарий с ним обновляется
    template: str                     # id шаблона <владелец>/<имя>
    slots: Slots


class CommentOut(TypedDict):
    id: str
    url: str


class SetStatusIn(TypedDict):
    key: str
    status: Status


class AssignIn(TypedDict):
    key: str
    user: NotRequired[str]            # без значения - владелец токена


class LinkChangeIn(TypedDict):
    key: str
    changeUrl: str


class IssueData(TypedDict):
    data: dict[str, Any]              # данные комплекта, JSON


class SetDataIn(TypedDict):
    key: str
    data: dict[str, Any]


class Tracker(Protocol):
    """Interface of tracker.* extensions."""
    def get_issue(self, i: IssueRef, /) -> ActionResult[Issue]: ...
    def find(self, i: FindIn, /) -> ActionResult[FindOut]: ...
    def create(self, i: CreateIn, /) -> ActionResult[IssueRef]: ...
    def update(self, i: UpdateIn, /) -> ActionResult[Empty]: ...
    # закрытую задачу переоткрывает
    def find_or_create(self, i: FindOrCreateIn, /) -> ActionResult[FindOrCreateOut]: ...
    def comment(self, i: CommentIn, /) -> ActionResult[CommentOut]: ...
    # статус уже такой - success
    def set_status(self, i: SetStatusIn, /) -> ActionResult[Empty]: ...
    def assign(self, i: AssignIn, /) -> ActionResult[Empty]: ...
    # зовут, если хостинг не связывает задачу с PR сам по Closes и Refs
    def link_change(self, i: LinkChangeIn, /) -> ActionResult[Empty]: ...
    # способ хранения данных в задаче выбирает расширение
    def get_data(self, i: IssueRef, /) -> ActionResult[IssueData]: ...
    def set_data(self, i: SetDataIn, /) -> ActionResult[Empty]: ...
    def init(self, i: InitIn, /) -> ActionResult[InitOut]: ...
