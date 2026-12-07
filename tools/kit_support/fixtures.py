from __future__ import annotations

SMOKE_ANSWERS = ("modules.agents=claude-code,codex,cursor", "modules.review=on",
                 "modules.issue-agent=on", "modules.release=tag-flow", "modules.notifications=forge,slack",
                 "modules.alert-triage=on", "modules.alert-triage.settings.grafana=https://telemetry.example.com",
                 "modules.alert-triage.settings.pathsFile=deploy/edge.py")
FORGE_ANSWERS = ("modules.forge=github", "modules.forge.extensions.github.settings.repo=example/smoke",
                 "modules.tracker=github-issues", "modules.tracker.extensions.github-issues.settings.repo=example/smoke")
TOOL_ANSWERS = ("modules.sdd=speckit",)
MATRIX_REFUSALS = ((("modules.tracker=off", "modules.issue-agent=on"), "modules.issue-agent"),
                   (("modules.forge=off",), "modules.forge"),
                   (("modules.agents=claude-code", "modules.agents.settings.developer=codex"), "modules.agents.settings.developer"),
                   (("extras=notifications", "modules.notifications=forge"), "modules.notifications"))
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
NODE_APP_ANSWERS = ("apps=frontend", "apps.frontend.path=src/Frontend", "apps.frontend.stack=node",
                    "apps.frontend.check=npm run check",
                    'apps.frontend.entries={"format": {"command": "npm run lint"}, "lint": {"command": "npm run lint"}, '
                    '"analyze": {"command": "npm run typecheck"}, "architecture": {"command": "npm run lint"}, '
                    '"test": {"command": "npm run test"}}',
                    "apps.frontend.configs=src/Frontend/eslint.config.js")


def stack_answers(adapters) -> list[str]:
    found = [answer for adapter in adapters for answer in STACK_ANSWERS[adapter]]
    if adapters:
        found.append("apps=" + ",".join(APP_IDS[adapter] for adapter in ("node", "dotnet") if adapter in adapters))
    return found


SMOKE_APP_PATHS = {"node": "apps/web", "dotnet": "src"}
GITLAB_CI = ".gitlab/ci/harness.yml"
SMOKE_STAND_URL = "https://mcp.example.com/mcp"
GITLAB_ANSWERS = ("modules.agents.settings.developer=cursor", "modules.agents.settings.reviewer=cursor", "modules.review=on",
                  "modules.issue-agent=on", "modules.release=tag-flow",
                  'modules.forge.extensions.gitlab.settings.runners={"review": ["docker"]}',
                  "modules.stands=mcp-stand",
                  'modules.stands.extensions.mcp-stand.settings.list=[{"name": "production", "url": "%s"}]' % SMOKE_STAND_URL)
LSP_CONFIG = ".lsp-mcp.json"
STACK_LSP = {"dotnet": ["csharp"], "node": ["typescript"]}
GITLAB_PIPELINES = ("harness", "events", "review", "agent", "tracker", "release")
NODE_FILES = (".harness/kit/lib/eslint-boundaries.js", ".harness/kit/scripts/check/check-node-adapter.py")
DOTNET_FILES = (".harness/dotnet/Harness.Build.targets", ".harness/kit/scripts/check/check-build-diagnostics.py")
DECISIONS = {"stacks": ["dotnet"], "modules.agents": ["cursor"],
                     "modules.forge": "github", "modules.tracker": "github-issues"}
IDENTITY = {"GIT_AUTHOR_NAME": "smoke", "GIT_AUTHOR_EMAIL": "smoke@example.invalid",
            "GIT_COMMITTER_NAME": "smoke", "GIT_COMMITTER_EMAIL": "smoke@example.invalid"}
EDITED = ".agents/skills/ah-issue-dev/delegated-task.md"
HOOKED = ".harness/kit/hooks/agent-gate.py"
HOOK_CALL = {"tool_name": "Read", "tool_input": {"file_path": "README.md", "path": "README.md"}}
SMOKE_SESSION = "smoke-pipeline"


