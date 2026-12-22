# Режим local (по умолчанию): в git проекта ничего

- `ah init` пишет одну строку `.ah/` в `.git/info/exclude`; `.gitignore` проекта, установочного PR и файлов CI нет.
- Раскладка `.ah/` та же, что в режиме project: `config.yaml` (личный, без ограничений "только в проекте"), `lock.json`, `.gitignore`, `registry.yaml`, `worktrees/<ветка>/` с `run.db`, `context/`, `tree/`.
- Файлы `ah-*` в каталогах агента `ah sync` вписывает туда же в `.git/info/exclude`; хуки - в файл хуков пользователя.
- Модуль `cicd` не работает: команд `ah cicd check` и `ah cicd ci` нет, включенный модуль - находка `ah doctor`. Переход в project - убрать строку из `.git/info/exclude`.
