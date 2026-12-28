"""Methodology of a local-layer step does not write to git."""

from collections.abc import Iterator

from core.api import Finding, config, process

from ..messages import msg


def check() -> Iterator[Finding]:
    """Names methodologies that only a personal layer connects and that write files git does not ignore."""
    if config.mode() == "local":
        return
    for name, declared in config.extensions("methodology").items():
        if config.source(f"{name}.use")["source"] not in ("machine", "local"):
            continue
        # git сверяет маску и с отслеживаемыми файлами: их он не игнорирует.
        masks = [mask for mask in declared["capabilities"]["writes"]
                 if process.run(["git", "check-ignore", "-q", f":/{mask}"])["exitCode"]]
        if masks:
            yield {"ruleId": "methodology/local-writes-git", "message": {"text": msg("local_writes_git", name, ", ".join(masks))}}
