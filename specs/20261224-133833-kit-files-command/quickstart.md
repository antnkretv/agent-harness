# Quickstart: проверка `kit.py files`

Из корня репозитория комплекта:

```bash
payload/.harness/hooks/python.cmd tools/kit.py files
```

- Код выхода 0, `git status --short` до и после запуска одинаков.
- На базовом коммите трека `0354853`: `core` - 298, `ci` - 2, `release` - 2, `agents` - 0, итог - 460.
- Числа совпадают с подсчетом по полю `module` таблицы `files` в `kit.json` каталога, который собирает `tools/kit.py build --out <временный каталог>`.
