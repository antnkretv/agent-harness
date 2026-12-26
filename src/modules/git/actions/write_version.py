"""git.write-version: commits a version to its file."""

from core.api import ActionResult
from core.api.types import ApiError

from ..messages import msg
from ..repo import local, message, version
from ..types import WriteVersionIn, WriteVersionOut


def write_version(i: WriteVersionIn) -> ActionResult[WriteVersionOut]:
    top, file = local.top(), i["versionFile"]
    path = top / file
    try:
        text = path.read_bytes().decode()
    except UnicodeDecodeError:
        raise ApiError(msg("version_not_utf8", file)) from None
    path.write_bytes(version.replaced(text, file, i["versionField"], i["version"]).encode())
    if not local.attempt("diff", "--quiet", "HEAD", "--", file, cwd=top)[0]:
        title = message.compose({"type": "chore", "scope": "release", "summary": i["version"]}, local.current())
        local.git("commit", "--quiet", "--message", title, "--", file, cwd=top)
    return {"status": "success", "data": {"commit": local.git("rev-list", "-1", "HEAD", "--", file, cwd=top)}}
