# Implementation Plan: Роли файлов поставки в kit.py

**Branch**: `feat/kit-roles` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `spec.md`

## Summary

Подкоманда `roles` печатает итоговые роли файлов поставки и число файлов у каждой. Состав с уже примененными `pathRules`
отдает `manifest()`, которым пользуется `check`: своего разбора `installer/kit.json` команда не заводит.

## Technical Context

**Language/Version**: Python, минимальная версия - запись `python` в [`installer/kit.json`](../../installer/kit.json)

**Primary Dependencies**: стандартная библиотека

**Storage**: нет

**Testing**: автотест не нужен: логика сводится к подсчету и сортировке готовых данных. Проверка - [quickstart.md](quickstart.md) и
`kit.py check --adapters`

**Target Platform**: командная строка сопровождающего и CI

**Project Type**: инструмент сборки комплекта

**Затронутые модули / слои**: `tools/kit_support`, реестр сообщений `tools/messages.env`

**Constraints**: тексты справки - в `tools/messages.env`; комментариев в коде комплекта нет

**Scale/Scope**: одна подкоманда, около 450 файлов поставки

## Constitution Check

- [x] **MVP и подтвержденная польза:** итоговые роли поиском по `installer/kit.json` не получить; объем равен заказу, человек подтвердил его в [уточнениях](spec.md#clarifications).
- [x] **Общие требования harness:** план их не нарушает, ADR не нужен.
- [x] **Принципы продукта:** в дельте конституции их нет.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-142903-kit-roles/
├── spec.md
├── market.md
├── plan.md
├── quickstart.md
├── tasks.md
└── checklists/requirements.md
```

`research.md`, `data-model.md` и `contracts/` не нужны: неизвестных и новых сущностей нет, инструмент внутренний.

### Source Code (repository root)

```text
tools/
├── kit_support/cli.py   # обработчик и подкоманда roles
└── messages.env         # строка справки
```

**Structure Decision**: обработчик живет в `cli.py` рядом с `check`: отдельный модуль ради одной функции лишний.
