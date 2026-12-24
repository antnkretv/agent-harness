# Quickstart: проверка отказа

Команды запускают из корня репозитория.

| Команда | Ожидание |
| --- | --- |
| `python3 tools/kit.py check --no-smoke --matrix` | код 2, в stderr названы оба флага, сообщения о сверенном комплекте нет |
| `python3 tools/kit.py check --matrix --no-smoke` | то же |
| `python3 tools/kit.py check --adapters --no-smoke` | код 2, как до правки |
| `python3 tools/kit.py check --no-smoke` | проверка идет как до правки |
| `python3 tools/kit.py check --adapters --matrix` | флаги приняты, идет полный перебор; нужны инструменты smoke |
