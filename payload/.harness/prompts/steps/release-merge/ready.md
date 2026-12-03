# ready

Шаги релиза, хотфикса и обратного слияния - [`.harness/kit/CONTRIBUTING.md` §11](../../../CONTRIBUTING.md#11-релиз-и-хотфикс),
состав - композиция `release` в [`.harness/kit/pipelines.json`](../../../pipelines.json), исполнители -
ее процессы в [`.harness/kit/methodology.json`](../../../methodology.json).
Здесь только то, что касается агента.

{{#if module:release/tag-flow}}Релиз по просьбе человека ведет skill [`ah-release`](../../../../.agents/skills/ah-release/SKILL.md). {{/if}}Для задачи на релиз внутри
конвейера выбери план `release`; для хотфикса используй правила ветки и целевого PR из `.harness/kit/CONTRIBUTING.md` §11. Release PR и PR обратного слияния открывает конвейер. Без доступа к его
запуску срежь релиз командой `release.py cut --push`: она создает ту же ветку и черновой PR твоими
учетными данными поставщика кода.
Release PR в Ready переводит `pipeline-run.py run release --until ready`; остальные аргументы -
[исполнение и подтверждения стадий](../../../README.md#исполнение-и-подтверждения-стадий).
