# Implementation Plan: Понятные отказы команды vendor

**Branch**: `fix/vendor-clear-failures` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/20261224-085805-vendor-clear-failures/spec.md`

## Summary

`tools/kit.py vendor` до первой записи проверяет, что нужные первоисточнику `git` и `uvx` есть в `PATH`, а с
`--update` - и то, что первоисточник вернул `HEAD`. Команда сначала получает все первоисточники во временный
каталог, сверяет, что в них есть каждый каталог из `tools/vendor.json`, и только потом пишет поставку. Условие
не выполнено - команда завершается сообщением из `tools/messages.env`.

## Technical Context

### Инструменты комплекта (`tools/`)

**Language/Version**: Python, стандартная библиотека; интерпретатор выбирает `payload/.harness/hooks/python.cmd`

**Primary Dependencies**: `git`; `uvx` - для первоисточника с полем `render` в `tools/vendor.json`

**Storage**: нет

**Testing**: ручной прогон по [quickstart.md](quickstart.md); `tools/kit.py check`

**Target Platform**: машина сопровождающего: Linux, macOS, Windows

**Project Type**: CLI

**Затронутые модули / слои**: `tools/kit_support/vendor.py`, `tools/messages.env`

**Constraints**: тексты отказов - в реестре `tools/messages.env`; `git` запускает обертка `source.git`

**Scale/Scope**: одна команда, три сообщения

## Constitution Check

- [x] **MVP и подтвержденная польза:** объем - постановка, ответ в Clarifications и отказ на каталоге, которого нет у первоисточника: без него команда удаляла поставленный скилл и завершалась с кодом 0.
- [x] **Общие требования harness:** требования не нарушены; порог ADR не пройден - границы и зависимости прежние.
- [x] **Принципы продукта:** в дельте конституции их нет.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-085805-vendor-clear-failures/
├── spec.md
├── market.md
├── plan.md
├── research.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md
```

`data-model.md` и `contracts/` не нужны: сущностей нет, команда внутренняя.

### Source Code (repository root)

```text
tools/
├── kit_support/vendor.py   # проверка инструментов, HEAD и каталогов, порядок "получить все, потом писать"
└── messages.env            # kit_vendor_tool_missing, kit_vendor_head_missing, kit_vendor_place_missing
```

**Structure Decision**: правка в модуле команды. Общая обертка `source.git` не меняется: имя репозитория знает только `vendor`.

Новых тестов нет: `.agents/rules/ah-test-usefulness.md` не допускает тест скрипта вне самопроверок поставки, а `vendor` в поставку не входит.
