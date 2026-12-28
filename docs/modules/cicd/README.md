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
