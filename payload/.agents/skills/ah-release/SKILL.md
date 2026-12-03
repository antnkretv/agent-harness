---
name: ah-release
argument-hint: "[--merge human|agent]"
description: Выпуск релиза от среза release PR до итога выката, с правкой сбоя по .harness/kit/CONTRIBUTING.md §11. Использовать, когда человек просит выпустить релиз.
---

# Релиз

Релиз выпускает сессия релиза по просьбе человека: вызов `/ah-release` или просьба словами. Начни с
`./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next release` и выполняй шаги, которые
он называет: срез, Ready release PR по зеленому Check, ожидание мержа и прогона релиза, итог в release PR.
Правила веток -
[`.harness/kit/CONTRIBUTING.md` §11](../../../.harness/CONTRIBUTING.md#11-релиз-и-хотфикс).

Сбой правишь сам, без конвейера `ah-issue-dev`. Упал Check release PR - PR правки в базовую ветку с
кругом ревью; release PR после ее мержа - по §11. Упал прогон релиза после мержа -
хотфикс PR в ветку выпуска без кругов ревью. Правку ведешь в копии задачи от нужной базы, сессия
релиза не правит основной клон. PR правки вливает человек. Флаг `--merge agent` в вызове `/ah-release`
поручает мерж тебе, когда защита ветки PR пропускает. Release PR вливает человек всегда.

Обратное слияние идет только PR из ветки `back-merge/vX.Y.Z`, которую создает `release.py back-merge`
(§11). Если ветки нет, перезапусти задачу обратного слияния или после `git fetch --tags origin` выполни
`./.harness/hooks/python.cmd .harness/kit/scripts/release/release.py back-merge --tag vX.Y.Z --ref "$(git rev-parse vX.Y.Z^{commit})"`:
команда создает ветку через API поставщика на SHA выпуска и открывает PR, только если он нужен.

Релиз ведет одна сессия: release PR и правку сбоя другая сессия не перехватывает. Если человек просит
релиз, пока его уже ведет другая сессия, назови это и не начинай второй.
