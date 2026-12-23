"""Declaration of the reply workflow: files and where the answer goes."""


def test_files_refer_to_what_exists(workflow):
    assert not workflow.findings
    assert not workflow.unread()
    assert not workflow.unwritten()
    assert not workflow.carried()
    assert not workflow.last()


def test_inputs_that_name_the_task(workflow):
    assert workflow.names() == {"change", "issue", "comment"}


def test_answer_of_the_agent_goes_to_the_change_or_the_issue_of_the_mention(workflow):
    assert (workflow.writers("answer"), workflow.readers("answer")) == ({"answer"}, {"post": "required"})
    assert {step["id"]: step["uses"] for step in workflow.stages["post"]["steps"]} == {
        "change": "git.comment", "issue": "tracker.comment"}
