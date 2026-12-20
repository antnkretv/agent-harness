# ready

Release PR переходит в Ready только по зеленому Check на его голове, без `ci/gates` - по локальному `check-all.py`, и только из `release/*` или `hotfix/*`. Упал
Check - баг релиза чинится PR правки в ветку релиза с кругом ревью (§11
[`.harness/kit/process.md`](../../../process.md#11-релиз-и-хотфикс)), номер PR правки шаг принимает
флагом `--fix`. Вне сессии релиза release PR в Ready переводит `pipeline-run.py run release --until ready`;
остальные аргументы - [исполнение и подтверждения стадий](../../../../.agents/skills/ah-develop-issue/pipeline.md#исполнение-и-подтверждения-стадий).
