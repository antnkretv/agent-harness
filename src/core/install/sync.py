"""ah sync and ah upgrade: files modules keep outside .ah/ and the move to a new release."""

from collections.abc import Callable
from pathlib import Path

from ..api.types import Finding, SyncIn, SyncRecord
from ..config import machine
from ..config.effective import Config
from ..config.project import read_lock, write_lock
from ..lib.refusal import UNAVAILABLE, Refusal
from ..messages import msg
from ..registry.calls import implementers, invoke
from ..registry.declarations import Owner
from . import release
from .eject import diff, ejected_owners, owner_files
from .sync_records import SyncRecords


# warn получает предупреждение: прежние записи отложены в копию
# remove берет и отключенных владельцев.
def sync(config: Config, warn: Callable[[str], None], *, remove: bool = False) -> list[Finding]:
    """Runs sync of enabled modules and remembers what each one wrote."""
    synced = SyncRecords(config.project.root, warn)
    before, others = synced.read()
    findings: list[Finding] = []
    failed = []
    owners = list(implementers(config, "sync").values())
    if remove:
        disabled = before.keys() - {owner.id for owner in owners}
        owners += filter(None, (_former(config, owner_id) for owner_id in sorted(disabled)))
    for owner in owners:
        data: SyncIn = {"remove": remove, "previous": before.pop(owner.id, [])}
        if owner.id in others:
            data["others"] = others[owner.id]
        result = invoke(config, owner, "sync", data)
        if result["status"] == "error":
            failed.append(result["cause"])
        elif result["status"] == "failure":
            findings += result["findings"]
        elif result["status"] == "success":
            findings += result["data"]["findings"]
            synced.save(owner.id, [] if remove else result["data"]["records"])
        else:
            failed.append(msg("action_no_result", owner.id, "sync", result["status"]))
    for owner_id, records in before.items():
        left = _left(config, records)
        if left:
            files = ", ".join(sorted({record["path"] for record in left}))
            text = msg("sync_owner_disabled", owner_id, files) if _former(config, owner_id) else \
                msg("sync_owner_gone", owner_id, files)
            findings.append({"ruleId": f"{owner_id}/sync", "message": {"text": text}})
        # Без кода владельца убрать записанное некому, поэтому --remove называет файлы последний раз.
        synced.save(owner_id, [] if remove else left)
    if failed:
        raise Refusal(UNAVAILABLE, failed[0])
    return findings


# Вместе с версией - отличия файлов комплекта, которые проект скопировал.
def upgrade(config: Config) -> tuple[str, list[str]]:
    """Pins the running release and returns its version."""
    new = config.registry.release.dir
    pinned = read_lock(config.project, new)["kit"]
    if release.order(new.name) <= release.order(pinned):
        return pinned, []
    checksum = release.checksum(new)
    if not checksum:
        raise Refusal(UNAVAILABLE, msg("release_no_sum", new.name, new, "upgrade"))
    write_lock(config.project, new.name, checksum, machine.kit()["schema"])
    old = release.cached(pinned)
    diffs = []
    for _, original in ejected_owners(config):
        directory = original.dir.relative_to(new)
        if (old / directory).is_dir():
            for file in owner_files(old / directory, original.dir):
                diffs += diff(old / directory / file, original.dir / file, (directory / file).as_posix())
    return new.name, diffs


def _former(config: Config, owner_id: str) -> Owner | None:
    """Returns who implements sync under this id although the config does not enable it."""
    name, _, extension = owner_id.partition(".")
    module = config.registry.release.modules.get(name)
    owner: Owner | None = module
    if module and extension:
        try:
            owner = config.registry.extension(module, extension)
        except Refusal:
            return None  # расширение удалено или его объявление испорчено
    return owner if owner and "sync" in owner.data.get("actions", {}) else None


def _left(config: Config, records: list[SyncRecord]) -> list[SyncRecord]:
    """Returns records whose files still exist."""
    places = (config.project.root, config.project.workdir)
    return [record for record in records if any((place / Path(record["path"]).expanduser()).exists() for place in places)]
