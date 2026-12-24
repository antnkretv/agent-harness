# Implementation Plan: сводка находок по файлам в kit.py check

**Branch**: `feat/check-findings-per-file` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/20261224-152110-check-findings-per-file/spec.md`

## Summary

Проверка печатает под списком находок число находок на файл по убыванию. Все находки проходят через одну функцию вывода,
поэтому сводка строится там по тексту находок, сами проверки не меняются.

## Technical Context

Приложений в `apps[]` манифеста фича не трогает: правка в инструменте сопровождения комплекта.

**Language/Version**: Python, только стандартная библиотека

**Storage**: нет

**Testing**: `kit.py check` и сценарии [quickstart.md](quickstart.md); новых автотестов нет: у вывода `kit.py` нет своего набора тестов, а сценарии проверяют его целиком

**Затронутые модули / слои**: `tools/kit_support/cli.py`, реестр `tools/messages.env`

**Constraints**: список находок, строка общего числа, строка времени и код возврата прежние

**Scale/Scope**: один модуль и две строки реестра сообщений

## Constitution Check

- [x] **MVP и подтвержденная польза:** только заказанная сводка, без флагов и форматов.
- [x] **Общие требования harness:** не нарушены, новый ADR не нужен: граница и контракт поставки не меняются.
- [x] **Принципы продукта:** проверка общая для комплекта, данных пользователей нет.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-152110-check-findings-per-file/
├── spec.md
├── market.md
├── plan.md
├── research.md
├── quickstart.md
└── tasks.md
```

Сущностей и внешних интерфейсов у фичи нет, поэтому `data-model.md` и `contracts/` не заведены.

### Source Code (repository root)

```text
tools/
├── messages.env          # строка сводки и подпись "без файла"
└── kit_support/cli.py    # подсчет и печать сводки
```

**Structure Decision**: сводка живет рядом с функцией `failed`, которая печатает список и общее число находок.
