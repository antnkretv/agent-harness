# Quickstart: проверка отказа smoke-tools

Команды запускаются из корня репозитория.

## Отказ

```bash
bash tools/smoke-tools.sh --githb; echo "код $?"
bash tools/smoke-tools.sh --github --foo; echo "код $?"
bash tools/smoke-tools.sh --github --github; echo "код $?"
bash tools/smoke-tools.sh github; echo "код $?"
bash tools/smoke-tools.sh ""; echo "код $?"
```

Каждый вызов сразу завершается с кодом 2. В stderr одна строка с аргументом и допустимыми значениями, stdout
пуст, журнала установки нет.

## Верные вызовы

Нужна сеть до серверов инструментов или уже установленные инструменты.

```bash
bash tools/smoke-tools.sh
GITHUB_PATH=$(mktemp) GITHUB_ENV=$(mktemp) bash -c 'bash tools/smoke-tools.sh --github && cat "$GITHUB_PATH" "$GITHUB_ENV"'
```

Первый печатает две строки `export`, второй - каталоги инструментов и строку `DOTNET_ROOT=`.
