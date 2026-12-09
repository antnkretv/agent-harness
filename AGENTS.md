# Agents: репозиторий agent-harness

| Путь | Что это |
| --- | --- |
| `payload/` | файлы, которые комплект ставит в проекты |
| `installer/` | установщик: вход `installer/ah.py`, манифест комплекта `installer/kit.json`, каталог модулей `installer/modules.json` |
| `tools/kit.py` | сборка, сверка и smoke |

Устройство комплекта, проверка, правка и выпуск - [MAINTAINING.md](MAINTAINING.md).

## Обязательные правила

- В репозитории комплекта действуют правила, которые комплект ставит проектам: [`payload/.agents/rules/`](payload/.agents/rules/).
- Ветки, коммиты, PR и мерж - [`CONTRIBUTING.md`](payload/.harness/CONTRIBUTING.md).
- Перед мержем - `kit.py check --adapters` ([сборка и проверка](MAINTAINING.md#сборка-и-проверка)).
- Проверяй каждое утверждение постановщика. Уточнение запрашивай один раз: выбор человека закрывает вопрос.
