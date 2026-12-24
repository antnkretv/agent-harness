# Implementation Plan: Самые долгие шаги smoke в выводе проверки

**Branch**: `feat/smoke-slowest-steps` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/20261224-154341-smoke-slowest-steps/spec.md`

## Summary

`tools/kit.py check` после строки итога smoke печатает пять самых долгих шагов всех сценариев. Каждый шаг при
регистрации записывает время от конца предыдущего шага; отметка конца шага одна на весь smoke, потому что сценарии идут
подряд. Выбор способа замера - [research.md](research.md), проверка - [quickstart.md](quickstart.md).

## Technical Context

Приложений в манифесте `.harness/project/manifest.json` нет, правка лежит в инструментах комплекта.

**Language/Version**: Python; версию задает запуск `payload/.harness/hooks/python.cmd`

**Primary Dependencies**: стандартная библиотека

**Storage**: нет

**Testing**: новых тестов нет: вывод скрипта проверяет запуск `tools/kit.py check`

**Target Platform**: Linux и macOS; на Windows smoke не идет

**Project Type**: команда сопровождающего

**Затронутые модули / слои**: `tools/kit_support/smoke.py`, `tools/messages.env`

**Constraints**: число шагов, отказов и код выхода не меняются; комментариев в коде комплекта нет

**Scale/Scope**: 252 шага в прогоне без приложений

## Constitution Check

- [x] **MVP и подтвержденная польза:** только список из постановки, без флага, порога и хранения прошлых прогонов.
- [x] **Общие требования harness:** не нарушены; решение ниже порога ADR.
- [x] **Принципы продукта:** в дельте конституции их нет.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-154341-smoke-slowest-steps/
├── spec.md
├── market.md
├── plan.md
├── research.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md
```

`data-model.md` и `contracts/` не нужны: данные не хранятся, внешнего интерфейса нет.

### Source Code (repository root)

```text
tools/
├── messages.env             # заголовок списка
└── kit_support/
    └── smoke.py             # время шага и печать списка
```

**Structure Decision**: каждый шаг регистрирует `Smoke.check`: он записывает время и отказ, `Smoke.expect` зовет его после
своей команды. Список печатает функция `smoke` сразу после итога, поэтому `cli.py` не меняется. Основной сценарий работает
в своей папке `main`, как остальные: строка списка называет сценарий именем его папки.
