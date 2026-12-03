# Параметры harness: манифест, модули, зависимости

> **Тип (Diataxis):** Справочник

Справочник манифеста `.harness/project/manifest.json` и модулей harness.
Устройство слоя, настройка и обновление - [harness.md](../maintainers/harness.md). Манифест собирает
настройка установщика комплекта (`ah init`, `ah change`) по ответам владельца. `apply` и `verify` сверяют его с каталогом модулей
`.harness/kit/state/modules.json` и отказывают с перечнем ошибок до записи первого файла.

## Манифест проекта

| Ключ | Что задает | Кто читает |
| --- | --- | --- |
| `project.name` | имя проекта в текстах процесса, конституции и сообщениях хуков | установщик, `commit-format.sh`, документы |
| `project.gitConfigPrefix` | префикс ключей `branch.<ветка>.<префикс>-pr` и `-issue` в git config | конвейер (`task-worktree.py`, `pipeline-run.py`, `forge.py open-change`), PR обновления комплекта (`kit-upgrade.py`), `review-local.py`, `commit-msg`, `pre-push` |
| `git.baseBranch` | ветка разработки: база PR, сравнения гейтов и ревью | гейты, ревью, `ah-issue-dev` |
| `git.releaseBranch` | ветка релиза, отличная от базовой | модуль `release`, `ah-issue-dev`, `forge-setup.py` |
| `git.branchConvention` | конвенция имен веток агента и человека, вопрос настройки: `conventional` (`{тип}/{задача}-{слаг}`) или `gitflow` (`{поток}/{задача}-{слаг}`) - [`.harness/kit/CONTRIBUTING.md` §2](../../payload/.harness/CONTRIBUTING.md#2-ветки) | разбор имени в `tracker.py` и его читатели ([`.harness/kit/README.md`](../../payload/.harness/README.md#два-разных-отказа)) |
| `docs` | пути документации и классы текста ([раздел](#раздел-docs)) | гейты документов, текста и комментариев |
| `apps[]` | приложения ([раздел](#приложение-apps)); пустой список допустим | гейты, области, хуки |
| `modules` | модули, их расширения и настройки ([раздел](#модули)) | установщик, гейты, хуки, воркфлоу |
| `agents` | версии CLI и именованные исполнители процессов ([раздел](#agents)) | установщик, запуск сессий, круг ревью |
| `rules` | необязательно: снятые правила комплекта `disabled` и свои правила проекта `own` ([как снять правило](../../payload/.harness/README.md#как-снять-правило)) | `check-all.py`, `verify`, гейты документов и копий |
| `setup.snapshot` | необязательно: однострочные команды Bash подготовки снапшота окружения, идут из корня репозитория по порядку списка после общего тулчейна; отказ команды роняет подготовку; пустой список - шаги не настроены | `cloud-setup.sh` |
| `setup.session` | необязательно: однострочные команды Bash старта сессии для того, что не переживает снапшот, например демона контейнеров; идут из корня репозитория по порядку списка, отказ называется и старт не останавливает; пустой список - шаги не настроены | `ensure-repo-deps.sh --steps` и `--only-steps`: хук старта удаленной сессии, `.cursor/start.sh --steps` |

Обязательны все ключи, кроме `docs`, `rules` и `setup`. Без `docs` читатель берет значение по умолчанию, которое пишет и
настройка. У идентичности запасных значений нет
([`.harness/kit/README.md`](../../payload/.harness/README.md#два-разных-отказа)).

### Приложение `apps[]`

| Поле | Обязательно | Что задает |
| --- | --- | --- |
| `id` | да | имя области в карте и профиле; `[a-z0-9-]`, уникально, не `docs` и не `agents` - это служебные области |
| `path` | да | каталог приложения от корня репозитория без `./` и `/` в конце; `.` - корень |
| `side` | да | сторона `backend` или `frontend`; ее модуль включен, а у стека с адаптером включено расширение `<сторона>/<стек>` |
| `stack` | да | `node`, `dotnet`, `python`, `go`, `jvm` или `other` |
| `check` | да | полный гейт приложения для CI и ручного запуска, строка Bash; у `node` - `npm run <скрипт>` со скриптом из `scripts` в `package.json` приложения, у другого стека `npm run` не принимается |
| `doc` | нет | документ приложения для таблицы областей |
| `skill` | нет | скилл приложения для таблицы областей |
| `entries` | нет | точки входа проверок приложения по ролям ([раздел](#точки-входа-приложения)); у стека без адаптера роль `architecture` - гейт его границ |
| `configs` | нет | пути файлов конфигурации проверок от корня: их правку `diagnostic-integrity` сверяет с базой наравне с конфигами, которые узнает по имени |
| `waivers` | вместо точки входа роли; у стека `node` `waivers.architecture` - вместо слоев `layerBoundaries` | объект `{<роль>: <причина>}`: почему у приложения нет проверки этой роли; роль с причиной пуста, точки входа у нее нет |

### Точки входа приложения

`entries` - объект, ключ которого - роль, значение - `{"command": "<команда Bash>", "cwd": "<каталог от корня>"}`;
`cwd` по умолчанию - `path` приложения. Через эти точки входа комплект зовет проверки, которые принадлежат
проекту: правила линтеров, анализаторов и архитектуры живут в его конфигах, комплект только запускает их.

| Роль | Что запускает |
| --- | --- |
| `format` | проверку формата без правки файлов |
| `lint` | линтер с правилами проекта |
| `analyze` | анализ типов и сборку с анализаторами |
| `architecture` | архитектурные тесты и гейт границ |
| `test` | тесты приложения |

`check-all.py` передает каждой точке входа базу сравнения в `HARNESS_BASE`, как и `check`. Если команда роли
идет звеном `&&` в `check` и идет в каталоге приложения, роль уже выполнена командой `check`
и второй раз не запускается.

Пустая роль без причины в `waivers` - отказ `verify` и строка отчета `apply`. `check-all.py` пишет
ее строкой `NONE` таблицы итога с перечнем "не настроено", а не "прошло": проверка, которой в проекте
нет, не засчитывается пройденной и не роняет прогон.

Настройка предлагает точки входа по `scripts` в `package.json`
приложения (`format:check`, `lint`, `typecheck`, `lint:architecture`, `test` или `test:unit`) и по решению .NET
(`analyze` - сборка, `test` - тесты), а `configs` - по файлам `Directory.Build.*`, `.editorconfig`,
`.vale.ini` и `eslint.config.*` в каталоге приложения и над ним.

`verify` проверяет, что рабочий
каталог есть, у `npm run` есть скрипт, а первая программа команды находится в `PATH` или в рабочем
каталоге. Сборку и тесты он не запускает.

### Стеки приложений

| Стек | Адаптер | Требования к проекту |
| --- | --- | --- |
| `node` | расширение `node` модуля стороны | корневые `package.json` с workspaces и lock-файл, `.node-version`, `eslint.config` приложения подключает конфиги `.config/`, ESLint и `@typescript-eslint/parser` в devDependencies |
| `dotnet` | расширение `dotnet` модуля `backend` | `global.json` и `Directory.Packages.props` у решения, журнал диагностик сборки в SARIF; C# в раскладке CSharpier - манифест `.config/dotnet-tools.json` и настройки `.vscode` ставит комплект, раскладку держит гейт `dotnet-format` ([форматирование C#](gates.md#форматирование-c)) |
| `python`, `go`, `jvm`, `other` | нет | `entries.architecture` или `waivers.architecture` ([гейт стека](gates.md#стек-без-адаптера)) |

Стек `dotnet` или `node` ставит агентам разработки языковой сервер своего стека: мост MCP
[`lsp-mcp.mjs`](../../payload/.harness/provisioning/scripts/lsp-mcp.mjs), установщик
[`ensure-lsp.sh`](../../payload/.harness/provisioning/scripts/ensure-lsp.sh) и
[`.lsp-mcp.json`](../../payload/.lsp-mcp.json) с серверами включенных стеков: `csharp-ls` у `dotnet`,
`typescript-language-server` у `node`. Сервер `lsp` попадает в конфиг MCP каждого включенного агента
([серверы MCP агентов](#серверы-mcp-агентов)). Серверы ставят старт сессии и setup script облачного агента.
Первый запуск моста доставляет недостающее сам, поэтому подключение сервера ждет до пяти минут: `MCP_TIMEOUT` в
`.claude/settings.json`, `startup_timeout_sec` в `.codex/config.toml`. Мосту нужен Node.js, серверу
C# - .NET SDK проекта.

### Раздел `docs`

| Ключ | По умолчанию | Что задает |
| --- | --- | --- |
| `docs.index` | `docs/README.md` | индекс документации, от которого гейт ищет достижимость |
| `docs.instructionRoots` | `[""]` | каталоги с собственными `AGENTS.md` и `CLAUDE.md` |
| `docs.machineTextPrefixes` | агент-активы, `.specify/`, `specs/`, промпты | машинный текст: правила письма к нему не применяются |
| `docs.liveDocPrefixes` | `docs/features/` | живые документы фич |
| `docs.typedPrefixes` | `docs/` | технические документы, которые объявляют тип Diataxis строкой под заголовком H1; ADR, `README.md`, имя с датой на конце, `historicalPrefixes` и машинный текст не проверяются ([`documentation.md`](../../payload/.agents/rules/documentation.md#тип-документа)) |
| `docs.historicalPrefixes` | нет | датированные записи: исследования, журналы решений; ссылки в них - состояние на дату записи. [`check-adr-refs.py`](../../payload/.harness/scripts/check/check-adr-refs.py) не сверяет ссылки на ADR, [`check-tool-pins.py`](../../payload/.harness/scripts/check/check-tool-pins.py) - версии в Markdown. Исключение из гейта не снимает [правило снимков](../../payload/.agents/rules/documentation.md#живой-документ-и-снимок) |
| `docs.generatedSegments`, `docs.generatedPrefixes` | `node_modules`, `bin`, `obj`, `dist`, миграции | сгенерированное: гейты автора его не разбирают |
| `docs.payloadPrefixes` | нет | деревья поставки для других репозиториев: их проверяют гейты того дерева, а не этого |
| `docs.checks` | нет | проверки документов, которые проект включает в гейте `docs-structure`: `index` - достижимость из `docs.index`, `names` - имена файлов, `adr-headers` - шапка ADR, `types` - тип Diataxis по `docs.typedPrefixes`, `status-lexicon` - словарь статусов в инструкциях, `size` - размер документа |
| `docs.comments` | нет | правила гейта `comment-layer`: пределы `plain` и `doc` (`lines`, `words`, `chars`), `density` (`max`, `floor`), `constantFloor`, шаблоны `history`, `failure`, `moodGuard` и `traceability`. Ключи задаются вместе: неполный набор, в том числе без поля `plain`, `doc` или `density`, - отказ с именами недостающих; без ключа гейт пишет "не настроено" ([стандарт комментариев](../../payload/.agents/rules/code-comments.md#8-порог-объема)) |

Настройка спрашивает `generatedSegments`, `generatedPrefixes`, `machineTextPrefixes`,
`liveDocPrefixes` и `historicalPrefixes` вопросами `docs.<ключ>` со значением по умолчанию из комплекта
или прежнего ответа. Остальные ключи задает ответ `docs` - объект JSON.

## Настройки окружения

Настройки окружения - переменные, которые человек задает своей машине: токены поставщика кода и трекера,
выбор исполнителя и интерпретатора. Их значения не входят в манифест и в git.

- **Файл комплекта:** [`.harness/kit/settings.defaults.env`](../../payload/.harness/settings.defaults.env) - все
  настройки со значениями по умолчанию, строка `ИМЯ=значение`. `apply` пишет его версией комплекта.
- **Файл человека:** `.harness/settings.env` вне git: строку `/.harness/settings.env` держит блок комплекта
  `.gitignore`. `apply` один раз создает его копией значений по умолчанию и дальше не трогает. Рабочая
  копия задачи получает ссылку на файл основного клона ([`task-worktree.py`](../../payload/.harness/README.md#авторская-рабочая-копия)).
- **Порядок чтения:** переменная окружения, затем `settings.env`, затем `settings.defaults.env`. Пустое значение
  настройку не задает. Кавычки не снимаются: значение идет до конца строки.
- **Загрузчик:** файлы читает общий [`python.sh`](../../payload/.harness/lib/python.sh), а под Windows -
  [`python.cmd`](../../payload/.harness/hooks/python.cmd). Настройки получают все скрипты комплекта на Python и
  скрипты bash, которые подключают его реестр сообщений.
- **Запрет агентам:** чтение `settings.env` закрыто правилом `deny` в `.claude/settings.json` и `.cursor/cli.json` и
  отказом входа хуков `.harness/hooks/dispatch.py` в хуке агента на команду оболочки с путем файла, а у Cursor - и на
  чтение файла и вложение `@` хуком `beforeReadFile`, в любой сессии и без установленного слоя.

| Настройка | Модуль | Что задает |
| --- | --- | --- |
| `AGENT_PROVIDER` | ядро | исполнитель локального круга ревью и сессий `agent-run.py` вместо провайдера авторской сессии |
| `HARNESS_PYTHON` | ядро | интерпретатор Python скриптов комплекта вместо найденного на PATH |
| `GH_TOKEN` | `forge/github` | токен GitHub для вызовов поставщика кода |
| `GITLAB_TOKEN` | `forge/gitlab` | токен GitLab с правом `api` для вызовов поставщика кода |
| `JIRA_TOKEN` | `tracker/jira` | токен Jira: почта:токен API у Jira Cloud, персональный токен у Jira Data Center; секрет с другим именем из манифеста задается строкой с этим именем |
| `RELEASE_TOKEN` | `release/tag-flow` | токен среза и обратного слияния, если `release/tag-flow.token` называет его |

Секрет модуля, которому манифест дал свое имя, проект добавляет в `settings.env` строкой с этим именем.

## Модули

Каталог `.harness/kit/state/modules.json` объявляет модули, их расширения, схему настроек и тексты
выключения ([ядро и модули](../maintainers/harness.md#ядро-и-модули)); раздел `modules` манифеста хранит выбор
проекта:

```json
"modules": {
  "backend": { "extensions": { "dotnet": { "solution": "src/App.slnx" } } },
  "notifications": { "settings": { "events": { "release": ["forge"] } }, "extensions": { "forge": {} } },
  "release": { "off": "релиз идет вне конвейера harness" }
}
```

- **Включенный модуль:** объект с необязательными `settings` и `extensions`; ключ `extensions` -
  выбранное расширение, значение - его настройки. Число расширений задает каталог: `select` с
  `min` и `max` или слоты, у каждого свои границы.
- **Выключенный модуль:** `{ "off": "<причина>" }`. Модуль вне раздела тоже выключен. По
  умолчанию выключены все модули без значения каталога `default`. Поставщика кода `ah init` берет из
  хоста `git remote get-url origin` ([вопросы установщика](../../INSTALL.md#настройка-вопросы-установщика)).
- **Включенные пути:** `core`, `<модуль>`, `<модуль>/<расширение>`, а у расширений модулей сторон
  `backend` и `frontend` - еще `stack/<расширение>`. Путь ставит файлы комплекта и включает записи
  реестра правил. Запись реестра невключенного пути получает
  `enabled: false`, `disabledReason` и `replacement` из текстов выключения каталога, а `disabledBy` - сам
  невключенный путь.
- **Приемка:** сверяет раздел с каталогом: модуль и расширение известны, их число в границах; у
  настройки ключ известен, форма и источник допустимы, обязательный факт задан. Условия полей
  `requires`, `side`, `stacks` и `wants` - [каталог `modules.json`](../../PARAMETERS.md#каталог-modulesjson).

### Значение настройки

| Запись | Источник | Когда допустима |
| --- | --- | --- |
| значение | литерал в манифесте | у каждой настройки, если каталог не сузил `sources` |
| `{ "env": "ИМЯ", "default": <значение> }` | переменная окружения; `default` - значение без нее | `env` в `sources` настройки |
| `{ "secret": "ИМЯ" }` | секрет площадки CI по имени | `secret` в `sources` настройки |

Манифест хранит только имя секрета, а не значение: значение задают в
настройках площадки, а имена сверяет `forge-setup.py`. Имя переменной и секрета -
`[A-Z][A-Z0-9_]*`.

### Вид и форма

Вид настройки решает, кто дает значение ([схема настройки](../../PARAMETERS.md#каталог-modulesjson)). Какие
настройки спрашивает дерево вопросов, а какие пишутся без вопроса значением по умолчанию или из ответов -
[настройка](../maintainers/harness.md#настройка). Пустой необязательный текстовый факт без значения по умолчанию в
манифест не пишется. Обязательный факт без значения - отказ приемки.

| Форма | Значение |
| --- | --- |
| `text` | строка; шаблон `pattern` каталога, если он задан |
| `texts` | строка или список строк |
| `records` | список объектов строковых полей; обязательные и необязательные поля называет каталог |
| `choice` | одно значение из `values` каталога |
| `choices` | список значений из `values` |
| `flag` | `true` или `false` |
| `object` | объект |

Путь в настройке - от корня репозитория без ведущего `/`.

### `backend`

Бэкенд проекта, расширение - его стек. Модуль стороны: форма проекта (`shape`) решает, есть ли
бэкенд, а включенный без расширения бэкенд идет стеком без адаптера.

| Расширение | Что ставит |
| --- | --- |
| `backend/dotnet` | адаптер .NET `.harness/dotnet/`: журнал диагностик SARIF `Harness.Build.targets` с импортом в ближайший к решению `Directory.Build.targets`, гейты `build-diagnostics` и `dotnet-format`; анализаторы, арх-тесты и политику сборки проект подключает сам и зовет точками входа `analyze` и `architecture` |
| `backend/node` | адаптер node, как у фронтенда; бэкенд на node - явный выбор при обеих сторонах |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `backend/dotnet.solution` | `fact` | `text` | решение `.sln` или `.slnx`, которое собирает CI; обязательно. По нему Check и сессия агента ставят SDK, `apply` пишет импорт журнала диагностик, `ensure-repo-deps.sh` зовет `dotnet restore` |
| `backend/dotnet.configuration` | `decision` | `text` | конфигурация, которую собирает `check` приложения: в ней гейт `build-diagnostics` читает журнал диагностик |
| `backend/dotnet.suppressions` | `decision` | `records` | пары `suppressor` - `rule` программных подавителей из пакетов: их подавления засчитывает `check-build-diagnostics.py`; подавители из исходников решения он находит сам |
| `backend/node.rules` | `decision` | `texts` | модули обязательных правил ESLint, как у `frontend/node.rules` |

### `frontend`

Фронтенд проекта, расширение - его стек; модуль стороны, как `backend`.

| Расширение | Что ставит |
| --- | --- |
| `frontend/node` | границы слоев ESLint `.config/eslint-boundaries.js`, хук ESLint по файлу, гейт `node-adapter` ([gates.md](gates.md#node)) |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `frontend/node.rules` | `decision` | `texts` | модули от корня, чей экспорт `required` гейт `node-adapter` держит на каждом исходнике приложения стороны; конфиг ESLint приложения обязан их импортировать. Пусто - гейт сверяет только слои |

### `forge`

Поставщик кода: репозиторий, его CI и запросы на слияние. Модуль ставит хук текстов
`forge-text-lint.py` и `pr-threads.py`. Выключен - нет CI, PR и меток: гейты дерева
запускаются вручную через `check-all.py`, круг ревью - локальный.

| Расширение | Что ставит |
| --- | --- |
| `forge/github` | GitHub и GitHub Actions: шаблон PR, гейт имен шагов воркфлоу, адаптер `github_adapter.py`; `check.yml` и действия тулчейна - с модулем `ci-check` |
| `forge/gitlab` | GitLab и GitLab CI/CD: шаблоны заданий комплекта `.harness-install` и `.harness-toolchain` в `.gitlab/ci/harness.yml`, блок `include` в `.gitlab-ci.yml`, шаблон MR, адаптер `gitlab_adapter.py`; задача `harness-check` - с модулем `ci-check`, задача событий `harness-event` в `.gitlab/ci/events.yml` - с модулем `review` или `issue-agent` |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `forge/github.repo` | `fact` | `text` | репозиторий `owner/name` из `git remote get-url origin`; обязательно |
| `forge/github.url` | `decision` | `text` | адрес сервера: `https://github.com` или адрес GitHub Enterprise |
| `forge/gitlab.project` | `fact` | `text` | путь проекта `group/name` или `group/subgroup/name` из `git remote get-url origin`; обязательно |
| `forge/gitlab.url` | `fact` | `text` | адрес сервера из `git remote get-url origin`; без него - `https://gitlab.com` |

Гейт shell конвейеров `check-workflow-shell.py` и `forge-setup.py` ставятся с любым расширением.

`forge/gitlab` требует переменную CI/CD `GITLAB_TOKEN` - токен проекта или группы с правом `api` - к
первому заданию конвейера комплекта, которое пишет на площадку: событию, публикации круга, закрытию
задач. Без нее эти операции отказывают. Check (`harness-check`) секретов не требует.

Образ задачи `harness-check` задает переменная
`HARNESS_CI_IMAGE` из `.gitlab/ci/harness.yml`. Проект со своим списком `stages` держит в нем
стадию `test`, с модулем `release` - и стадию `deploy`; список без них отклоняет `check-pipeline.py`.

### `ci-check`

Проверка Check в CI на каждом запросе; требует `forge`, вопрос установщика "Проверка в CI?", по умолчанию
включен. Модуль ставит `check.yml` с действиями тулчейна и заготовкой `project-check.yml` у GitHub, задачу
`harness-check` в `.gitlab/ci/harness.yml` и заготовку `.gitlab/ci/project-check.yml` у GitLab.

Выключен - гейты проект запускает сам: `ah.py verify`, `check-all.py` и git-хуки. Шаг `gates` конвейера идет
локальным `check-all.py --change`, а Ready не ждет задания Check.

Модули `review` и `issue-agent` требуют `ci-check`: их
круг и агент ждут Check на голове запроса. У GitLab без `ci-check`, `review`, `issue-agent`, `tracker` и `release`
блок комплекта не несет видимых заданий: конвейер держат задания проекта, а без них GitLab отклоняет конфиг.

### `runners`

Раннеры CI: на каких машинах идут задания конвейера; требует `forge`. Расширение - вид раннеров
площадки, настройки - пул по виду задания: метки `runs-on` у GitHub Actions, теги `tags` у GitLab
Runner. Установщик пишет пул в файлы CI списком; строка - пул из одного элемента. Выключен - задания идут на `ubuntu-latest` у GitHub и на
раннерах без тегов у GitLab.

| Расширение | Что ставит |
| --- | --- |
| `runners/github-actions` | метки `runs-on` заданий GitHub Actions; требует `forge/github` |
| `runners/gitlab-runner` | теги `tags` заданий GitLab CI; требует `forge/gitlab` |

Файлы и задания каждого вида - [таблица видов](../maintainers/ci-cd.md#переключатели-раннеров).
Пул видов `review`, `agent`, `triage` и `release` настройка спрашивает, только когда включен модуль этой
роли: `review`, `issue-agent`, `alert-triage`, `release` (поле `requires` настройки). Иначе остается значение
по умолчанию.

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `runners/github-actions.check` | `decision` | `texts` | метки заданий вида `check`; по умолчанию `["ubuntu-latest"]` |
| `runners/github-actions.review` | `decision` | `texts` | метки заданий вида `review`, круга ревью |
| `runners/github-actions.agent` | `decision` | `texts` | метки заданий вида `agent`, агента задач |
| `runners/github-actions.triage` | `decision` | `texts` | метки заданий вида `triage`, разбора алертов |
| `runners/github-actions.release` | `decision` | `texts` | метки заданий вида `release` |
| `runners/github-actions.variables` | `decision` | `object` | переменные репозитория с метками `runs-on` в JSON по виду задания, например `{"triage": "TRIAGE_RUNS_ON"}`: заданная переменная заменяет метки вида |
| `runners/gitlab-runner.check` | `decision` | `texts` | теги заданий вида `check`; пусто - раннер без тегов |
| `runners/gitlab-runner.review` | `decision` | `texts` | теги заданий вида `review`, круга ревью |
| `runners/gitlab-runner.agent` | `decision` | `texts` | теги заданий вида `agent`, агента задач |
| `runners/gitlab-runner.release` | `decision` | `texts` | теги заданий вида `release` |

Codex с входом ChatGPT требует свой раннер: `CODEX_HOME/auth.json` лежит в его томе.

### `tracker`

Трекер задач, отдельно от поставщика кода. Модуль ставит гейт связи PR с задачей
`check-pr-issue-link.py` и, с поставщиком кода, [задание закрытия задач](../maintainers/ci-cd.md#закрытие-задач)
после мержа в `git.baseBranch`. Выключен - ветки задач и связь PR с задачей не проверяются, а задачи после
мержа не закрываются.

| Расширение | Что ставит |
| --- | --- |
| `tracker/github-issues` | GitHub Issues: форма задачи `.github/ISSUE_TEMPLATE.md`, `link-branch.py` и, при `forge/github`, воркфлоу привязки ветки `link-branch.yml` |
| `tracker/jira` | Jira Cloud или Jira Data Center: форма задачи `.harness/issue-template.md`, адаптер `jira_adapter.py` |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `tracker/github-issues.repo` | `fact` | `text` | репозиторий задач `owner/name`; обязательно, обычно тот же, что у поставщика кода |
| `tracker/jira.url` | `decision` | `text` | адрес Jira: `https://<сайт>.atlassian.net` или адрес Jira Data Center; обязательно |
| `tracker/jira.projects` | `decision` | `texts` | ключи проектов Jira, задачи которых ведет проект; обязательно, первый - проект новых задач |
| `tracker/jira.user` | `decision` | `text` | учетная запись Jira Cloud - почта владельца классического токена API, значение или переменная окружения; пусто (по умолчанию) - почту несет секрет токена `почта:токен`, а токен без `:` идет персональным токеном Jira Data Center в заголовке `Bearer` |
| `tracker/jira.token` | `decision` | `text` | секрет токена: `почта:токен` API Jira Cloud или персональный токен Jira Data Center; по умолчанию `JIRA_TOKEN` |
| `tracker/jira.issueType` | `decision` | `text` | тип задач, которые заводит конвейер; по умолчанию `Task` |
| `tracker/jira.doneTransition` | `decision` | `text` | имя перехода, которым задание закрытия закрывает задачу; пусто - единственный переход задачи в статус категории `done` |

Задача трекера Jira - ключ `PROJ-123`, ветка задачи по конвенции `git.branchConvention`, например
`feat/PROJ-123-слаг` или `feature/PROJ-123-слаг`. Связь запроса с задачей - ключ в описании: `Closes PROJ-123`
закрывает задачу после мержа запроса в `git.baseBranch`, `Refs PROJ-123` ее называет. Задачу закрывает не
поставщик кода, а [задание закрытия](../maintainers/ci-cd.md#закрытие-задач) переходом `tracker/jira.doneTransition`.
Без этой настройки - единственный переход задачи в статус категории `done`. Ветку и запрос
Jira связывает с задачей сама по ключу; `link-branch.py` с Jira не ставится.

### `agents`

Агенты разработки - ответ на вопрос "Какие модели вы используете для разработки?". Модуль обязателен,
расширений одно или несколько: установщик ставит файлы каждого выбранного агента. Локальный круг ревью
ведет агент авторской сессии, а вне сессии агента - первый выбранный. Модель проходов - модель комплекта
для этого провайдера ([`ci-agent`](#ci-agent)).

| Расширение | Что ставит |
| --- | --- |
| `agents/claude-code` | `CLAUDE.md`, `.claude/`: настройки, хук старта сессии, хук запретов `agent-deny.py` на shell-команды и мерж; хук текстов модуля `forge` подключают настройки. Ссылки `.claude/skills` и `.claude/rules/<подкаталог>/harness-*.md` на `.agents/` - [ссылки агентов](../maintainers/environment.md#ссылки-агентов); формат правила в `.agents/rules/` - [формат правила](../maintainers/root-entry-docs.md#корневые-каталоги-агентских-активов) |
| `agents/codex` | `.codex/`: агент упрощения, хуки, в том числе хук запретов `agent-deny.py`; общие запреты команд в `rules/harness.rules`. Скиллы Codex читает из `.agents/skills` сам |
| `agents/cursor` | `.cursor/`: окружение облачного агента, хуки, инструкции ботов; ссылки `rules/<подкаталог>/harness-*.mdc` на правила `.agents/rules/` с теми же подкаталогами - [ссылки агентов](../maintainers/environment.md#ссылки-агентов); общие запреты CLI в `cli.json`, shell-проверка IDE/cloud хуком `preToolUse` в сессии конвейера, запрет чтения `settings.env` хуком `beforeReadFile`, проверка правки хуком `postToolUse` через `cursor-relay.py`, как `PostToolUse` у Claude Code. Скиллы Cursor читает из `.agents/skills` сам |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `agents.cli` | `decision` | `object` | корневой объект `agents.cli` проекта: `claudeVersion`, `codexVersion`, `cursorVersion`, `nodeVersion`; версии CLI и Node для их установки |
| `agents.tools` | `decision` | `object` | корневая карта `agents.tools` проекта: записи `issue-agent` и `alert-triage` с полями `allowedTools` и `disallowedTools` - разрешенные и запрещенные инструменты агента в CI через запятую. Модель и усилие не настраиваются ([`ci-agent`](#ci-agent)) |
| `agents.findings` | `decision` | `choice` | попутная находка вне постановки: `same-pr` (по умолчанию) - чинится в этом PR, `separate-pr` - отдельным PR, `report` - называется в PR без починки, `ignore` - не трогается; дефект, внесенный самим PR, чинится в нем при любом значении ([CONTRIBUTING §10](../../payload/.harness/CONTRIBUTING.md#10-находки-по-пути)) |
| `agents.review` | `decision` | `choice` | круги ревью сессии конвейера без флага `--review`: `local` (по умолчанию) - круги идут локально и доводят PR до Ready; `ci` - круги в CI, локальный круг заменяет недоступный и Ready не дает. Проект с настроенным кругом ревью в CI ставит `ci` сам командой `ah change`. Читается с базовой ветки задачи. Выключенный модуль `review` на той же базе дает локальный круг и эту настройку не читает |
| `agents.pushback` | `decision` | `choice` | спор агента с постановщиком задачи: `full` (по умолчанию) - каждое утверждение проверяется, агент называет пробелы и спорные места в архитектуре, требованиях, производительности и сложности кода и предлагает лучшее решение; `critical` - оспариваются только отклонения от архитектуры, требований и логики; `none` - агент не спорит. Тем же значением шаг `speckit-market` решает, оспаривать ли ответы `clarify`. Уточнение по вопросу запрашивается один раз: выбор человека закрывает вопрос |
| `agents.envScript` | `fact` | `text` | скрипт проекта от корня репозитория, который по `--export` печатает команды `export` окружения запуска стека. Его подключает после общего тулчейна [`session-env.sh`](../../payload/.harness/provisioning/scripts/session-env.sh): в файлах старта Bash и в файле окружения удаленной сессии; пусто - только общий тулчейн |

`agents.cli` и `agents.tools` - решения `static` ([настройка](../maintainers/harness.md#настройка)). Их меняют
правкой манифеста и `apply`, а `pack` переносит их в архив под решения. Они лежат в корне манифеста; выбор агента
остается в `modules.agents`, агента CI - в `modules.ci-agent`. Процессы и промпты ссылаются полем `runner` на
исполнителя: `review-code`, `review-requirements`, `review-architecture`, `issue-agent`, `alert-triage`.
Пул машин CI задает отдельный модуль `runners`.

### `ci-agent`

Агент в CI - ответ на вопрос "Какую модель вы используете в CI?"; требует `forge`. Один ответ задает
исполнителя ревью, агента задач и разбора алертов в CI. Модель - модель комплекта для провайдера
(`KINDS` в `agent_provider.py`), усилие - по процессу (`efforts` методологии).
Выключен - агентов в CI нет: модули `review`, `issue-agent` и `alert-triage` выключаются, ревью и
задачи ведет агент разработки локально, алерты разбирает дежурный. Установщик подставляет провайдера
в файлы CI.

| Расширение | Что ставит |
| --- | --- |
| `ci-agent/claude-code` | исполнитель Claude Code CLI; секрет `CLAUDE_CODE_OAUTH_TOKEN` |
| `ci-agent/codex` | исполнитель Codex CLI; вход - настройка `ci-agent/codex.auth`; запреты сессии собираются при запуске |
| `ci-agent/cursor` | исполнитель Cursor Agent CLI; секрет `CURSOR_API_KEY`; запреты сессии собираются при запуске |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `ci-agent/codex.auth` | `decision` | `choice` | вход Codex: `api-key` - секрет `CODEX_API_KEY`, его сверяет `forge-setup.py`; `chatgpt` - вход ChatGPT в `CODEX_HOME/auth.json` своего раннера, секрет не нужен; по умолчанию `api-key` |

### `review`

Круг ревью PR агентами в CI; требует `forge`, `ci-check` и `ci-agent`. Модуль ставит круг у площадки - `code-review.yml` у
GitHub, `.gitlab/ci/review.yml` с дочерним конвейером `.gitlab/ci/review-round.yml` у GitLab, - его
шаги `review-round.py`, запуск сессии агента `agent-run.py`, план и публикатор вердикта, гейт метки
круга ([ci-cd](../maintainers/ci-cd.md)). Выключен - ревью идет локальным кругом скилла `ah-review`. Исполнителя
задает модуль `ci-agent`.

### `issue-agent`

Агент в CI: его будит обращение к агенту в начале комментария или ревью и конец круга ревью на PR
конвейера; требует `forge`, `ci-check`, `tracker` и `ci-agent`. Модуль ставит воркфлоу агента у площадки - `issue-agent.yml`
у GitHub, `.gitlab/ci/agent.yml` у GitLab, - и промпт агента; событие GitLab разбирает задача
`harness-event` из `.gitlab/ci/events.yml`. Выключен - задачу и PR ведет агент разработчика скиллом
`ah-issue-dev`. Токен записи агента: секрет `AGENT_GITHUB_TOKEN` у GitHub, переменная
`AGENT_GITLAB_TOKEN` у GitLab. Исполнителя задает модуль `ci-agent`.

### `stands`

Стенды проекта: агенты читают диагностику стенда через MCP. Расширение ставит инструмент
`.harness/kit/mcp-stand/` - экземпляр на стенд со своим конфигом, учетными данными и сетью
([README](../../payload/.harness/mcp-stand/README.md)) - и сервер MCP каждого стенда у агентов разработки:
`.mcp.json` у Claude Code, `.cursor/mcp.json` у Cursor, `.codex/config.toml` у Codex. Вход агента
разработки - OAuth экземпляра. Выключен - агенты не читают стенды через MCP.

| Расширение | Что ставит |
| --- | --- |
| `stands/mcp-stand` | сервер MCP только для чтения: исходники снимком, телеметрия, состояние хоста и нагрузок, журналы нагрузок |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `stands/mcp-stand.list` | `decision` | `records` | стенды: `name` - имя сервера MCP у агентов, `url` - адрес `<public_url>/mcp` экземпляра, `token` - имя секрета CI с токеном для агентов в CI; обязательны `name` и `url` |

### Серверы MCP агентов

Комплект пишет в конфиг MCP каждого включенного агента только свои серверы: `.mcp.json` и
`enabledMcpjsonServers` в `.claude/settings.json` у Claude Code, `.cursor/mcp.json` у Cursor,
`.codex/config.toml` у Codex. Это сервер `lsp` стеков `dotnet` и `node` и серверы стендов
`stands/mcp-stand`. Внешние серверы (документация, поиск, образцы интерфейсов) команда добавляет в эти
конфиги сама своими ключами: комплект их не снимает.

### `alert-triage`

Разбор горящих алертов агентом в CI; требует `forge/github`, `tracker/github-issues` и `ci-agent`. Модуль ставит
конвейер `alert-triage.yml`, шаги и инструмент телеметрии `alert-triage.py` и промпт агента. Отбор
читает алерты через Grafana и ведет issue на ключ алерта; агент читает Prometheus, Loki и Tempo
через прокси источников той же Grafana по путям маршрута раннера разбора
([ci-cd](../maintainers/ci-cd.md#разбор-алертов)). Выключен - алерты разбирает дежурный. Токен записи
агента - секрет `AGENT_GITHUB_TOKEN`. Исполнителя задает модуль `ci-agent`.

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `alert-triage.grafana` | `decision` | `text` | адрес Grafana; обязательно |
| `alert-triage.auth` | `decision` | `text` | секрет `<пользователь>:<пароль>` Basic маршрута раннера разбора; по умолчанию `GRAFANA_TRIAGE_AUTH`; пустой секрет - анонимный доступ |
| `alert-triage.alertmanager` | `decision` | `text` | имя источника Alertmanager в Grafana для ссылки issue на горящие алерты; пусто - алерты Grafana |
| `alert-triage.header` | `decision` | `text` | заголовок со значением `1` у запроса с учетными данными, по которому край узнает маршрут раннера; пусто - без заголовка |
| `alert-triage.pathsFile` | `fact` | `text` | Python-файл со словарем `GRAFANA_OPS_PATHS` путей маршрута раннера: ключи `prometheus`, `loki`, `tempo`, `alerts`; пусто (по умолчанию) - разбор отказывает до чтения Grafana |
| `alert-triage.environment` | `decision` | `text` | окружение GitHub Actions заданий отбора и разбора; пусто - без окружения |
| `alert-triage.selectRunnerVar` | `decision` | `text` | переменная репозитория с метками `runs-on` отбора в JSON; пока она пуста, конвейер не запускается; пусто - отбор на `runners/github-actions.triage` |
| `alert-triage.severities` | `decision` | `texts` | значения метки `severity` в порядке приоритета; по умолчанию `["critical", "warning"]` |
| `alert-triage.component` | `decision` | `text` | метка компонента, вторая часть ключа issue; по умолчанию `component` |
| `alert-triage.group` | `decision` | `text` | метка группы ошибки, третья часть ключа и тред уведомления; пусто - ключ без группы |
| `alert-triage.label` | `decision` | `text` | метка issue алертов; по умолчанию `alert` |
| `alert-triage.cooldownHours` | `decision` | `text` | часы после завершенного разбора, в которые новое срабатывание открытого issue ждет в очереди; по умолчанию `24` |
| `alert-triage.limit` | `decision` | `text` | разборов на прогон отбора; по умолчанию `3`, остальные ждут в очереди |
| `alert-triage.notify` | `decision` | `text` | скрипт рассылки с контрактом `.harness/kit/notify/notify.sh` для ссылки на issue; пусто - рассылка модуля `notifications`, без модуля ссылки нет |
| `alert-triage.notifyToken` | `decision` | `text` | секрет токена канала, который шаг `link` передает рассылке переменной с именем секрета; по умолчанию `SLACK_BOT_TOKEN` |
| `alert-triage.notifyChannel` | `decision` | `text` | канал ссылки, переменная `NOTIFY_SLACK_CHANNEL` рассылки; пусто - канал настроек рассылки |
| `alert-triage.notifyThread` | `decision` | `text` | регулярное выражение, по которому рассылка ищет сообщение алерта для треда ссылки, `{}` - имя алерта с группой ошибки; пусто - отдельное сообщение |

### `githooks`

Git-хуки harness. С включенным модулем `apply` ставит основному клону `core.hooksPath` =
`.harness/kit/githooks`, с выключенным - снимает его; на старте сессии то же по `lock.json` делает
`ensure-repo-deps.sh`. Формат коммитов ветки проверяет и гейт `commit-format` в Check.

Вне конвейера хуки ничего не проверяют и не блокируют: основной клон получает только хуки синхронизации.
Их ставит сам модуль при любом выборе расширений: `post-checkout` ставит версию комплекта из lock после
переключения ветки, `post-merge` - после мержа и очищает завершенные рабочие копии. Оба запускаются через
`/bin/sh`, ничего не печатают и не завершаются ошибкой. Хуки расширений ниже стоят только в рабочих копиях
задач: выделение `task-worktree.py start` ставит копии `core.hooksPath` =
`.harness/kit/githooks/task` (`extensions.worktreeConfig`).

| Расширение | Что ставит в копию задачи |
| --- | --- |
| `githooks/commit-msg` | `commit-msg`: выделенная копия у сессии агента в ветке конвенции `git.branchConvention`, кроме веток установки и обновления комплекта, формат сообщения через `commit-format.sh` и трейлеры `Task-Branch`, `Issue` с включенным трекером (номер - из имени ветки или `task-worktree.py start --issue`), `PR` с включенным поставщиком кода и `Agent` коммиту агента для замера автономии |
| `githooks/pre-push` | `pre-push`: у сессии агента refs и SHA, в ветке конвенции, кроме веток установки и обновления комплекта, еще регистрация рабочей копии, у всех пробелы и маркеры конфликта через `git diff --check`; CR в конце строки хук пробелом не считает: концы строк задают `.editorconfig` проекта и форматтер стека; команды приложений хук не запускает; `reference-transaction`: refs автора |

### `sdd`

Разработка от спецификации. Выключен - постановку несет задача трекера.

| Расширение | Что ставит |
| --- | --- |
| `sdd/speckit` | Spec Kit: `.specify/`, скиллы `speckit-*`, `specs/README.md`, правило агентов `.agents/rules/specs.md`, гейт реестра требований ([delivery/sdd](../../payload/.agents/rules/specs.md)) |

### `prose`

Правила письма человеческого текста. Выключен - текст проверяет ревью.

| Расширение | Что ставит |
| --- | --- |
| `prose/vale` | `.vale.ini`, пакет стиля HumanizedText (канцелярит, клише, артефакты ИИ, стоп-слова, типографика, многословие, буква "ё" и другие правила каталога `.vale/styles/HumanizedText/`), правило `Glossary.yml`, которое `apply` собирает из колонки "Проверка" глоссария проекта (пересборка - `vale-lint.py --glossary`), гейт `prose` (`vale-lint.py`), `ensure-vale.sh` |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `prose/vale.glossaryLevel` | `decision` | `choice` | уровень `HumanizedText.Glossary`: `suggestion` - подсказка без блокировки (по умолчанию), `warning` - блокирует значения реестров текста; после изменения пересоберите правило `vale-lint.py --glossary` |
| `prose/vale.localeDictionaries` | `decision` | `texts` | имена файлов словарей интерфейса, значения которых проверяет Vale наравне с `messages.env`; по умолчанию `ru.json` |
| `prose/vale.glossaryValueExceptions` | `decision` | `records` | исключения только `HumanizedText.Glossary` для значений реестров; обязательны `path` - путь от корня проекта, `key` - полный ключ, `value` - полное исходное значение и `reason` - причина; по умолчанию пустой список |

Vale проверяет только реестры текста, который видит пользователь или оператор, по точным шаблонам
имен: значения `messages.env` и словарей интерфейса из `prose/vale.localeDictionaries`, а также классы
сообщений C# `*LogMessages.cs`, `*ErrorMessages.cs`, `*UserMessages.cs` и `*MetricMessages.cs`, которым
секция блока project `.vale.ini` назначает представление `View`; представление извлекает только
область `registry`, без комментариев. Значения реестров гейт подает Vale на stdin с расширением
`.messages.txt`, поэтому раздел `[*.messages.txt]` блока комплекта - внутренний формат, а не шаблон
файлов дерева; свои ключи для значений реестров проект пишет в блоке project разделом
`[**/*.messages.txt]`. Раздел `.vale.ini` шире этих шаблонов, например `[*.txt]` или `[*.cs]`, гейт `prose`
отклоняет. Документы Markdown, сообщения коммитов, тексты для поставщика кода, комментарии кода и
прочие файлы `.txt` и `.md` Vale не читает.
Значение по умолчанию позволяет установить комплект в проект с готовыми реестрами. После вычитки
проект выбирает `warning`, чтобы термины стали обязательными в значениях реестров.
Правила глоссария представления `RegistryGlossary` и `UserGlossary` сохраняют блокирующий уровень
`warning`.

Дифф, задевший вход гейта - `vale-lint.py`, глоссарий или путь из поля `inputs`
записи `prose` реестра, - проверяет все реестры, а не только измененные.

Исключение значения срабатывает при точном совпадении пути, полного ключа и всей исходной строки
до нормализации пробелов. Остальные правила Vale продолжают проверять это значение. Изменение
пути, ключа или значения возвращает проверку глоссария; причина объясняет, почему термин допустим.

### `secrets`

Поиск секретов в дереве и истории ветки. Выключен - секреты в дереве ищут только ревью и защита push у
поставщика кода, если она включена.

| Расширение | Что ставит |
| --- | --- |
| `secrets/gitleaks` | заготовку `.gitleaks.toml` и гейт `secret-scan` |

### `shell`

Проверка shell-скриптов.

| Расширение | Что ставит |
| --- | --- |
| `shell/shellcheck` | `check-shell.sh`, `ensure-shellcheck.sh`, гейт `shell-scripts` |

### `check-text`

Проверки текстов и документов проекта. Голая установка их не включает. Выключен - ссылки документов,
реестры сообщений и комментарии кода проверяет ревью; файлы агентов проверяет гейт ядра `agent-files`.

| Расширение | Что ставит |
| --- | --- |
| `check-text/docs` | `check-docs.py`, `check-doc-symbols.py`, `check-adr-refs.py` и гейты `docs-structure`, `doc-symbols`, `adr-reference`: ссылки и якоря во всех файлах Markdown, кроме путей под игнором git, структура `docs/`, имена кода и ADR в документах |
| `check-text/text-registry` | `check-text-registry.py` и гейт `text-registry`: текст для людей в скриптах и коде фронтенда лежит в реестре своего корня ([реестры текста](gates.md#реестры-текста)); язык текста гейт не проверяет |
| `check-text/code-comments` | `check-comments.py`, хук правки `comments-file` у Claude Code и Cursor и гейт `comment-layer` по правилам `docs.comments` |

### `test-usefulness`

Бюджет новых тестов PR: `check-test-budget.py` и гейт `test-usefulness` по [критерию полезности
теста](../../payload/.agents/rules/test-usefulness.md). Выключен - полезность новых тестов разбирают ревью и шаг
`test-audit` конвейера.

### `release`

Релиз конвейером harness; требует `forge`. Выключен - версию и тег ставит процесс проекта.

| Расширение | Что ставит |
| --- | --- |
| `release/tag-flow` | `release.py` и конвейер релиза площадки - `release.yml` и `release-cut.yml` с заготовкой `project-deploy.yml` у GitHub, `.gitlab/ci/release.yml` с дочерним конвейером `release-pipeline.yml` и заготовкой `project-deploy.yml` у GitLab: версия из тега, срез `release/*`, хотфикс, обратное слияние ([ci-cd](../maintainers/ci-cd.md#релиз)); [сессия релиза](../maintainers/ci-cd.md#сессия-релиза) - вызов `/ah-release` и skill `ah-release`, без модуля `/ah-release` отказывает |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `release/tag-flow.token` | `decision` | `text` | секрет токена записи, которым задания среза и обратного слияния создают ветку и PR, чтобы на PR сам стартовал Check; только ссылка на секрет, по умолчанию `RELEASE_TOKEN`; `static` - установка не спрашивает, меняет правка манифеста и `apply` |

### `notifications`

Уведомления конвейера: каналы - расширения модуля, рассылку ставит `.harness/kit/notify/`
([ci-cd](../maintainers/ci-cd.md#уведомления)). Выключен - итог релиза остается в сводке прогона CI.

| Расширение | Что ставит |
| --- | --- |
| `notifications/forge` | комментарий PR у поставщика кода или блок в описании PR; требует `forge` |
| `notifications/slack` | сообщение в канал Slack ботом |

| Настройка | Вид | Форма | Что задает |
| --- | --- | --- | --- |
| `notifications.events` | `decision` | `object` | каналы по видам уведомлений, например `{"release": ["slack"]}`; вид без записи идет во все включенные каналы |
| `notifications/forge.onFailure` | `decision` | `choice` | отказ доставки: `fatal` роняет шаг, `warn` (по умолчанию) печатает предупреждение |
| `notifications/slack.channel` | `decision` | `text` | канал Slack: литерал или ссылка на переменную окружения; переменная `NOTIFY_SLACK_CHANNEL` уведомления его заменяет |
| `notifications/slack.token` | `decision` | `text` | токен бота: только ссылка на секрет, по умолчанию `SLACK_BOT_TOKEN` |
| `notifications/slack.onFailure` | `decision` | `choice` | отказ доставки: `fatal` роняет шаг, `warn` печатает предупреждение |

## Внешние зависимости

Версии здесь не пишут: их держат машинные источники.
Сверку с машиной печатает `doctor` установщика комплекта; зависимость невключенного пути не проверяется.

| Зависимость | Путь | Источник версии |
| --- | --- | --- |
| git, bash, Python | `core` | минимум - `dependencies` в `kit.json` архива комплекта |
| Vale | `prose/vale` | `VALE_VERSION` в `ensure-vale.sh` |
| shellcheck | `shell/shellcheck` | `SHELLCHECK_VERSION` в `ensure-shellcheck.sh` |
| gitleaks или Docker | `secrets/gitleaks` | образ по digest в `check-all.py` ([скан секретов](gates.md#гейт-проекта)); без Docker - `GITLEAKS_VERSION` в `ensure-gitleaks.sh` |
| Node.js, npm, ESLint, typescript-eslint | `stack/node` | `.node-version`, `devEngines` и `devDependencies` корневого `package.json` |
| .NET SDK | `stack/dotnet` | `global.json` решения |
| CSharpier | `stack/dotnet` | `.config/dotnet-tools.json`: запись `csharpier` ставит комплект, остальные инструменты манифеста - проектные |
| PowerShell | `stack/dotnet` | `PWSH_VERSION` в `ensure-pwsh.sh`; нужен только хуку очистки кода .NET перед коммитом |
| GitHub CLI `gh` | `forge/github` | не закреплена: адаптер GitHub берет `gh` с PATH |
| Spec Kit CLI | `sdd/speckit` | `.specify/init-options.json`; нужен только обновлению поставки `.specify/` |
| Claude Code CLI | `ci-agent/claude-code` | `agents.cli.claudeVersion` в `.harness/project/manifest.json`; ставит `ensure-agent-cli.sh` |
| Codex CLI | `ci-agent/codex` | `agents.cli.codexVersion` в `.harness/project/manifest.json`; ставит `ensure-agent-cli.sh` |
| Cursor Agent CLI | `agents/cursor`, `ci-agent/cursor` | `agents.cli.cursorVersion` в `.harness/project/manifest.json`, sha256 пакетов в `ensure-agent-cli.sh` |
| csharp-ls | `stack/dotnet` | `installation.csharp` в `.lsp-mcp.json` |
| typescript-language-server, TypeScript | `stack/node` | `installation.npm` в `.lsp-mcp.json` |
| lsp-mcp-server, Node.js | `stack/dotnet`, `stack/node` | `installation.npm` в `.lsp-mcp.json`; Node.js моста - с PATH |
| пакет `mcp`, образ Python | `stands/mcp-stand` | `.harness/kit/mcp-stand/requirements.txt`, digest образа в `.harness/kit/mcp-stand/Dockerfile` |

## Конвейер ah-issue-dev и площадка

Композиции объявлены в [`.harness/kit/pipelines.json`](../../payload/.harness/pipelines.json): только ссылки
на процессы, зависимости и переходы. Определения процессов, промпты и политики лежат в
[`.harness/kit/methodology.json`](../../payload/.harness/methodology.json); исполнители и версии CLI - в
`agents` манифеста проекта. Связи сверяет
[`check-pipeline.py`](../../payload/.harness/scripts/check/check-pipeline.py), исполнение и подтверждения стадий -
[`pipeline-run.py`](../../payload/.harness/scripts/pipeline/pipeline-run.py), инструкции агента -
[`ah-issue-dev`](../../payload/.agents/skills/ah-issue-dev/SKILL.md).
[`forge-setup.py`](../../payload/.harness/scripts/release/forge-setup.py) ставит недостающие метки, сверяет по
именам секреты включенных расширений, у GitLab заводит вебхук событий и печатает владельцу то, чего
сделать не может: защиту веток и свои раннеры.

| Настройка GitHub | Значение |
| --- | --- |
| метки | `processes.review.label`, `processes.review.failedLabel`, `processes.review.managedLabel`, `processes.review.fallback.label` и `processes.merge.steps[merge].handoff.label` методологии; с модулем `alert-triage` - `alert-triage.label`; с `tracker/github-issues` - метки задачи `policies.issues.types` и `policies.issues.priorities` с их описаниями |
| секрет `CLAUDE_CODE_OAUTH_TOKEN` | исполнитель `claude-code` ревью, агента задач и разбора алертов |
| секрет `CURSOR_API_KEY` | исполнитель `cursor` |
| секрет `CODEX_API_KEY` | исполнитель `codex` с `auth` = `api-key` |
| секрет `AGENT_GITHUB_TOKEN` | правки, комментарии, метки и PR агента задач и разбора алертов: права `contents`, `pull-requests` и `issues` на запись |
| секрет `release/tag-flow.token` | с модулем `release` - по умолчанию `RELEASE_TOKEN`: ветки и PR среза и обратного слияния от учетной записи владельца токена; fine-grained PAT с правами `contents`, `pull-requests` и `workflows` на запись ([ci-cd](../maintainers/ci-cd.md#релиз)) |
| секреты разбора алертов | с модулем `alert-triage` - `alert-triage.auth` и `alert-triage.notifyToken`, в окружении `alert-triage.environment`, если оно задано; переменная `alert-triage.selectRunnerVar` - метки раннеров отбора в JSON |
| секрет `ISSUE_LINK_TOKEN` | привязка ветки к задаче и закрытие задач после мержа; без него воркфлоу берут `GITHUB_TOKEN`, и при нехватке его прав привязка отказывает в журнале прогона, а закрытие - предупреждением |
| защита ветки | ставит владелец по списку, который печатает `forge-setup.py` |

| Настройка GitLab | Значение |
| --- | --- |
| метки | те же, что у GitHub |
| переменная `GITLAB_TOKEN` | токен конвейера с правом `api`: круг ревью, события, релиз; protected и masked с окружением `harness`; с ролью Maintainer `forge-setup.py` заводит вебхук событий |
| переменная секрета релиза | с модулем `release` - секрет `release/tag-flow.token`, по умолчанию `RELEASE_TOKEN`: токен с правом `api` для ветки и MR среза и обратного слияния, protected и masked с окружением `harness`; значение `{"secret": "GITLAB_TOKEN"}` берет токен конвейера |
| переменная `AGENT_GITLAB_TOKEN` | с модулем `issue-agent` - токен учетной записи агента с правом `api` и ролью Developer: правки, комментарии и MR агента; protected и masked с окружением `harness*` |
| переменная `GITLAB_READ_TOKEN` | с модулем `review` - токен с правами `read_api` и `read_repository` и ролью Reporter, masked: задания проходов круга читают им запрос, его голову и результаты на ней; `harness-check` токена не берет и данных запроса не читает |
| переменная секрета трекера | с `tracker/jira` - секрет `tracker/jira.token`, по умолчанию `JIRA_TOKEN`, protected и masked, значения по окружениям: `harness` - токен конвейера, `harness-agent` - отдельный токен учетной записи агента, `review-read` - токен только для чтения задач для проходов круга. |
| переменные токенов стендов | с модулем `stands` - имена из `stands/mcp-stand.list[].token`: protected и masked с окружением `harness*` |
| переменные исполнителя | `CLAUDE_CODE_OAUTH_TOKEN`, `CURSOR_API_KEY` или `CODEX_API_KEY` (у `codex` с `auth` = `api-key`) по расширению модуля `ci-agent` |
| вебхук событий | события Merge request и Comments на адрес триггера конвейера ветки `git.baseBranch` ([ci-cd](../maintainers/ci-cd.md#события-gitlab)); `forge-setup.py` переносит прежний вебхук комплекта с другой ветки |
| версия | GitLab 16.10 и новее: `workflow:rules:auto_cancel` |
| свои задания и `workflow` проекта | с модулем `review` или `issue-agent` - в файлах `include` с правилом `if: $HARNESS_PIPELINE == null`, не в `.gitlab-ci.yml`; без них в `.gitlab-ci.yml` вне блока комплекта нельзя только `workflow`, когда он есть у комплекта ([ci-cd](../maintainers/ci-cd.md#события-gitlab)) |

Роль Maintainer видит значения переменных CI/CD: учетные записи `AGENT_GITLAB_TOKEN` и `GITLAB_READ_TOKEN`
ее не получают.
