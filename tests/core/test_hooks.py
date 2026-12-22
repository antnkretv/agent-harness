"""ah hook outside a run."""

import json


def test_outside_run_hook_is_silent(project):
    result = project.ah("hook", "fake", "stop", input=json.dumps({"agent": "fake", "session": "s1", "event": "stop"}))
    assert (result.code, result.out) == (0, "")


def test_hook_without_cached_release_is_silent(project):
    project.lock(kit="9.9.9")
    result = project.ah("hook", "fake", "stop", input="{}")
    assert (result.code, result.out, result.err) == (0, "", "")
