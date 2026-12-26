"""Doctor check of the git module."""


def findings(repo, **config):
    repo.config(config)
    return [line for line in repo.ah("doctor").lines() if "git/base-branch" in line]


def test_base_branch_that_origin_lacks_is_a_finding(repo):
    assert not findings(repo)
    repo.git("branch", "develop")
    [line] = findings(repo, base="develop")
    assert "develop" in line
