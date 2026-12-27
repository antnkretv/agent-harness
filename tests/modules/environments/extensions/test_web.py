"""environments.web: a stand that is deployed to and has an address, but no access to its host."""

SHA = "a" * 40
CHANGE = {"name": "site", "ref": "feature/7", "sha": SHA}


def test_stand_without_a_host_is_deployed_to_and_has_no_server(stand):
    stand.config({"environments": {"site": {
        "use": "web", "modes": ["change"], "url": "https://${Slug}.example.com", "deploy": {"run": 'echo "$AH_SHA" > ".fake/$AH_SLUG"'},
        "revision": "cat .fake/${Slug}"}}})
    stand.write(".fake/feature-7", "old")
    assert stand.done("get-deploy", **CHANGE) == {"state": "pending"}
    assert stand.done("deploy", mode="change", **CHANGE) == {"url": "https://feature-7.example.com"}
    assert stand.done("get-deploy", **CHANGE) == {"state": "success"}
    assert stand.done("servers") == {}
    assert not [line for line in stand.ah("doctor").lines() if "environments" in line]
