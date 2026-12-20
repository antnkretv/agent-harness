# sync-base

Обнови сведения о базе и проверь рабочее дерево по
[`.harness/kit/process.md` §2](../../../process.md#2-ветки). Хотфикс идет от `{{git.settings.releaseBranch}}` и в `{{git.settings.releaseBranch}}`
(раздел `release`). Не включай чужие изменения. При грязном
дереве используй отдельный worktree или самостоятельный clone.

Когда шаг подлива не требует и что подлив делает с апрувами, - в
[сессии конвейера](../../../../.agents/skills/ah-develop-issue/pipeline.md#сессия-конвейера).
