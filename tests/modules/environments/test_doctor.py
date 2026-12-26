"""Doctor check of the environments module."""


def test_trigger_with_an_environment_that_has_no_deploy_is_a_finding(stand):
    fake = {"path": str(stand.fake("environments.fake"))}
    stand.config({"environments": {"prod": fake, "demo": {**fake, "deploy": {"job": "deploy"}}}, "cicd": {
        "path": str(stand.fake("cicd.fake")), "triggers": {
            "ship": {"on": "manual", "workflow": "release", "environment": "prod"},
            "show": {"on": "manual", "workflow": "issue-dev", "environment": "demo"},
            "diagnose": {"on": "manual", "environment": "prod"},   # только читает окружение
            "reply": {"on": "mention"}}}})
    [line] = [line for line in stand.ah("doctor").lines() if "environments/deploy-set" in line]
    assert "ship" in line and "prod" in line
