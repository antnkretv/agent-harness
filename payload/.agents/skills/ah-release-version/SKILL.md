---
name: ah-release-version
argument-hint: "[--merge human|agent]"
description: Выпускает релиз от среза release PR до итога выката, с правкой сбоя. Использовать при вызове /ah-release-version и когда человек просит выпустить релиз, срезать релизную ветку или довести выкат.
---

# Релиз

Начни с команды и выполняй шаги, которые она называет.

```bash
./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next release
```

- Инструкция шага - `.harness/kit/prompts/steps/<процесс>/<шаг>.md`. Объезды сбоя - `plan release-fix`
  и `plan release-hotfix`; номер PR правки передай флагом `--fix`, который называет шаг.
- Правила веток - [`.harness/kit/process.md` §11](../../../.harness/process.md#11-релиз-и-хотфикс).
- `--merge human|agent` (по умолчанию `human`) - кто вливает release PR и PR правок. При `agent`
  release PR вливаешь ты после Ready по зеленому Check, без кругов ревью; мерж запускает выкат.
  PR правки - после его проверок.
- Вливай, только когда защита ветки пропускает мерж; об отказе задай человеку вопрос с вариантами и рекомендацией, в обход не вливай.
- Релиз ведет одна сессия. Его уже ведет другая - скажи об этом и второй не начинай.
