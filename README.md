# agent-harness

Оснастка и конвейер `issue-dev` для автономной разработки ИИ-агентами локально, в облаке и в CI.
Проводит задачу от планирования по спецификации до релиза и разбора алертов продакшена,
а правила, промпты и скрипты комплекта ставит локально, не засоряя git проекта.

## Требования

- `git`
- Python 3.11+ и `pip`
- Настроенный `origin` (`git remote get-url origin`)

## Что поддерживается

- **Агенты:** Claude Code, Codex, Cursor - локально, в облаке и в CI.
- **Площадки и CI:** GitHub и GitHub Actions, GitLab и GitLab Runner.
- **Задачи и уведомления:** GitHub Issues, Jira; Slack и комментарии в PR.
- **Процесс:** планирование через Spec Kit, конвейер `issue-dev` с многопроходным ревью агентами,
  Conventional Commits, gitflow, релизы по тегу.
- **Стек:** .NET (SARIF, CSharpier), Node.js и TypeScript (npm, ESLint);
  другой стек - своей командой проверки.
- **Хуки и гейты:** архитектурные гейты стеков, документы, ссылки и ADR, комментарии кода, полезность
  тестов, gitleaks, shellcheck, vale, git hooks.
- **MCP и LSP:** Context7, Parallel Search, Docker MCP Gateway, Refero, Mobbin, Aspire; диагностика стендов
  через mcp-stand; LSP (`csharp-ls` для .NET, TypeScript для Node.js).
- **Скиллы и наблюдаемость:** скиллы Aspire, Grafana LGTM, документация .NET, draw.io; разбор алертов
  через Grafana (Prometheus, Loki, Tempo) и Alertmanager.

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
хуки агентов при старте сессии, шаг CI `Install harness kit` и, если при установке включен модуль
"Git-хуки" с любым набором хуков, `post-checkout` и `post-merge`.

## Управление и обновление

| Задача | Команда |
| :--- | :--- |
| Обновить до новой версии (ветка и PR) | `python3 .harness/ah.py upgrade --version <версия>` |
| Изменить модули и настройки (интерактивно) | `python3 .harness/ah.py change` |
| Применить ручные правки манифеста | `python3 .harness/ah.py apply` |

Обновление из локального архива - скилл `harness-sync`, см. [INSTALL.md](INSTALL.md).

## Как это устроено

- **В git проекта:**
  - настройки `.harness/project/`;
  - версия комплекта `.harness/state/lock.json`;
  - загрузчик `.harness/ah.py` и `.harness/hooks/python.cmd`;
  - `AGENTS.md` и `CLAUDE.md`;
  - настройки агентов и workflow CI;
  - правила и скиллы проекта в `.agents/`.
- **Локально, без git:** правила, скиллы, документы и скрипты комплекта. Их ставит `ah install` по версии
  из `lock.json`.
- **`AGENTS.md` проекта** подключает правила комплекта одной строкой.

## Документация

- [INSTALL.md](INSTALL.md) - ручная установка, офлайн-режим, скиллы установки и обновления.
- [PARAMETERS.md](PARAMETERS.md) - модули, манифест и коды установщика.
- [MAINTAINING.md](MAINTAINING.md) - сборка архива из `develop`, проверка и выпуск.
