# ready

Release PR переходит в Ready только по зеленому Check на его голове, без модуля `ci` - по локальному `check-all.py`, и только из среза базовой ветки. Упал
Check - баг релиза чинится PR правки в базовую ветку с кругом ревью (§11
[`.harness/kit/CONTRIBUTING.md`](../../../CONTRIBUTING.md#11-релиз-и-хотфикс)), номер PR правки шаг принимает
флагом `--fix`. Вне сессии релиза release PR в Ready переводит `pipeline-run.py run release --until ready`;
остальные аргументы - [исполнение и подтверждения стадий](../../../../.agents/skills/ah-issue-dev/pipeline.md#исполнение-и-подтверждения-стадий).
