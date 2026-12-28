# Запуски агента в CI

> **Тип (Diataxis):** Справочник

Строки `cicd.triggers` запускает файл `ah-run.yml`, его пишет `ah sync`. Заданиям нужны секреты CI, `ah doctor` называет те, которых не хватает.

## Вход агента

Claude Code хватает одного секрета из двух:

| Секрет CI | Настройка | Что это |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | `agents.claude-code.apiKey` | Ключ API |
| `CLAUDE_CODE_OAUTH_TOKEN` | `agents.claude-code.oauthToken` | Токен подписки, его печатает `claude setup-token` |

Заданы оба - работает ключ API.

## Токен хостинга

| Хостинг | Секрет | Задание ревью |
| --- | --- | --- |
| GitHub | `GH_TOKEN` | Работает встроенным токеном задания, секрет `GH_TOKEN` не получает |
| GitLab | `GITLAB_TOKEN` | Работает с этим же токеном |

Чтобы ревью в GitHub могло одобрить PR, включи в репозитории Settings - Actions - General - "Allow GitHub Actions to create and approve pull requests". Без этого запрос правок проходит, а одобрение GitHub отклоняет, и отказ называет эту настройку.

### Права GH_TOKEN

Права fine-grained токена на репозиторий проекта по строкам. Классическому токену нужна область `repo`, а для правок `.github/workflows/` - еще `workflow`.

| Право | `issue-dev` | `reply` | `diagnose` | `release` |
| --- | --- | --- | --- | --- |
| Contents | Запись | Чтение | Чтение | Запись |
| Pull requests | Запись | Запись | - | Запись |
| Issues, если задачи в GitHub | Запись | Запись | Запись | Запись |
| Actions | Чтение | - | Запись | Чтение |
| Commit statuses | Чтение | - | - | Чтение |

- Запись Actions нужна и строке, которая выкатывает окружение заданием GitHub Actions, и строке, событие которой запускает другую строку (`on: event`).
- PR или выпуску с правкой `.github/workflows/` нужна запись Workflows.
- `ah doctor` сверяет секреты CI: ему нужно чтение Secrets, а если у окружений строк задано `protection` - и чтение Environments.

Права на Checks у fine-grained токена не бывает. С таким токеном `ah` видит задания GitHub Actions и commit statuses, а проверок сторонних приложений не видит и не ждет. Обязательными их делает защита ветки: без них GitHub не вольет PR.

## Журнал задания

В GitHub задание `ah-run.yml` печатает в свой лог журнал только своего запуска. Прошлые запуски той же задачи он не скачивает: их добавляют `ah workflow log show` и `export` на машине.
