# agent-harness

Конвейер для автономной разработки ИИ-агентами локально, в облаке и в CI.
Проводит задачу от планирования до релиза и разбора алертов на проде.

## Требования

- `git`
- `bash 3.2`
- Python 3.11.4+ и `pip`

## Что поддерживается

- **Агенты:** Claude Code, Codex, Cursor - локально, в облаке и в CI.
- **Площадки и CI:** GitHub и GitHub Actions, GitLab и GitLab Runner.
- **Задачи:** GitHub Issues, Jira.
- **Уведомления:** Slack, комментарии в PR.
- **Процессы:** GitHub Spec Kit, конвейер `ah-issue-dev`, Conventional Commits, gitflow, релизы.
- **Стек:** .NET (SARIF, CSharpier), Node.js и TypeScript (npm, ESLint).
- **Хуки и гейты:** архитектурные гейты, целостность ссылок, полезность тестов, gitleaks, shellcheck, vale, git hooks.
- **Шаблоны:** ADR, документация, комментарии, PR, уведомления.
- **MCP и LSP:** диагностика стендов; LSP (`csharp-ls` для .NET, TypeScript для Node.js).
- **Observability:** разбор алертов через Grafana (Prometheus, Loki, Tempo) и Alertmanager.

## Быстрый старт

### 1. Установка и настройка

#### 1.1 Запустите скрипт:

**Linux / macOS:**

```bash
curl -fsSL https://github.com/antnkretv/agent-harness/releases/latest/download/install.sh | bash
```

**Windows (PowerShell):**

```powershell
irm https://github.com/antnkretv/agent-harness/releases/latest/download/install.ps1 | iex
```

Установщик задаст вопросы и установит комплект в репозиторий и в кеш (`~/.cache/agent-harness-<версия>/`).

#### 1.2 Попросите агента:

```text
Выполни инструкцию из ~/.cache/agent-harness-<версия>/kit/skills/harness-init/SKILL.md
```

- Создаст ветку
- Проверит готовность окружения
- Исправит ошибки
- Проведет ревью и откроет PR
- Напишет отчет

### 2. Использование

#### 2.1 Разработка по конвейеру

В новой сессии введите:

```
/ah-issue-dev [флаги] <ключ задачи в трекере или постановка>
```

| Флаг             | Что задает                                      | Значения                                    | По умолчанию                                       |
| ---------------- | ----------------------------------------------- | ------------------------------------------- | -------------------------------------------------- |
| `--base <ветка>` | ветка, от которой режется задача и куда идет PR | имя ветки                                   | `git.baseBranch` в `manifest.json`                 |
| `--review`       | где идет ревью                                  | `local`, `ci`                               | `modules.agents.settings.review` в `manifest.json` |
| `--rounds`       | максимальное кол-во кругов ревью                | `<N>`, `max` - без предела, `0` - без ревью | 5 кругов                                           |
| `--merge`        | кто вливает PR                                  | `human`, `agent`                            | `human`                                            |
| `--checks`       | где провести проверки перед PR Ready            | `ci`, `local`. `none`                       | `ci`                                               |

- Флаги задаются первыми в сообщении сразу после вызова скилла.
- Одна сессия - одна задача. Прерванную задачу сессия продолжает с незакрытого шага. Новая задача в той же сессии передается новой сессии с флагами текущей, а сама сессия выступает оркестратором. 
- PR в Ready переводится автоматически после ревью и проверок.

#### 2.2 Релиз

```
/ah-release [--merge human|agent]
```

| Флаг      | Что задает                         | Значения         | По умолчанию |
| --------- | ---------------------------------- | ---------------- | ------------ |
| `--merge` | кто вливает release PR и PR правок | `human`, `agent` | `human`      |

- Сессия релиза делает срез release PR из базовой ветки, ждет мержа релизного PR, ждет CD релиза, пишет итог в release PR и открывает обратный мерж в базовую ветку.
- PR в Ready переводится автоматически после проверок.

### 3. Обслуживание

| Задача | Команда |
| :--- | :--- |
| Обновить до новой версии | `python3 .harness/ah.py upgrade --version <версия>` |
| Изменить конфигурацию | `python3 .harness/ah.py change` |
| Применить ручные правки манифеста | `python3 .harness/ah.py apply` |

На Windows вместо `python3` - `py -3`.

## Как устроен

- **В git:**
  - настройки под проект (манифест) `.harness/project/manifest.json`;
  - версия комплекта `.harness/project/lock.json`;
  - скрипт обслуживания `.harness/ah.py`;
  - настройки агентов и workflow CI;
- **Вне git:** правила, скиллы, документы и скрипты комплекта. Устанавливается хуком старта сессии - `SessionStart` у Claude Code и Codex, `sessionStart` и `workspaceOpen` у Cursor, в CI - шаг установки.