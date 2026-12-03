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

Сбой правишь сам, без конвейера `ah-issue-dev`. Упал Check release PR - PR правки в базовую ветку с
кругом ревью; release PR после ее мержа - по §11. Упал прогон релиза после мержа -
хотфикс PR в ветку выпуска без кругов ревью. Правку ведешь в копии задачи от нужной базы, сессия
релиза не правит основной клон.

Флаг `--merge human|agent` в вызове `/ah-release` задает, кто вливает release PR и PR правок; по умолчанию -
человек. При `--merge agent` release PR вливаешь ты после Ready по зеленому Check, без кругов ревью, и этот мерж
запускает выкатку; PR правки - после его проверок. Вливай, только когда защита ветки мерж пропускает: в обход
защиты не вливай, а отказ назови человеку.

Обратное слияние идет только PR из ветки `back-merge/vX.Y.Z`, которую создает `release.py back-merge`
(§11). Если ветки нет, перезапусти задачу обратного слияния или после `git fetch --tags origin` выполни
`./.harness/hooks/python.cmd .harness/kit/scripts/release/release.py back-merge --tag vX.Y.Z --ref "$(git rev-parse vX.Y.Z^{commit})"`:
команда создает ветку через API поставщика на SHA выпуска и открывает PR, только если он нужен.

Релиз ведет одна сессия: release PR и правку сбоя другая сессия не перехватывает. Если человек просит
релиз, пока его уже ведет другая сессия, назови это и не начинай второй.
