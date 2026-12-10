# Окружение агента: подготовка сессии и раннера

> **Тип (Diataxis):** Справочник

Как облачная сессия агента и раннер CI получают тулчейн проекта. Что задает проект - setup script,
`setup.session`, `agents.envScript`, версии инструментов - [справочник параметров](../reference/harness-parameters.md#настройки-окружения).

## Python

Интерпретатор выбирает [`python.sh`](../../payload/.harness/lib/python.sh); из CI, хуков и терминала зови
[`python.cmd`](../../payload/.harness/hooks/python.cmd), сопровождающий из PowerShell -
[`tools/python.ps1`](../../tools/python.ps1). Windows берет `py -3`, без него - первый `python` вне
WindowsApps. Дочерние процессы идут через `sys.executable`, потоки и файлы - в UTF-8. Ненулевой код
возвращается вызывающему: другой интерпретатор после ошибки не выбирается.

## Две фазы

| Фаза | Скрипт | Когда | Отказ |
| --- | --- | --- | --- |
| снапшот окружения | [`cloud-setup.sh`](../../payload/.harness/utils/provisioning/scripts/cloud-setup.sh) | при сборке окружения облачного агента | ненулевой код на обязательном инструменте |
| старт сессии | [`session-start.sh`](../../payload/.harness/hooks/session-start.sh) | каждый старт удаленной сессии | ненулевой код на `ensure-stack.sh` и профиле Bash; PowerShell и LSP необязательны |

- **Обязательное** - то, без чего гейты стека не проверяют код: SDK .NET, Node, npm, профиль Bash.
- **Снапшот не переносит экспорт переменных**, поэтому `session-env.sh` подключается в `~/.bashrc` и
  первый файл профиля, а для неинтерактивных команд агента - в `AGENT_ENV_FILE`.
- **Ссылки агентов** ставит `agent_links.py` первым шагом старта, в `ah install` и перед сессией CI.
- **Установку запускай от пользователя сессии:** от root она меняет файлы старта root.
- **Локальная сессия:** хук старта только убирает влитые задачи в фоне.

## Подключение по агентам

| Агент | Снапшот | Старт сессии |
| --- | --- | --- |
| Claude Code web | setup script окружения | хук `SessionStart` в `.claude/settings.json` |
| Cursor Cloud | `install` в `.cursor/environment.json` | `.cursor/start.sh`, хуки `sessionStart` и `workspaceOpen` |
| Codex | setup script облачного окружения | хук `SessionStart` в `.codex/hooks.json` |

- **Claude Code web:** setup script идет до запуска при промахе кеша, около 5 минут, и ненулевой код
  роняет создание сессии. Хук идет на каждой сессии с таймаутом 900 с и при ошибке сессию не
  останавливает. Поэтому в setup script - общий тулчейн, в хук - зависимости ветки.
- **Сбой setup script** у Cursor и Codex никто не повторяет: окружение пересобирают.
- **Codex** исполняет хуки проекта только из доверенного слоя `.codex/` после одобрения командой `/hooks`.
- **Cursor CLI:** закрепленный установщик комплекта - Linux и macOS. На Windows CLI ставит его
  собственный установщик, а проходы берут последнюю версию из `versions` рядом с `cursor-agent.cmd`.

## Установщики и версии

Установщики - [`utils/provisioning/scripts/`](../../payload/.harness/utils/provisioning/scripts/): `ensure-<инструмент>.sh`
модуля или стека, которому инструмент нужен; раннер GitHub зовет те же скрипты с `--ci`, а Node и .NET
ставит действиями `.github/actions/setup-*`. Версия инструмента живет в одном машинном источнике
стека, копии сверяет гейт `tool-pins`. Источник версии CLI агента - `cli` его расширения `agents`.
