# back-merge

Обратное слияние идет только PR из ветки `back-merge/vX.Y.Z`, которую создает `release.py back-merge`
([`.harness/kit/CONTRIBUTING.md` §11](../../../CONTRIBUTING.md#11-релиз-и-хотфикс)). Если ветки нет, перезапусти
задачу обратного слияния или после `git fetch --tags origin` выполни
`./.harness/hooks/python.cmd .harness/kit/scripts/release/release.py back-merge --tag vX.Y.Z --ref "$(git rev-parse vX.Y.Z^{commit})"`:
команда создает ветку через API поставщика на SHA выпуска и открывает PR, только если он нужен.
