---
name: ah-release
argument-hint: "[--merge human|agent]"
description: Выпуск релиза от среза release PR до итога выката, с правкой сбоя по .harness/kit/CONTRIBUTING.md §11. Использовать, когда человек просит выпустить релиз.
---

# Релиз

Релиз выпускает сессия релиза по просьбе человека: вызов `/ah-release` или просьба словами. Начни с
`./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next release` и выполняй шаги, которые
он называет: срез, Ready release PR по зеленому Check, мерж release PR, прогон релиза, итог в release PR.
Правила веток -
[`.harness/kit/CONTRIBUTING.md` §11](../../../.harness/CONTRIBUTING.md#11-релиз-и-хотфикс).

Шаг называет свой промпт `.harness/kit/prompts/steps/<процесс>/<шаг>.md`: срез, Ready, мерж, выкатка,
обратное слияние и объезды правки сбоя `release-fix` и `release-hotfix`. Номер PR правки передай флагом
`--fix`, который называет шаг; шаги объезда печатает `plan release-fix` или `plan release-hotfix`.

Флаг `--merge human|agent` в вызове `/ah-release` задает, кто вливает release PR и PR правок; по умолчанию -
человек. При `--merge agent` release PR вливаешь ты после Ready по зеленому Check, без кругов ревью, и этот мерж
запускает выкатку; PR правки - после его проверок. Вливай, только когда защита ветки мерж пропускает: в обход
защиты не вливай, а отказ назови человеку.

Релиз ведет одна сессия: release PR и правку сбоя другая сессия не перехватывает. Если человек просит
релиз, пока его уже ведет другая сессия, назови это и не начинай второй.
