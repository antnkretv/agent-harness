"""Contract of a storage: what services ask it for and what any adapter behind it guarantees."""

from collections.abc import Callable, Collection, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, Protocol

from ..lib.refusal import UNAVAILABLE, Refusal

LOCK_WAIT = 30.0
"""Seconds a group waits for the groups of other processes."""

SetAside = Callable[[Path, Path], None]
"""Gets the data of another format version and the copy they are kept in."""


# База занята дольше предела, повреждена или недоступна. Исключения провайдера наружу не выходят.
class StorageError(Refusal):
    """Refusal of a storage with exit code 3."""

    def __init__(self, text: str) -> None:
        super().__init__(UNAVAILABLE, text)


class Reader(Protocol):
    """Reading inside one group."""

    # без stream - записи всех потоков; из labels подходят записи, у которых каждая названная метка имеет одно из значений
    def records(self, stream: str | None = None, labels: Mapping[str, Collection[str]] | None = None) -> list[Any]:
        """Returns bodies of records in their order."""

    # значения нет - None
    def value(self, space: str, key: str) -> Any:
        """Returns the JSON value of a key."""

    def values(self, space: str) -> dict[str, Any]:
        """Returns all values of a space by key."""

    # текста нет - None
    def text(self, sha256: str) -> str | None:
        """Returns a long text by the hash of its UTF-8 bytes."""


# Группа видит то, что сама записала.
class Writer(Reader, Protocol):
    """Reading and writing inside one group."""

    def append(self, stream: str, labels: Mapping[str, str], body: Any) -> None:
        """Adds a JSON record to the end of the common order."""

    def put(self, space: str, key: str, value: Any) -> None:
        """Gives a key a JSON value instead of the former one."""

    # ключа нет - не ошибка
    def remove(self, space: str, key: str) -> None:
        """Removes a key with its value."""

    # один текст держат несколько потоков, хранится он один раз
    def keep(self, stream: str, text: str) -> str:
        """Stores a long text for a stream and returns its hash."""

    # текст уходит с последним потоком, который его держит
    def drop(self, stream: str) -> None:
        """Removes a stream with its records and long texts."""


# Гарантии любого адаптера; их проверяет общий набор тестов tests/core/test_storage.py.
# - Группа writing пишется целиком или никак: исключение внутри нее и обрыв процесса не оставляют ничего.
# - Группы writing всех процессов идут по одной, поэтому запись не теряется и порядок записей у процессов общий.
# - Группа reading до своего конца видит одно состояние - после последней законченной группы writing.
# - Обрыв процесса в любой момент не портит уже записанное и не оставляет занятой блокировки.
# - Группа ждет чужую не дольше wait секунд, затем StorageError.
# - Данные другой версии формата уходят в копию. В ее имени есть версия, прежнюю копию она не заменяет, хранилище начинает
#   пустым, и set_aside вызывает только процесс, который сделал копию.
# - Что лежит в каталоге, знает только адаптер. После группы открытых файлов нет: каталог сохраняют и переносят целиком,
#   вместе со всеми файлами, и из копии каталога читается все записанное. Файл .gitignore в каталоге чужой.
# - Рядом с классом стоит FORMAT - целый номер версии формата.
class Storage(Protocol):
    """Data in a directory that an adapter keeps."""

    def __init__(self, directory: Path, set_aside: SetAside, *, wait: float = LOCK_WAIT) -> None: ...

    def reading(self) -> AbstractContextManager[Reader]:
        """Opens a group that only reads."""

    # группа внутри группы ждала бы саму себя
    def writing(self) -> AbstractContextManager[Writer]:
        """Opens a group that is written at its end."""

    # вместе с отложенными копиями; каталога нет - 0, и он не создается
    def size(self) -> int:
        """Returns the bytes the data take on the disk."""

    def compact(self) -> None:
        """Gives the space of removed data back to the disk."""

    def discard_copies(self) -> None:
        """Deletes the copies of other format versions."""
