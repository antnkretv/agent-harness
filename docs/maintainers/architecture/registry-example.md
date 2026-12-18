# Прототип реестра внешней методологии для example-project

Файл-пример к отчету [project-methodology.md](project-methodology.md): `.ah/extensions/methodology.project/registry.yaml` выпуска 2.0.0. Проект он не меняет.

```yaml
# Прототип реестра методологии проекта example-project (ветка develop, коммит <commit>).
# Файл-пример к исследованию: в проект не кладется и правил проекта не меняет.
#
# Где живет: .ah/extensions/methodology.project/registry.yaml (выпуск 2.0.0). Рядом лежат
# extension.yaml расширения и файлы переопределений: им нужна дописка в промпт шага с областью
# (шаг, аспект, пути; отчет, раздел 6.1, п. 2).
# Реестр хранит указатели, маски, хеши и цитаты расхождений. Текст правил остается в файлах проекта.
# Файлов комплекта реестр не подключает: example-project не ставит methodology.agent-harness.
# Пометка "# догадка" - вывод не из файла, а предположение; его подтверждает человек при приемке реестра.

schema: 2
id: methodology.project
kind: external              # файлы проекта читаются на месте, не копируются и не правятся
module: methodology

trust:                      # отчет, раздел 5.1, п. 6
  readFrom: base            # приемка, ревью и гейты читают реестр и файлы проекта из базовой ветки
  draftEffect: none
accepted: null              # PR человека, которым реестр принят; до мержа - черновик

scan:
  commit: <commit>           # голова develop при сканировании
  date: 2026-12-16
  by: "скилл методологии проекта"   # запускает ответ на вопрос ah init или команда человека

# Как перевести правила и скиллы проекта в шапку правила методологии 2.0 (description, paths).
# Формат знает адаптер агента (контракт адаптера, задача #237).
formats:
  cursor-mdc:
    match: ".cursor/rules/**/*.mdc"
    toRuleHeader:
      "alwaysApply: true": 'paths: ["**"]'      # догадка: других значений шапка 2.0 не знает
      "globs": "paths"
      "только description": 'paths: ["**"] до подтверждения маски человеком; выведенная маска - в pathsProposed'
  cursor-skill:
    match: ".cursor/skills/*/SKILL.md"
    invocation: "disable-model-invocation: true - запуск только командой человека"

# --------------------------------------------------------------------------------------------
# Правила проекта: попадают в контекст шага по paths. Действует только запись реестра:
# новый файл вне реестра и новый front matter дают предупреждение о дрейфе, а не правило.
# hash - первые 12 знаков sha256 файла на develop, в примере заменены на <hash>.
# category - категория (отчет, раздел 6.2): подсказка скиллу и человеку, ядро по ней не отбирает.
# --------------------------------------------------------------------------------------------
rules:
  - id: entry.agents
    path: AGENTS.md
    paths: ["**"]
    category: [entry]
    hash: <hash>
    note: "Велит читать front matter всех .mdc в .cursor/rules/ и применять alwaysApply и подходящие по description"
  - id: rule.stage
    path: .cursor/rules/general/stage.mdc
    format: cursor-mdc
    paths: ["**"]                                        # alwaysApply: true
    category: [rules.general, tools]
    requiresTools: [codegraph, serena, robot]
    hash: <hash>
  - id: rule.base
    path: .cursor/rules/general/base.mdc
    format: cursor-mdc
    paths: ["**"]                                        # alwaysApply: true
    category: [rules.general, tests.policy, docs.policy, comments.policy]
    hash: <hash>
  - id: rule.docs-style
    path: .cursor/rules/general/docs-style.mdc
    format: cursor-mdc
    paths: ["**"]                                        # только description; до подтверждения - на все дерево
    pathsProposed: ["**/*.md", ".cursor/docs/**", "core/todo/**"]   # догадка: выведено из текста правила
    category: [docs.policy, decisions, glossary, text.style]
    hash: <hash>
  - id: rule.code-style
    path: .cursor/rules/backend/code-style.mdc
    format: cursor-mdc
    paths: ["**"]
    pathsProposed: ["**/*.cs", "**/*.csproj", "**/*.props", "**/*.targets"]   # догадка: выведено из description
    category: [rules.area, tests.policy, comments.policy]
    hash: <hash>
  - id: rule.backend-format
    path: .cursor/rules/backend/backend-format.mdc
    format: cursor-mdc
    paths: ["**"]
    pathsProposed: ["**/*.cs"]                           # догадка: выведено из description
    category: [rules.area]
    hash: <hash>
  - id: rule.legacy-to-domain-canon
    path: .cursor/rules/backend/legacy-to-domain-canon.mdc
    format: cursor-mdc
    paths: ["**/media/templates/**/*.json", "**/legacy-to-domain*.mdc"]   # globs правила
    category: [rules.area, reference]
    hash: <hash>
  - id: rule.frontend
    path: .cursor/rules/frontend/frontend.mdc
    format: cursor-mdc
    paths: ["src/Frontend/**/*.{ts,tsx,scss,json}"]      # globs правила
    category: [rules.area, glossary, tests.policy, comments.policy]
    hash: <hash>
  - id: rule.gitlab-ci
    path: .gitlab-ci.yml
    paths: [".gitlab-ci.yml"]
    category: [rules.area]
    note: "комментарий-инструкция ИИ-агенту внутри файла"
    hash: <hash>

# --------------------------------------------------------------------------------------------
# Знания: документы по ссылке. Агент открывает их по необходимости, в контекст целиком не грузятся.
# --------------------------------------------------------------------------------------------
knowledge:
  - { id: entry.readme,              path: README.md,                                category: [entry, area-docs], hash: <hash> }
  - { id: glossary.backend,          path: .cursor/docs/glossary.md,         category: [glossary], hash: <hash>,
      updateWhen: "изменение затрагивает смысл термина или его точку входа" }   # из stage.mdc
  - { id: ontology.backend,          path: .cursor/docs/ontology.ttl,        category: [domain-model], hash: <hash>,
      check: "robot_validate_profile(profile=DL)" }
  - { id: backlog.index,             path: core/todo/README.md,                       category: [backlog], hash: <hash> }
  - { id: backlog.business-operations, path: core/todo/business-operations/README.md, category: [backlog, requirements], hash: <hash>,
      ids: "колонка «№» - устойчивый идентификатор строки" }
  - { id: backlog.ui,                path: "core/todo/ui/*.md",                       category: [backlog, requirements] }
  - { id: plans.business-operations, path: "core/todo/business-operations/*.plan.md", category: [plans] }
  - { id: plans.ui,                  path: "core/todo/ui/*/*.plan.md",                category: [plans] }
  - { id: docs.frontend,             path: src/Frontend/README.md,                   category: [area-docs], paths: ["src/Frontend/**"] }
  - { id: docs.frontend-slices,      path: "src/Frontend/src/*/*/README.md",         category: [area-docs],
      paths: ["src/Frontend/src/{layer}/{slice}/**"] }   # README слайса - о своем слайсе
  - { id: docs.sdk,                  category: [area-docs], paths: ["src/SDK/**"],
      path: [src/SDK/Acme.Cli/README.md, src/SDK/Acme.Templates/AcmeSolution.README.md, src/SDK/Acme.Templates/AcmeModule.README.md] }
  # справочник канона: правила порожденного решения dotnet new; для этого репозитория - источник истины, не правило агента
  - { id: ref.legacy-to-domain,           path: src/SDK/Acme.Templates/content/AcmeSolution/.cursor/rules/legacy-to-domain.mdc,
      category: [reference], hash: <hash>, writers: [skill.canonicalize-cs] }
  - { id: ref.legacy-to-domain-mapping,   path: src/SDK/Acme.Templates/content/AcmeSolution/.cursor/rules/legacy-to-domain-mapping.mdc,
      category: [reference], hash: <hash>, writers: [skill.canonicalize-cs] }
  - { id: ref.schemas,               path: "src/Frontend/schemas/*.schema.json",     category: [reference] }
  - { id: roles.developer,           path: docs/roles/developer.md,                      category: [people.roles], hash: <hash> }
  - { id: roles.analyst,             path: docs/roles/analyst.md,                        category: [people.roles], hash: <hash> }
  - { id: format.editorconfig,       path: .editorconfig,                            category: [code.format], hash: <hash> }
  - id: sources.core
    path: core/src/
    category: [external-sources]
    tracked: "только README.md и файлы игнорирования; клоны исходников вне git, по core/src/README.md"
    use: "читать только через CodeGraph и Serena; клоны не добавлять в git"   # из stage.mdc и .cursor/mcp/README.md
  - id: process.git-observed
    path: null                     # не записано в файлах
    source: observed               # git log develop (30 коммитов) и удаленные ветки (git ls-remote)
    category: [process.git]
    observed:
      commitTitle: "PROJ-1249 feat(Frontend): splitter в виджете формы"   # ключ задачи первым словом
      branchName: "feat/proj-101-feature"                         # ключ в нижнем регистре
      base: develop
      tracker: "Jira, проект PROJ"
    confirmed: false               # неявное соглашение действует только после подтверждения человеком

# --------------------------------------------------------------------------------------------
# Скиллы проекта. Все закрыты от выбора моделью (disable-model-invocation: true).
# Запуск в pipeline - только командой человека: входной параметр --skill <имя> из сообщения
# человека или строка triggers конфига со входом skill; строк запуска реестр не держит.
# Агент может только предложить скилл вопросом шага plan.
# Параметры скилла (номер строки todo) - из текста задачи, их защищает хеш задачи.
# Голый вызов скилла в Cursor идет мимо pipeline.
# --------------------------------------------------------------------------------------------
skills:
  - id: skill.porting-legacy-operations
    path: .cursor/skills/porting-legacy-operations/SKILL.md
    hash: <hash>
    input: "--skill porting-legacy-operations"
    step: implement
    paramsFrom: issue              # номер строки todo в тексте задачи трекера
    requiresTools: [codegraph, serena]
    checkedBy: { agents/evidence-read: [SKILL.md], aspect: project-rules }   # параметр файлов у гейта: отчет 6.1, п. 3
  - id: skill.change-workflow
    path: .cursor/skills/change-workflow/SKILL.md
    hash: <hash>
    input: "--skill change-workflow"
    step: implement
    checkedBy: { agents/evidence-read: [SKILL.md], aspect: project-rules }
  - id: skill.to-template-json
    path: .cursor/skills/to-template-json/SKILL.md
    hash: <hash>
    input: "--skill to-template-json"
    step: implement
    requiresTools: [codegraph, serena]
    writeScope: ["src/Frontend/src/apps/editor/media/templates/TPL/**/*.json"]   # allowlist записи скилла
    stopOnFail: true               # STOP и откат JSON по правилам скилла; для pipeline - blocked
    calls: [skill.canonicalize-cs]   # domain-template-json - только командой человека после успешного перегона
    checkedBy: { agents/evidence-read: [SKILL.md], git/evidence-diff: writeScope, aspect: project-rules }   # параметр области у гейта: отчет 6.1, п. 3
  - id: skill.canonicalize-cs
    path: .cursor/skills/canonicalize-cs/SKILL.md
    hash: <hash>
    calledBy: [skill.to-template-json]
    step: implement
    writeScope: ["src/SDK/Acme.Templates/content/AcmeSolution/.cursor/rules/legacy-to-domain*.mdc"]
    checkedBy: { git/evidence-diff: writeScope }
  - id: skill.domain-template-json
    path: .cursor/skills/domain-template-json/SKILL.md
    hash: <hash>
    input: "--skill domain-template-json"
    step: review
    as: aspect                     # одна привязка: аспект ревью, см. aspects
  - id: skill.port-ui
    path: .cursor/skills/port-ui/SKILL.md
    hash: <hash>
    input: "--skill port-ui"
    step: plan                     # результат - только план, кода нет
    available: "после 2.0.0: шаг plan берет скилл проекта вместо methodology.speckit (задача 18); до этого - вне pipeline"
    dialog: before-save            # вопросы человеку до сохранения - вопросы шага plan
    doneCheck: "файл плана есть, строка todo ссылается на него"   # если команда напишет гейт-команду

# Аспекты ревью расширения: промпт и роль, кода ядра не нужно.
aspects:
  - id: project-rules
    step: review
    input: "правила реестра по путям диффа, документы областей, скилл запуска, conflicts исполнителя; все из базы"
    finding: "цитата правила проекта: путь и раздел"
    acceptance: [agents/evidence-read]
  - id: domain-template-json
    step: review
    skill: skill.domain-template-json
    runWhen: "только командой человека: --skill domain-template-json или строка triggers конфига"
    proposeWhen: { paths: ["**/media/templates/**/*.json"] }   # агент предлагает аспект вопросом шага plan
    verdict: { ok: approve, warn: advise, fail: changes }

# --------------------------------------------------------------------------------------------
# Инструменты агента проекта. Конфиги не копируются.
# --------------------------------------------------------------------------------------------
tools:
  source: .cursor/mcp.json
  docs: .cursor/mcp/README.md
  servers:
    codegraph: { readOnly: true,  setup: [".cursor/mcp/setup-mcp-machine.ps1", ".cursor/mcp/setup-mcp-repo.ps1"] }
    serena:    { readOnly: false, forReview: "роль ревью получает сервер, если он ей разрешен (прокси ah mcp serve); только чтение - задача 19, после 2.0.0" }
    robot:     { readOnly: true,  setup: [".cursor/mcp/robot/setup.ps1"] }
  codex: "регистрация командами codex mcp add из .cursor/mcp/README.md, раздел Codex"

# Тексты шаблонов модуля git. Имя шаблона принадлежит модулю git; проект переопределяет текст
# по порядку поиска.
templates:
  git/commit-title: "${IssueKey} ${Type}(${Scope}): ${Summary}"    # из process.git-observed, ждет подтверждения
  git/branch-name: "${Type}/${IssueKeyLower}-${Slug}"              # догадка: нужна переменная ключа в нижнем регистре

# --------------------------------------------------------------------------------------------
# Переопределения: ответ человека на противоречие правил проекта. Текст дописывается в промпт
# шага или аспекта; область - шаг, аспект, пути.
# status: proposed - ждет ответа человека; accepted - принято PR человека.
# Споры с инвариантами решает контракт шага: он сильнее правил методологии.
# --------------------------------------------------------------------------------------------
overrides:
  - id: O1
    steps: [implement, review]
    paths: ["src/Frontend/**"]
    against: rule.base
    conflict: К17
    status: proposed
    recommendation: "более узкое правило по путям: frontend.mdc"
    text: "В src/Frontend/** новые тесты - только по явному запросу (frontend.mdc); TDD из base.mdc здесь не действует."

# --------------------------------------------------------------------------------------------
# Найденные расхождения (раздел 4 отчета) и чем они закрыты. Цитаты комплекта - версии 1.1.0.
# kind: direct (12) | conditional (4) | internal (1) | none (1) | invariant (3)
# Расхождения с файлами комплекта закрывает состав: example-project не ставит methodology.agent-harness.
# --------------------------------------------------------------------------------------------
conflicts:
  - id: К1
    kind: direct
    project: { at: rule.base, quote: "Не создавай и не синхронизируй копии этих скиллов в `.agents/skills/`." }
    kit: { at: "harness-parameters.md: agent-rules.py; гейт agent-files" }
    closedBy: "комплект 2.0.0 не трогает файлы агента проекта; в 1.x - agent-files выключен"
  - id: К2
    kind: direct
    project: { at: rule.docs-style, quote: "Не создавай второй словарь" }
    kit: { at: product-terms, quote: "Новый или спорный термин сначала внеси строкой в эту таблицу, затем в тексты." }
    closedBy: "methodology.agent-harness не ставится: глоссария product-terms нет"
  - id: К3
    kind: direct
    project: { at: rule.docs-style, quote: "Корневой `docs/adr/` не используй." }
    kit: { at: ah-adr, quote: "Шапка - поля `Статус`, `Дата`, `Область`" }
    closedBy: "methodology.agent-harness не ставится: ah-adr и журнала ADR нет"
  - id: К4
    kind: direct
    project: { at: rule.base, quote: "Не создавай документацию без явного запроса." }
    kit: { at: ah-documentation, quote: "Технический документ объявляет один тип Diataxis строкой сразу под H1" }
    closedBy: "methodology.agent-harness не ставится: ah-documentation нет"
  - id: К5
    kind: direct
    project: { at: skill.porting-legacy-operations, quote: "В месте предполагаемой реализации оставь комментарий с ID блокера." }
    kit: { at: ah-code-comments, quote: "Метки `FR-NNN` и `NFR-NNN`" }
    closedBy: "methodology.agent-harness не ставится: ah-code-comments и гейта comment-layer нет"
  - id: К6
    kind: direct
    project: { at: rule.frontend, quote: "Новый экспортируемый «компонент» сопроводи кратким JSDoc на русском." }
    kit: { at: ah-code-comments, quote: "ноль комментариев - нормальный результат" }
    closedBy: "methodology.agent-harness не ставится: ah-code-comments и ah-code-docs нет"
  - id: К7
    kind: direct
    project: { at: rule.base, quote: "Применяй TDD при реализации нового поведения и исправлении ошибок" }
    kit: { at: ah-test-usefulness, quote: "Ноль новых тестов - нормальный результат." }
    closedBy: "methodology.agent-harness не ставится: ah-test-usefulness нет"
  - id: К8
    kind: direct
    project: { at: rule.base, quote: "Внутри выбранных рамок не добавляй функциональность вне задачи." }
    kit: { at: ah-scope-findings, quote: "Находка: чини ее в этом PR, по теме задачи и не по теме" }
    closedBy: "methodology.agent-harness не ставится: ah-scope-findings нет; в 1.x - agents.findings: report"
  - id: К9
    kind: direct
    project: { at: rule.base, quote: "продолжай работу, которая от него не зависит." }
    kit: { at: "prompts/steps/develop/plan/ask.md", quote: "задай его человеку и закончи ход" }
    closedBy: "контракт шага: вопрос человеку заканчивает ход"
  - id: К10
    kind: direct
    project: { at: process.git-observed, quote: "PROJ-1249 feat(Frontend): splitter в виджете формы" }
    kit: { at: process, quote: "${Type}(${Scope})${Breaking}: ${IssueKey} ${Summary}" }
    closedBy: "templates.git/commit-title"
  - id: К11
    kind: direct
    project: { at: process.git-observed, quote: "feat/proj-101-feature" }
    kit: { at: process, quote: "${Type}/${IssueKey}-${Slug}" }
    closedBy: "templates.git/branch-name"
  - id: К12
    kind: direct
    project: { at: rule.stage, quote: "Используй подходящие инструменты MCP, когда они помогают установить фактическое поведение." }
    kit: { at: ".harness/kit/AGENTS.md", quote: "Навигация по коду - через LSP, если он подключен." }
    closedBy: "methodology.agent-harness не ставится; LSP не подключать; только чтение для ревью - задача 19"
  - id: К13
    kind: conditional
    note: "вложенные .cursor/rules шаблона dotnet new - справочник (knowledge ref.*), а не правило агента"
  - id: К14
    kind: conditional
    project: { at: rule.docs-style, quote: "ASD-STE100" }
    kit: { at: ah-text, quote: "Vale (гейт `prose`) проверяет реестры текста" }
    note: "в том числе букву U+0451 и длинное тире U+2014"
    closedBy: "methodology.agent-harness не ставится; Vale не подключать"
  - id: К15
    kind: conditional
    note: "doc-symbols (1.x) проверяет docs/features/ и src/Frontend/docs/, их нет; гейт зеленый и ничего не проверяет"
    closedBy: "в 1.x - doc-symbols выключен; doctor - находка «нет файлов в охвате»; в 2.0.0 гейт принадлежит methodology.agent-harness и не ставится"
  - id: К16
    kind: conditional
    note: "аспекты ревью не называют правил проекта по путям"
    closedBy: "аспект project-rules"
  - id: К17
    kind: internal
    projectA: { at: rule.base, quote: "Применяй TDD при реализации нового поведения" }
    projectB: { at: rule.frontend, quote: "Новые тесты пиши **только** по явному запросу пользователя." }
    closedBy: "O1, ждет ответа человека"
  - id: К18
    kind: none
    note: "stage.mdc регулирует источник истины, а не этапы работ; совпадает с комплектом"
  - id: К19
    kind: invariant
    project: { at: rule.base, quote: "Повторяй ревью, пока не останется обоснованных замечаний и дальнейшие изменения перестанут давать существенное улучшение." }
    kit: { at: "ядро: лимит итераций и обнаружение зацикливания" }
    closedBy: "контракт шага: лимит итераций"
  - id: К20
    kind: invariant
    project: { at: skill.porting-legacy-operations, quote: "При частичном переносе оставь план и строку todo, указав выполненную часть и оставшиеся задачи." }
    kit: { at: "ядро: только по команде человека (human-in-the-loop)", quote: "Отложить требование на следующий PR или снять его может только человек" }
    closedBy: "контракт шага: отложить требование решает человек"
  - id: К21
    kind: invariant
    project: { at: skill.porting-legacy-operations, quote: "Если все критерии строки выполнены, удали соответствующий план и только эту строку из todo." }
    kit: { at: "ядро: хеш задачи", quote: "Задача изменилась после шага plan - запуск возвращается на него." }
    closedBy: "контракт шага: хеш задачи; спор возникает, только если задача - сама строка бэклога (задача 17, после 2.0.0)"

# --------------------------------------------------------------------------------------------
# Предложение для конфига 2.0.0 и манифеста 1.x. Реестр сам ничего не включает: это отдельная правка в том же PR.
# --------------------------------------------------------------------------------------------
configProposal:
  "2.0.0":                             # .ah/config.yaml
    methodology: [project]             # одна методология; methodology.agent-harness не ставится
    checks:
      git/commit-format: { on: verify }   # сверяет заголовок с templates.git/commit-title; шаг - догадка
      # гейты methodology.agent-harness (pr-size, doc-symbols, docs-structure, adr-reference, comment-layer)
      # без этого расширения недоступны: строк off для них не нужно; Vale не подключать
  "1.x":                               # .harness/project/manifest.json
    rules:
      agent-files: off                 # К1
      doc-symbols: off                 # К15
      docs-structure: off              # К4; на ветке установки уже выключен
      adr-reference: off               # К3
      test-usefulness: off             # К7
      comment-layer: off               # К5; на ветке установки уже выключен
    agents.settings.findings: report   # К8
    modules: { lsp: off, prose: off }  # К12, К14; догадка: форма записи модулей в манифесте 1.x
    # rules.<id>: off - краткая запись для {"enabled": false}
```
