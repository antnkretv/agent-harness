# Quickstart: список самых долгих шагов

Инструменты smoke ставит `eval "$(bash tools/smoke-tools.sh)"`.

1. Успех: `payload/.harness/hooks/python.cmd tools/kit.py check`. После строки `smoke: шагов ..., отказов 0` стоит
   список из пяти шагов по убыванию секунд, код выхода 0.
2. Отказ: в копии репозитория добавить в `SELF_TESTS` файла `tools/kit_support/smoke.py` заведомо падающий шаг
   `("probe_fail", ["false"])` и повторить команду. Список стоит после строки итога с одним отказом, ниже - находка,
   код выхода 1.
3. Без smoke: `tools/kit.py check --no-smoke`. Списка нет.
