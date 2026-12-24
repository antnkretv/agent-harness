# Implementation Plan: Прежний и новый коммит в выводе vendor --update

**Branch**: `feat/vendor-update-commits` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/20261224-161334-vendor-update-commits/spec.md`

## Summary

Команда запоминает закрепленный коммит до замены на HEAD первоисточника и по паре коммитов выбирает сообщение:
сдвинулся, прежний или закреплен впервые. Без `--update` печатается нынешнее сообщение.

## Technical Context

Правка идет в инструменте сопровождающего вне приложений манифеста.

**Language/Version**: Python, стандартная библиотека

**Primary Dependencies**: git и uvx, как сейчас

**Storage**: `tools/vendor.json`, формат не меняется

**Testing**: `tools/kit.py check --adapters` и ручной прогон по [quickstart.md](quickstart.md). Нового теста нет: текст вывода инструмента критерий полезности не защищает

**Target Platform**: машина сопровождающего

**Project Type**: CLI

**Затронутые модули / слои**: `tools/kit_support/vendor.py`, реестр `tools/messages.env`

**Constraints**: тексты вывода живут в `tools/messages.env`; комментариев в коде нет

**Scale/Scope**: одна функция и три сообщения

Неизвестных нет, поэтому `research.md` не нужен. Новых данных и внешних контрактов нет: `data-model.md` и `contracts/` не нужны.

## Constitution Check

- [x] **MVP и подтвержденная польза:** объем равен постановке и ответу в `## Clarifications`.
- [x] **Общие требования harness:** не нарушены, решения выше порога ADR нет.
- [x] **Принципы продукта:** в дельте конституции их нет.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-161334-vendor-update-commits/
├── spec.md
├── market.md
├── checklists/requirements.md
├── plan.md
├── quickstart.md
└── tasks.md
```

### Source Code (repository root)

```text
tools/
├── kit_support/vendor.py   # выбор сообщения по прежнему и новому коммиту
└── messages.env            # три сообщения для --update
```

**Structure Decision**: выбор сообщения остается в `vendor.py` рядом с печатью; новых модулей нет.
