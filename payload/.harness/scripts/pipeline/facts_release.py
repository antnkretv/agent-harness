from __future__ import annotations

from ci_common import msg
from facts_change import current_draft
from pipeline_facts import observes
from pipeline_state import Blocked


@observes("release-pr")
def observe_release(pipeline) -> dict:
    return current_draft(pipeline)


@observes("version-tag", "release-notice", "back-merge-pr")
def observe_delivery(pipeline) -> dict:
    raise Blocked(msg('runtime_release_completion_requires_observed_release_workflow_and_back_me'))
