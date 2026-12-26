"""Gate release.deploy/version-installed: the version to deploy has the kit."""

from core.api import GateResult, config, process
from core.api.types import ApiError, GateInput
from engine.api import data

from ....messages import msg

_LOCK = ".ah/lock.json"
_LIMIT = 120


def gate(input: GateInput) -> GateResult:
    name = input["gate"]
    # В режиме local .ah/ нет в git ни у одной версии.
    if config.mode() == "local":
        return {"gate": name, "status": "success"}
    version, ref = data.read("version"), data.read("ref")
    commit = _commit(ref or f"refs/tags/v{version}")
    if _git("cat-file", "-e", f"{commit}:{_LOCK}")[0] == 0:
        return {"gate": name, "status": "success"}
    return {"gate": name, "status": "failure", "findings": [{"ruleId": name, "message": {"text": msg("version_no_kit", version, _LOCK)}}]}


# Коммит мержа и тег ставит хостинг, поэтому в клоне их может не быть.
def _commit(ref: str) -> str:
    """Returns a commit of the version that the clone has."""
    if _git("cat-file", "-e", f"{ref}^{{commit}}")[0] == 0:
        return ref
    code, output = _git("fetch", "--quiet", "--no-tags", "origin", ref)
    if code:
        raise ApiError(msg("version_not_fetched", ref, output))
    return "FETCH_HEAD"


def _git(*args: str) -> tuple[int, str]:
    done = process.run(["git", *args], timeout=_LIMIT)
    if done["timedOut"]:
        raise ApiError(msg("version_late", " ".join(args), _LIMIT))
    return done["exitCode"], done["output"].strip()
