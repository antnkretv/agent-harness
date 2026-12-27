"""Long answers in parts: the process of the server keeps the last ones."""

import secrets
import sys
from collections.abc import Mapping

from core.api.types import ApiError

from ..messages import msg

_PAGE = 24000
_KEPT = 8
_KEPT_BYTES = 128 * 1024 * 1024

_results: dict[str, str] = {}


def first(text: str) -> str:
    """Returns an answer or the first part of a long one."""
    if len(text) <= _PAGE:
        return text
    while _results and (len(_results) == _KEPT or sum(map(sys.getsizeof, [*_results.values(), text])) > _KEPT_BYTES):
        del _results[next(iter(_results))]
    result_id = secrets.token_hex(8)
    _results[result_id] = text
    return _part(result_id, 0)


def following(args: Mapping[str, str]) -> str:
    """Returns the part of a kept answer that read_result asks for."""
    result_id, offset = args.get("result_id", ""), args.get("offset", "0")
    if result_id not in _results:
        raise ApiError(msg("result_absent", result_id))
    size = len(_results[result_id])
    if not offset.isdecimal() or int(offset) > size:
        raise ApiError(msg("result_offset", size))
    return _part(result_id, int(offset))


def _part(result_id: str, start: int) -> str:
    text = _results[result_id]
    end = start + _PAGE
    if end >= len(text):
        return text[start:]
    return f"{text[start:end]}\n{msg('result_rest', start, end, len(text), result_id, end)}"
