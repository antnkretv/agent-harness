"""Storage of the kit: the contract and, in one line, the adapter behind it."""

from .contract import LOCK_WAIT, Reader, SetAside, Storage, StorageError, Writer
from .database.storage import FORMAT, DatabaseStorage as open_storage

__all__ = ["FORMAT", "LOCK_WAIT", "Reader", "SetAside", "Storage", "StorageError", "Writer", "open_storage"]
