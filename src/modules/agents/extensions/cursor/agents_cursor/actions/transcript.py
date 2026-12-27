"""agents.transcript: Cursor cannot tell what the gates ask about."""

from core.api import ActionResult
from engine.api.types import TranscriptIn, TranscriptOut

from ..messages import msg


# Пустой ответ означал бы, что сессия ничего не делала.
def transcript(i: TranscriptIn) -> ActionResult[TranscriptOut]:
    return {"status": "error", "cause": msg("cursor_no_transcript", i["session"])}
