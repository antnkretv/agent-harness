# Окружение агента: подготовка сессии и раннера

> **Тип (Diataxis):** Справочник

Как облачная сессия агента и раннер CI получают тулчейн проекта. Набор шагов задает манифест
`.harness/project/manifest.json`: решение .NET
`backend/dotnet.solution` и `.node-version` в корне. Установщики инструментов приходят с модулями,
которым инструмент нужен. Версии инструментов хранятся в машинных источниках, установщики -
официальные.

## Python

Интерпретатор выбирает [python.sh](../../payload/.harness/lib/python.sh). В Bash подключи библиотеку и вызови
`harness_python`. Из CI, хуков и терминала вызывай [python.cmd](../../payload/.harness/hooks/python.cmd): в Bash
адаптер использует ту же библиотеку, в Windows CMD передает аргументы выбранному интерпретатору.
Из PowerShell вызывай [python.ps1](../../payload/.harness/hooks/python.ps1): он передает аргументы тому же launcher
без потерь, включая кавычки, пустые строки и кириллицу, и возвращает код завершения Python.

`HARNESS_PYTHON` задает явный путь к интерпретатору, например к Python виртуального окружения.
Переменная сохраняется в режимах `review`, `reply` и при переходе через `--read-only-fallback`;
учетные данные фильтруются как прежде.

Без `HARNESS_PYTHON` Windows берет `py -3`, а без Python Launcher - первый `python` из PATH вне
WindowsApps; Linux и macOS берут `python3`. Заглушку WindowsApps Windows берет, только когда
другого `python` нет: она сама сообщает, что Python не установлен.

`doctor` проверяет версию выбранного интерпретатора через ту же обертку. Дочерние процессы Python
запускаются через `sys.executable` и остаются в выбранном окружении. Стандартные потоки и файлы по
умолчанию работают в UTF-8, включая Windows. Ненулевой код Python возвращается вызывающему; другой
интерпретатор после ошибки не выбирается.

Библиотека входит в ядро архива и устанавливается в `.harness/lib`. Автономные поставки проекта
включают тот же файл при упаковке и не зависят от checkout исходников комплекта.

## Две фазы

