# Quickstart: сводка находок по файлам в kit.py check

Запуск из корня репозитория, Python и git в PATH. Нарушения вноси временно и потом убери.

1. **Без находок.** `python3 tools/kit.py check --no-smoke` - код 0, сводки нет.
2. **Несколько файлов и находка без файла.** Создай `payload/extra.py` с комментарием, удали
   `payload/.gitattributes` и добавь в `overrides` файла `payload/.harness/templates/variables.json` запись
   `"commit/lost": []`. Запусти `python3 tools/kit.py check --no-smoke`: код 1, под прежним списком первая строка
   `payload/extra.py: 2`, среди остальных `payload/.gitattributes` и "без файла", затем строка общего числа и время.
   Сумма чисел равна общему числу.
3. **Синтаксическая ошибка.** Создай `tools/broken.py` с незакрытой скобкой. Код 1, в сводке `tools/broken.py`.
4. **Один файл под разными именами.** Допиши в конец `payload/.harness/scripts/check/check-docs.py` строки `# note` и
   `X = "claude"`, в конец `payload/.harness/scripts/check/check-adr-refs.py` - `# note`. Запусти
   `python3 tools/kit.py check --no-smoke`: первая строка сводки `payload/.harness/scripts/check/check-docs.py: 2`, вторая -
   `payload/.harness/scripts/check/check-adr-refs.py: 1`.
