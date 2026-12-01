# agent-harness

[![Последний выпуск](https://img.shields.io/github/v/release/antnkretv/agent-harness)](https://github.com/antnkretv/agent-harness/releases) ![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue) ![Linux, macOS, Windows](https://img.shields.io/badge/platforms-Linux%2C%20macOS%2C%20Windows-lightgrey)

Правила, проверки, хуки и конвейер задачи `issue-dev` для работы ИИ-агентов в репозитории проекта.
Правила, документы и скрипты комплекта ставятся локально и в git проекта не попадают.

## Требования

- `git`
- Python 3.11+ и `pip`
- Настроенный `origin` (`git remote get-url origin`)

## Быстрый старт

### 1. Инициализация в проекте

В корне репозитория проекта, в интерактивном терминале:

**Linux / macOS:**
```bash
curl -fsSL https://github.com/antnkretv/agent-harness/releases/latest/download/install.sh | bash
```

**Windows (PowerShell):**
```powershell
irm https://github.com/antnkretv/agent-harness/releases/latest/download/install.ps1 | iex
```

Установщик проверяет контрольную сумму архива, задает вопросы по конфигурации (ответы сохраняются
в `.harness/project/answers.json`) и ставит комплект.

### 2. Ветка и PR установки через агента

После инициализации файлы остаются незакоммиченными. Чтобы перенести их в ветку `chore/harness-install`
и открыть PR, попросите агента в сессии:
```text
Выполни инструкцию из .harness/kit/skills/harness-init/SKILL.md
```
Без агента - те же шаги вручную по [INSTALL.md](INSTALL.md).

### 3. Установка в рабочем окружении

Разворачивает комплект по `lock.json` у разработчика, в CI и в облачной сессии:
```bash
python3 .harness/ah.py install   # Windows: py -3 .harness/ah.py install
```
В свежем клоне выполните ее один раз вручную, если работаете без агента. Дальше ее вызывают сами:
хуки агентов при старте сессии, шаг CI `Install harness kit` и, если при установке выбраны
git-хуки, `post-checkout` и `post-merge`.

## Управление и обновление

| Задача | Команда |
| :--- | :--- |
| Обновить до новой версии (ветка и PR) | `python3 .harness/ah.py upgrade --version <версия>` |
| Изменить модули и настройки (интерактивно) | `python3 .harness/ah.py change` |
| Применить ручные правки манифеста | `python3 .harness/ah.py apply` |

Обновление из локального архива - скилл `harness-sync`, см. [INSTALL.md](INSTALL.md).

## Как это устроено

```mermaid
flowchart LR
    subgraph repo["В git проекта"]
        project[".harness/project/<br>манифест и ответы"]
        lock[".harness/state/lock.json<br>версия комплекта"]
        loader["загрузчик .harness/ah.py,<br>.harness/hooks/python.cmd"]
        entry["AGENTS.md, CLAUDE.md"]
        config["настройки агентов и CI"]
        own[".agents/<br>правила и скиллы проекта"]
    end
    subgraph local["Локально, без git"]
        kit["правила, скиллы, промпты,<br>документы, скрипты"]
        run["конвейер issue-dev,<br>гейты, хуки"]
    end
    subgraph tools["С чем работает"]
        direction LR
        agents["Claude Code, Codex, Cursor"]
        forges["GitHub, GitLab"]
        trackers["GitHub Issues, Jira"]
        stacks[".NET, TypeScript/npm,<br>другие через check"]
    end
    lock -- ah install --> local
    entry -. подключает .-> kit
    local --> tools
```

Что поддерживается и где граница поддержки - [PARAMETERS.md](PARAMETERS.md#границы-внедрения).

## Документация

- [INSTALL.md](INSTALL.md) - ручная установка, офлайн-режим, скиллы установки и обновления.
- [PARAMETERS.md](PARAMETERS.md) - модули, манифест и коды установщика.
- [MAINTAINING.md](MAINTAINING.md) - сборка архива из `develop`, проверка и выпуск.
