# sync-base

Обнови сведения о базе и проверь рабочее дерево по
[`.harness/kit/CONTRIBUTING.md` §2](../../../CONTRIBUTING.md#2-ветки). Хотфикс идет от `{{git.releaseBranch}}` и в `{{git.releaseBranch}}`
(раздел `release`). Не включай чужие изменения. При грязном
дереве используй отдельный worktree или самостоятельный clone.

Когда шаг подлива не требует и что подлив делает с апрувами, - в
[сессии конвейера](../../../../.agents/skills/ah-issue-dev/pipeline.md#сессия-конвейера).
