"""ah sync: brings files outside .ah/ in line with the config."""

from ..cli.output import print_findings, warn
from ..cli.usage import Invocation
from ..config import current
from ..install.sync import sync
from ..messages import msg


def run(invocation: Invocation) -> int:
    config = current.valid()
    if config.project.workdir != config.project.root:
        warn(msg("sync_of_main_clone", config.project.config_file))
    return print_findings(sync(config, warn, remove=invocation.flag("remove")))
