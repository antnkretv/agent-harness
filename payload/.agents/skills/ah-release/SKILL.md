---
name: ah-release
argument-hint: "[--merge human|agent]"
description: Выпускает релиз проекта от среза release PR до итога выката, с правкой сбоя по .harness/kit/process.md §11. Использовать, когда человек вызывает /ah-release или просит выпустить релиз, срезать релизную ветку или довести выкат.
---

# Релиз

Начни с команды и выполняй шаги, которые она называет: срез, Ready release PR по зеленому Check, мерж
release PR, прогон релиза, итог в release PR.

```bash
./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next release
```

- Инструкция шага - `.harness/kit/prompts/steps/<процесс>/<шаг>.md`. Объезды сбоя - `plan release-fix`
  и `plan release-hotfix`; номер PR правки передай флагом `--fix`, который называет шаг.
- Правила веток - [`.harness/kit/process.md` §11](../../../.harness/process.md#11-релиз-и-хотфикс).
- `--merge human|agent` (по умолчанию `human`) - кто вливает release PR и PR правок. При `agent`
  release PR вливаешь ты после Ready по зеленому Check, без кругов ревью; мерж запускает выкатку.
  PR правки - после его проверок.
- Вливай, только когда защита ветки пропускает мерж; отказ назови человеку, в обход не вливай.
- Релиз ведет одна сессия. Его уже ведет другая - скажи об этом и второй не начинай.
