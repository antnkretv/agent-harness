from __future__ import annotations

SMOKE_ANSWERS = ("modules.agents=claude-code,codex,cursor", "modules.ci=on", "modules.review=on",
                 "modules.issue-agent=on", "modules.release=tag-flow", "modules.notifications=forge,slack",
                 "modules.alert-triage=on", "modules.alert-triage.settings.grafana=https://telemetry.example.com",
                 "modules.alert-triage.settings.pathsFile=deploy/edge.py",
                 "modules.prose=on", "modules.secret-scan=on", "modules.shell-scripts=on")
FORGE_ANSWERS = ("modules.forge=github", "modules.forge.extensions.github.settings.repo=example/smoke",
                 "modules.tracker=github-issues", "modules.tracker.extensions.github-issues.settings.repo=example/smoke")
TOOL_ANSWERS = ("modules.sdd=speckit",)
# Значения настроек каталога в переборе матрицы по имени настройки: обязательных и необязательных, которые матрица задает.
MATRIX_VALUES = {"repo": "example/smoke", "project": "acme/smoke", "url": "https://example.com",
                 "projects": "PROJ", "grafana": "https://telemetry.example.com", "pathsFile": "deploy/edge.py",
                 "list": '[{"name": "production", "url": "https://mcp.example.com/mcp"}]'}
STACK_ANSWERS = {
    "dotnet": ("apps.dotnet.solution=src/Sample.slnx", "apps.dotnet.path=src", "apps.dotnet.stack=dotnet",
               "apps.dotnet.check=dotnet build Sample.slnx -c Release && dotnet test Sample.slnx -c Release --no-build",
               'apps.dotnet.entries={"format": {"command": "dotnet tool restore && dotnet tool run csharpier check ."}, '
               '"lint": {"command": "dotnet build Sample.slnx -c Release"}, '
               '"analyze": {"command": "dotnet build Sample.slnx -c Release"}, '
               '"test": {"command": "dotnet test Sample.slnx -c Release --no-build"}}',
               'apps.dotnet.waivers={"architecture": "в образце нет архитектурных тестов"}'),
    "node": ("apps.web.path=apps/web", "apps.web.stack=node", "apps.web.check=npm run check",
             'apps.web.entries={"format": {"command": "npm run lint"}, "lint": {"command": "npm run lint"}, '
             '"analyze": {"command": "npm run typecheck"}, "architecture": {"command": "npm run lint"}, '
             '"test": {"command": "npm run test"}}',
             "apps.web.configs=apps/web/eslint.config.js"),
}
APP_IDS = {"node": "web", "dotnet": "dotnet"}
def stack_answers(adapters) -> list[str]:
    found = [answer for adapter in adapters for answer in STACK_ANSWERS[adapter]]
    if adapters:
        found.append("apps=" + ",".join(APP_IDS[adapter] for adapter in ("node", "dotnet") if adapter in adapters))
    return found


GITLAB_CI = ".gitlab/ci/harness.yml"
SMOKE_STAND_URL = "https://mcp.example.com/mcp"
GITLAB_ANSWERS = ("modules.agents.settings.developer=cursor", "modules.agents.settings.reviewer=cursor", "modules.ci=on", "modules.review=on",
                  "modules.issue-agent=on", "modules.release=tag-flow",
                  'modules.forge.extensions.gitlab.settings.runners={"review": ["docker"]}',
                  "modules.stands=mcp-stand",
                  'modules.stands.extensions.mcp-stand.settings.list=[{"name": "production", "url": "%s"}]' % SMOKE_STAND_URL)
GITLAB_PIPELINES = ("common", "harness", "events", "review", "agent", "release")
CI_PATHS = (".github/workflows", ".github/actions", ".gitlab/ci", ".gitlab-ci.yml")
CILESS = {"github": ("https://github.com/example/smoke.git", ("modules.forge=github", "modules.forge.extensions.github.settings.repo=example/smoke")),
          "gitlab": ("git@gitlab.example.com:acme/platform/smoke.git",
                     ("modules.forge=gitlab", "modules.forge.extensions.gitlab.settings.project=acme/platform/smoke",
                      "modules.forge.extensions.gitlab.settings.url=https://gitlab.example.com", "modules.tracker=jira",
                      "modules.tracker.extensions.jira.settings.url=https://example.atlassian.net",
                      "modules.tracker.extensions.jira.settings.projects=PROJ"))}
NODE_FILES = (".harness/kit/lib/eslint-boundaries.js", ".harness/kit/scripts/check/check-node-adapter.py")
DOTNET_FILES = (".harness/dotnet/Harness.Build.targets", ".harness/kit/scripts/check/check-build-diagnostics.py")
IDENTITY = {"GIT_AUTHOR_NAME": "smoke", "GIT_AUTHOR_EMAIL": "smoke@example.invalid",
            "GIT_COMMITTER_NAME": "smoke", "GIT_COMMITTER_EMAIL": "smoke@example.invalid"}
EDITED = ".agents/skills/ah-issue-dev/delegated-task.md"
