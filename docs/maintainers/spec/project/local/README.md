# Режим local (по умолчанию): в git проекта ничего

- `ah init` пишет одну строку `.ah/` в `.git/info/exclude`; `.gitignore` проекта, установочного PR и файлов CI нет.
- Раскладка `.ah/` та же, что в режиме project: `config.yaml` (личный, без ограничений "только в проекте"), `lock.json`, `.gitignore`, `registry.yaml`, `state/`, `export/`, `worktrees/<ветка>/` с `context/`, `tree/`.
- Файлы `ah-*` в каталогах агента `ah sync` вписывает туда же в `.git/info/exclude`; хуки - в файл хуков пользователя.
- Модуль `cicd` не работает: команды `ah cicd check` и `ah cicd ci` отказывают с кодом 2, включенный модуль - находка `ah doctor`. Переход в project - убрать строку из `.git/info/exclude`.
