# Agents: репозиторий agent-harness

| Путь | Что это |
| --- | --- |
| `payload/` | файлы, которые комплект ставит в проекты |
| `installer/` | установщик: вход `installer/ah.py`, состав комплекта `installer/kit.json`, каталог модулей `installer/modules.json` |
| `tools/kit.py` | сборка, сверка и smoke |

Устройство комплекта, проверка, правка и выпуск - [docs/maintainers/README.md](docs/maintainers/README.md).

## Обязательные правила

- В репозитории комплекта действуют правила, которые комплект ставит проектам: [`payload/.agents/rules/`](payload/.agents/rules/).
- Ветки, коммиты, PR и мерж - [`CONTRIBUTING.md`](payload/.harness/CONTRIBUTING.md).
- Перед мержем - `kit.py check --adapters` ([сборка и проверка](docs/maintainers/README.md#сборка-и-проверка)).
- Правила агентов комплекта, в том числе проверка постановки, - [`payload/.harness/AGENTS.md`](payload/.harness/AGENTS.md#обязательные-правила) со значением `agents.pushback=full`.
