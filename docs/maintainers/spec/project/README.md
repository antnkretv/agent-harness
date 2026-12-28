# Файлы проекта по режимам установки

`local` - режим по умолчанию: в git ничего ([local/README.md](local/README.md)). В режиме `project` в git уходит `.ah/` без состояния и локального конфига и файлы CI: [github/](github/), [gitlab/](gitlab/). Файлы в этих каталогах - итог `ah init` для типичного ответа, описанного в шапке `config.yaml`.

| Файл | local | project, GitHub | project, GitLab | Кто пишет |
| --- | --- | --- | --- | --- |
| `.ah/config.yaml` | вне git, личный | git | git | `ah init` - только отличия от умолчаний и записи `checks` пресета; дальше человек или агент в PR; `ah upgrade` переносит схему с порядком ключей |
| `.ah/lock.json` | вне git | git | git | только `ah`: `ah init`, `ah upgrade` |
| `.ah/.gitignore` | вне git | git | git | `ah init`: исключает `config.local.yaml` |
| `.ah/worktrees/.gitignore` | вне git | вне git | вне git | движок: исключает состояние запусков |
| `.ah/registry.yaml` | вне git | git | git | агент скиллом реестра `ah-registry`; в project человек принимает его PR |
| `.ah/workflows/<имя>/`, `.ah/prompts/<владелец>/`, `.ah/templates/<владелец>/` | вне git | git | git | `ah eject`, `ah workflow eject` или человек; дальше файлом владеет проект |
| `.ah/extensions/<модуль>.<имя>/` | вне git | git | git | человек |
| `.ah/config.local.yaml` | вне git | вне git | вне git | человек, `ah agents add <имя>` |
| `.ah/worktrees/<ветка>/` (`context/`, `tree/`) | вне git | вне git | вне git | движок при `ah workflow run` |
| `.ah/state/` | вне git | вне git | вне git | движок: журнал всех запусков проекта; удаляет только человек командой `ah workflow log prune` |
| `.ah/export/` | вне git | вне git | вне git | `ah workflow log export`: архивы запусков; удаляет их человек |
| `.ah/locks/<id>` | вне git | вне git | вне git | движок: блокировка запуска, пока его ведет процесс |
| `.ah/state/.gitignore`, `.ah/export/.gitignore`, `.ah/locks/.gitignore` | вне git | вне git | вне git | движок: прячет каталог целиком, и себя тоже |
| строка `.ah/` в `.git/info/exclude` | да | нет | нет | `ah init` |
| файлы `ah-*` в каталогах агента | вне git | вне git | вне git | `ah sync`, сам вписывает их в `.git/info/exclude` |
| `.github/workflows/ah-check.yml` | - | git, если своего CI нет и выбран `github-actions` | - | действие `init` расширения `cicd.github-actions` при `ah init` |
| `.github/workflows/ah-run.yml` | - | git, только при `triggers` | - | действие `sync` расширения `cicd.github-actions` при `ah sync` и `ah upgrade` |
| `.gitlab-ci.yml` | - | - | git, если своего CI нет и выбран `gitlab-ci` | действие `init` расширения `cicd.gitlab-ci` при `ah init` |
| `.gitlab/ci/ah-run.yml` | - | - | git, только при `triggers` | действие `sync` расширения `cicd.gitlab-ci` при `ah sync` и `ah upgrade` |
| шаг `ah cicd check` в CI проекта | - | файл CI проекта | `.gitlab-ci.yml` проекта | агент, который вызвал `ah init`, или человек по находке `init`; код комплекта чужой файл не правит |
| строка `include` файла `.gitlab/ci/ah-run.yml` | - | - | `.gitlab-ci.yml` проекта | агент или человек по находке `sync` или проверки doctor `include`, если `.gitlab-ci.yml` свой |
| `.specify/`, `specs/` | по методологии | git | git | сам Spec Kit при `methodology.speckit` |
| скиллы `speckit-*` в каталогах агентов | по методологии | git | git | сам Spec Kit при `methodology.speckit` |
| `docs/superpowers/` | по методологии | git | git | скиллы Superpowers при `methodology.superpowers` |

- `sha256` в `lock.json` - контрольная сумма архива выпуска 2.0.0; в пакете стоят нули.
- Кроме скиллов Spec Kit, в git проекта нет файлов агентов, хуков git, блоков в `.gitignore`, `AGENTS.md` и `README.md`: хуки агента `ah sync` пишет в файл хуков пользователя.
- `<sha40>` в файлах GitHub Actions - закрепленный хеш действия, его подставляет расширение `cicd.github-actions` и сверяет гейт `action-pins`.
