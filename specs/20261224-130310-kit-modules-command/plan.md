# Implementation Plan: Команда `modules` в `tools/kit.py`

**Branch**: `feat/kit-modules-command` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/20261224-130310-kit-modules-command/spec.md`

## Summary

`tools/kit.py modules` печатает идентификаторы модулей каталога, а под каждым с отступом - идентификаторы его
расширений. Это подкоманда существующего разбора аргументов; каталог дает готовый `load_catalog`.

## Technical Context

**Language/Version**: Python, стандартная библиотека

**Primary Dependencies**: `installer/catalog.py` (`load_catalog`), реестр сообщений `tools/messages.env`

**Storage**: нет, команда только читает `installer/modules.json`

**Testing**: `tools/kit.py check` и запуск команды по [quickstart.md](quickstart.md)

**Target Platform**: рабочая копия репозитория комплекта

**Project Type**: CLI сопровождающего

**Затронутые модули / слои**: `tools/kit_support`

**Constraints**: без комментариев в коде; тексты справки - в `tools/messages.env`

**Scale/Scope**: одна подкоманда, одна функция, одна строка реестра сообщений

## Constitution Check

- [x] **MVP и подтвержденная польза:** объем равен постановке; фильтров, JSON и названий нет.
- [x] **Общие требования harness:** каталог читает существующий загрузчик; новый ADR не нужен.
- [x] **Принципы продукта:** в дельте конституции их нет.

## Решения

- **Порядок модулей** - список `order`: его полноту уже сверяет `kit.py check`. Порядок ключей `modules` отклонен,
  потому что он ничего не задает.
- **Отказ на поврежденном каталоге** - существующий: каталог читается еще при импорте `installer/resources.py`, до
  разбора команды. Отдельной обработки команда не добавляет.
- **Новый тест не нужен:** функция - обход словаря без ветвлений, приемка - запуск команды.

Отдельные `research.md`, `data-model.md` и `contracts/` не заведены: неизвестных нет, данные команда не меняет,
вывод описан в спеке.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-130310-kit-modules-command/
├── spec.md
├── market.md
├── plan.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md
```

### Source Code (repository root)

```text
tools/
├── kit_support/cli.py   # функция вывода и подкоманда modules
└── messages.env         # описание команды для --help
```

**Structure Decision**: правка остается в `tools/`, в поставку проекта команда не входит.