| Фаза | Скрипт | Когда идет | Что делает |
| --- | --- | --- | --- |
| снапшот окружения | [`cloud-setup.sh`](../../payload/.harness/provisioning/scripts/cloud-setup.sh) | один раз при сборке окружения облачного агента, после `install` комплекта по lock | Vale, shellcheck; .NET SDK и PowerShell при решении .NET; Node и npm при `.node-version`; языковые серверы стеков `dotnet` и `node`; затем шаги проекта `setup.snapshot` манифеста |
| старт сессии | [`session-start.sh`](../../payload/.harness/hooks/session-start.sh) | каждый старт сессии: [ссылки агентов](#ссылки-агентов) и уборка задач в фоне; остальное - только удаленной | тулчейн по манифесту, окружение сессии с расширением `agents.envScript`, языковые серверы стеков, зависимости репозитория и `core.hooksPath`, затем шаги проекта `setup.session` манифеста |

`session-start.sh` пишет вывод шагов в журнал `.git/harness/session-start.log`, а в сессию отдает
одну строку итога. При отказе шага подготовки или шага проекта он называет шаг и последние строки
его вывода.

`cloud-setup.sh` называет неудачный шаг. Отказ обязательного шага - Vale, shellcheck, .NET SDK,
Node, npm или профиля Bash - дает ненулевой код: окружение без инструмента гейтов не считается
подготовленным. PowerShell и языковые серверы необязательны: их отказ называется, подготовка
продолжается. Хук старта сессии синхронный: сборки и гейты ждут конца подготовки.

Шаг, который не переживает снапшот окружения, например демон контейнеров, впиши командой в список
`setup.session` [манифеста](../reference/harness-parameters.md#манифест-проекта). Хук старта удаленной сессии и
старт машины Cursor (`start` в `.cursor/environment.json` зовет `.cursor/start.sh --steps`)
запускают эти команды из корня репозитория по порядку списка после общего тулчейна. Отказ шага
называется, но старт не останавливает. Без флага, например из локальной настройки worktree,
`.cursor/start.sh` шаги не запускает.

Снапшот хранит файлы, но не переносит экспорт переменных установки в новые терминалы. Поэтому
`cloud-setup.sh` и удаленный хук старта подключают окружение сессии `session-env.sh` в `~/.bashrc`
и в первый существующий файл из `~/.bash_profile`, `~/.bash_login`, `~/.profile` (если их нет,
создают `~/.profile`). Это работает для login-оболочек и интерактивных терминалов Bash, включая
Cursor Cloud. Повторная установка заменяет свой блок; PATH и переменные .NET вычисляются при старте
оболочки.

Запускай установку от пользователя сессии: установка от root меняет файлы старта и каталоги
тулчейна root.

Проект добавляет свои переменные скриптом [`agents.envScript`](../reference/harness-parameters.md#agents).
Скрипт вызывается с `--export`, печатает команды `export` и подключается после общего окружения.
Без файла расширения остается общий тулчейн.

Команды агента удаленной сессии идут в неинтерактивной оболочке, которая не читает файлы старта
Bash. Поэтому хук старта дописывает то же окружение в файл окружения сессии `AGENT_ENV_FILE`: тот
же [`session-env.sh --export`](../../payload/.harness/provisioning/scripts/session-env.sh) печатает общий тулчейн и
расширение проекта. При отказе расширения хук называет его, в сессии остается общий тулчейн.

### Ссылки агентов

Скиллы и правила агентов по путям хранятся одним оригиналом в `.agents/skills/` и `.agents/rules/`.
Правило лежит в корне или в любом подкаталоге `.agents/rules/` и задает норму, которую агент
соблюдает при правке своих путей ([роли текста](root-entry-docs.md#роли-текста-для-агента)).

Ссылки на них - `.claude/skills`, `.claude/rules/<подкаталог>/harness-<имя>.md` и
`.cursor/rules/<подкаталог>/harness-<имя>.mdc` - создает [`agent_links.py`](../../payload/.harness/lib/agent_links.py).
Ссылка правила лежит в том же подкаталоге, что и правило в `.agents/rules/`. Неверную ссылку скрипт
заменяет, ссылку на исчезнувшее правило удаляет вместе с опустевшим подкаталогом. На Windows, если
символическую ссылку создать нельзя, он ставит junction для каталога и жесткую ссылку для файла.

В git ссылки не попадают. В свежем клоне их ставит первая установка слоя, кто бы ее ни запустил:
первый хук любого агента, команда `install` окружения Cursor Cloud или
`python3 .harness/ah.py install` человека. Скрипт вызывают:

- **`ah install`:** после файлов слоя. Отказ скрипта установка называет и не останавливается: хуки
  агента работают и без ссылок;
- **`session-start.sh`:** первым шагом каждого старта сессии: `SessionStart` Claude Code,
  `sessionStart` и `workspaceOpen` Cursor. Отказ останавливает старт с кодом 1 до подготовки
  удаленной сессии, и тулчейн с зависимостями не ставятся. Такой отказ дает, например, каталог на
  месте ссылки - копия скиллов в `.claude/skills/`: перенесите свои скиллы в `.agents/skills/` и
  удалите каталог. Копии скиллов `harness-*` установка не переносит, а удаляет: они живут только в
  архиве комплекта;
- **`.cursor/start.sh`:** на старте машины Cursor Cloud, где `sessionStart` не срабатывает; отказ
  в `start.sh` старт машины не останавливает;
- **`agent_runtime`:** перед сессией агента в CI. Отказ завершает сессию с причиной. Исключение:
  сессия ревью, она только читает дерево круга.

## Подключение по агентам

Адаптер агента ставит расширение модуля `agents`.

| Агент | Снапшот | Старт сессии |
| --- | --- | --- |
| Claude Code (web), `agents/claude-code` | поле setup script окружения на claude.ai/code: [сниппет](#setup-script-облачного-окружения) | хук `SessionStart` в [`.claude/settings.json`](../../payload/.claude/settings.json) |
| Cursor Cloud, `agents/cursor` | `install` в [`.cursor/environment.json`](../../payload/.cursor/environment.json) | `start` - [`.cursor/start.sh`](../../payload/.cursor/start.sh); хуки `sessionStart` и `workspaceOpen` в [`.cursor/hooks.json`](../../payload/.cursor/hooks.json) |
| Codex, `agents/codex` | поле setup script облачного окружения Codex: тот же [сниппет](#setup-script-облачного-окружения) | хука старта сессии нет: слой ставит хук промпта в [`.codex/hooks.json`](../../payload/.codex/hooks.json) |

Каждый хук агента вызывает `.harness/hooks/python.cmd .harness/hooks/dispatch.py <хук>`. В сессии
конвейера вход хуков ставит слой версии lock загрузчиком, если слоя нет или он устарел, и запускает
установленный хук. Сессии вне конвейера вход отвечает пусто и закрывает ей только чтение
`.harness/settings.env` ([установка по lock](harness.md#установка-по-lock)). Старт сессии - хук
`session-start` с именем агента: он ставит слой в любой сессии, а при сбое установки предупреждает
и старт не останавливает.

Codex исполняет хуки проекта, в том числе [сессии конвейера](../../payload/.harness/README.md#сессия-конвейера),
только из доверенного слоя `.codex/` и после одобрения их определения командой `/hooks`.

Загрузчик передает хуку корень проекта в `AGENT_PROJECT_DIR`. `session-start.sh` по имени агента
переводит его переменные в общие: `AGENT_REMOTE` (удаленная сессия) и `AGENT_ENV_FILE` (файл, в
который сессия дописывает окружение). В локальной сессии хук старта только запускает в фоне уборку
влитых задач; остальные шаги идут только в удаленной.

Установщик закрепленного Cursor CLI в комплекте поддерживает Linux и macOS. На native Windows
Cursor CLI ставит и обновляет собственный установщик. Проходы ревью и `agent-run.py` запускают, как
его шим, последнюю версию из каталога `versions` рядом с `cursor-agent.cmd`.

Локальные проходы ревью Codex на Windows читают `windows.sandbox` и явное значение
`features.prefer_mxc` из `~/.codex/config.toml`. Без явного значения используется
`features.prefer_mxc=false`, как при обычном запуске CLI. Проверка запуска использует `cmd.exe`,
сохраняет системные переменные Windows и берет те же настройки песочницы, что и проход.
Режим остается `read-only`; варианты песочницы описаны в
[настройке Windows](https://learn.chatgpt.com/docs/windows/windows-sandbox).

### Setup script облачного окружения

Поле setup script хранится в настройках окружения у поставщика агента, а не в репозитории. Скрипт
поля находит checkout, ставит комплект по lock (`cloud-setup.sh` в git не лежит) и передает
управление `cloud-setup.sh`:

```bash
#!/bin/bash
for d in "$PWD" /home/user/* /workspace/* "$HOME"/*; do
  [ -f "$d/.harness/ah.py" ] || continue
  cd "$d" && python3 .harness/ah.py install && exec .harness/kit/provisioning/scripts/cloud-setup.sh
  exit 0
done
exit 0
```

В окружении облачного агента держи один репозиторий проекта. С несколькими репозиториями агент
стартует в общем каталоге над клонами, не видит хуков старта и навыков проекта, и комплект не
ставится.

Если checkout не найден или установка не удалась, окружение не падает: у Claude Code комплект и
тулчейн ставит хук старта сессии. У Cursor Cloud слой, зависимости и шаги `setup.session` повторяет
`.cursor/start.sh` на каждом старте машины, а тулчейн после сбоя шага `install` не ставит никто. У
Codex слой ставит первый хук, а тулчейн, зависимости и шаги `setup.session` после сбоя setup script
не ставит никто. В обоих случаях окружение нужно пересобрать. Шаг `install` Cursor Cloud в
`.cursor/environment.json` тоже сначала ставит комплект, но при его отказе шаг останавливается:
`cloud-setup.sh` без комплекта не запускается.

### Setup script и хук старта в Claude Code web

| | Setup script окружения | Хук `SessionStart` |
| --- | --- | --- |
| Где настроен | диалог окружения на claude.ai/code | [`.claude/settings.json`](../../payload/.claude/settings.json) репозитория |
| Когда идет | до запуска Claude Code, только при промахе кеша окружения | после запуска Claude Code, на каждой сессии, включая resume |
| Где идет | только облачные сессии | облачные и локальные сессии |
| Ненулевой код | создание сессии отказывает | сессия стартует, ошибка видна в stderr |
| Бюджет | около 5 минут | `timeout` хука в секундах: 900 |

В setup script идет общий тулчейн, в хук - то, что зависит от ветки: зависимости репозитория и
`core.hooksPath`. Без setup script хук повторяет установку общего тулчейна и зависимостей.
Дополнительные инструменты и окружение проекта готовит сам проект. Кеш окружения пересобирается
при правке setup script, при правке списка разрешенных хостов и примерно раз в семь дней.

Список разрешенных хостов окружения включает источники установщиков: `github.com` (Vale,
shellcheck, gitleaks, PowerShell), `nodejs.org` (Node.js), для .NET SDK - `dot.net`
(сам `dotnet-install.sh`), `builds.dotnet.microsoft.com` и `ci.dot.net` (ленты SDK) и `aka.ms`
(ссылка канала, когда версия не задана). Без хоста установщик отказывает, и снапшот собирается без
инструмента.

## Установщики

Каталог [`.harness/kit/provisioning/scripts/`](../../payload/.harness/provisioning/scripts/cloud-setup.sh):

| Скрипт | Путь | Что ставит | Источник версии |
| --- | --- | --- | --- |
| `ensure-vale.sh` | `prose/vale` | Vale в `~/.local/bin` | `VALE_VERSION` скрипта |
| `ensure-shellcheck.sh` | `shell/shellcheck` | shellcheck в `~/.local/bin` | `SHELLCHECK_VERSION` скрипта |
| `ensure-gitleaks.sh` | `secrets/gitleaks` | gitleaks в `~/.local/bin` для скана секретов без Docker | `GITLEAKS_VERSION` скрипта |
| `ensure-dotnet-sdk.sh` | `stack/dotnet` | .NET SDK официальным `dotnet-install.sh` с проверкой подписи | ближайший вверх от решения `global.json` |
| `ensure-pwsh.sh` | `stack/dotnet` | PowerShell для хука очистки кода .NET | `PWSH_VERSION` скрипта |
| `ensure-node.sh` | `stack/node`, `review`, `issue-agent`, `alert-triage` | Node.js через NVM образа или архив nodejs.org | `.node-version`, без файла - `agents.cli.nodeVersion` |
| `ensure-npm.sh` | `stack/node` | npm из `devEngines` корневого `package.json` | `devEngines` |
| `ensure-lsp.sh` | `stack/dotnet`, `stack/node` | мост MCP `lsp-mcp.mjs` и языковые серверы из `.lsp-mcp.json`: npm-пакеты и `csharp-ls` в `HARNESS_LSP_HOME`, по умолчанию `~/.local/share/harness-lsp` | `.lsp-mcp.json` |
| `ensure-agent-cli.sh` | `review`, `issue-agent`, `alert-triage` | CLI агента CI `claude-code`, `codex` или `cursor`: npm-пакет или архив выпуска со сверкой sha256; без npm сначала Node через `ensure-node.sh`, затем установка CLI в npm prefix окружения | `agents.cli` в `.harness/project/manifest.json` |
| `ensure-repo-deps.sh` | `core` | `npm ci` при корневом `package.json`, `dotnet restore` при решении, `core.hooksPath` по модулю `githooks` в `lock.json` | lock-файлы |
| `toolchain-env.sh` | `core` | PATH и `DOTNET_ROOT` для поставленного тулчейна; `VSTEST_ARTIFACTS_BASE_DIRECTORY` там, где нет `/run/user/<uid>` | - |
| `ensure-toolchain-profile.sh` | `core` | подключение окружения сессии `session-env.sh` в файлах старта Bash | - |
| `session-env.sh` | `core` | окружение сессии агента: общий тулчейн и расширение `agents.envScript`; `--export` печатает его | - |

Раннер GitHub Actions ставит тулчейн действиями `.github/actions/setup-node` и
`.github/actions/setup-dotnet` из тех же источников версий; Vale, shellcheck и CLI агента - теми же
скриптами с ключом `--ci`. Задачи GitLab CI `harness-check` и `harness-agent` ставят
тулчейн скриптами `ensure-*` и берут PATH из `toolchain-env.sh`.

CLI агента ставит `ensure-agent-cli.sh <исполнитель>` в каждой задаче, которая запускает сессию
агента. GitLab в той же оболочке вызывает `harness_ensure_agent_cli <исполнитель>` из
`toolchain-env.sh`: функция запускает этот установщик и ставит каталог проверенного CLI первым в PATH.
Так берется фактический npm prefix, включая fallback, даже если прежний CLI остался
в каталоге без права записи. На Windows fallback CLI лежит в `~/.local/bin`,
отдельно от каталога Node `~/.local/node`. Python локального ревью переводит PATH Git Bash
в формат Windows и тоже ставит проверенный каталог первым.

## Источники версий

Версия живет в одном машинном источнике своего стека. Машинные контракты и версии в документации
сверяет гейт `tool-pins` ([`check-tool-pins.py`](../../payload/.harness/scripts/check/check-tool-pins.py)).
Проверка версий в Markdown пропускает `docs.historicalPrefixes`: это граница охвата гейта, а не
разрешение копировать версии в датированные снимки. Текстовое правило в этих снимках
проверяет ревью. ADR гейт проверяет как живой документ.

Источники и правила:

- **.NET SDK:** `sdk.version` ближайшего вверх от каталога решения `global.json`: его читают `ensure-dotnet-sdk.sh`, шаг Setup .NET, гейт `tool-pins` и `verify`.
- **NuGet-пакеты:** `<PackageVersion>` в ближайшем вверх от проекта `Directory.Packages.props`. В
  csproj остаются только `<PackageReference>` и их metadata; `Version` и `VersionOverride` в
  проектах запрещены.
- **Центральный каталог:** перечисляет каждый используемый пакет, неиспользуемых не держит. Проект без
  `Directory.Packages.props` выше себя - отказ: каталог заводится тем же изменением, что и первый
  `PackageReference`.
- Node.js - `.node-version` корня, полный semver без префикса `v`. `engines.node` корневого
  `package.json` повторяет его мажор: `>=N.0.0 <N+1`, где N - мажор `.node-version`.
- npm-зависимости - корневой `package.json` и единственный lock-файл корня.
- Воркфлоу ставят Node только действием `.github/actions/setup-node`; прямой вызов
  `actions/setup-node` - отказ.
- Образы и скрипты читают версию из этих файлов и копий не держат.
- **Документы:** `docs/`, каталоги приложений и корневой `README.md` не записывают версии пакетов,
  SDK, runtime и образов, в том числе в датированных снимках. Точную среду называет ссылка на
  коммит, артефакт выкладки или машинный вывод. Исключение: решения в `docs/platform/adr/`.
- **Закрепление:** чужие действия и плагины агента в воркфлоу и действиях, которым отдан секрет
  подписки агента, закреплены на digest коммита.

## Разбор отказа

- `vale-lint.py` без Vale печатает, как его поставить. В CI Vale ставит шаг `ensure-vale.sh --ci`
  до гейтов; без Vale гейт `prose` правила письма пропускает.
- `ensure-dotnet-sdk.sh` при расхождении подписи установщика останавливается; недоступность самой
  GPG-подписи на Linux/macOS называет вслух и продолжает. На Windows перед запуском обязательна
  действительная Authenticode-подпись Microsoft Corporation; без нее или при ошибке установка останавливается.
- **Зеркало .NET:** установщик .NET из зеркала задает `DOTNET_INSTALL_URL`. Подпись и ключ скрипт ищет рядом с
  установщиком по его имени (`.sig`, `.asc`), другие адреса задают `DOTNET_INSTALL_SIG_URL` и
  `DOTNET_INSTALL_KEY_URL`, отпечаток ключа - `DOTNET_INSTALL_KEY_FPR`. С зеркалом без подписи
  на Linux/macOS SDK ставится без проверки: недоступная подпись отказом не считается. На Windows
  зеркало сохраняет Authenticode-подпись; явно заданные адреса GPG-подписи и ключа требуют еще
  успешной GPG-проверки.
- `ensure-npm.sh` без `devEngines` принимает npm, который пришел с Node.
- `ensure-repo-deps.sh` без корневого `package.json` пропускает npm, без решения - `dotnet restore`.
- Без PowerShell хук очистки кода .NET перед коммитом не запускается; подготовка сессии называет
  отказ `ensure-pwsh.sh` вслух, но сессию не останавливает.
- **LSP:** `ensure-lsp.sh` без Node.js отказывает, а без .NET SDK отказывает после установки моста: сервер C#
  не встает. Подготовка сессии называет отказ вслух, агент работает без LSP или без C#. Сервер `lsp`
  агента доставляет недостающее сам при первом запуске.
