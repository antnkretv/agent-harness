# Проверка команды `modules`

Из корня репозитория комплекта:

```bash
payload/.harness/hooks/python.cmd tools/kit.py modules
payload/.harness/hooks/python.cmd tools/kit.py --help
```

- Первая команда завершается с кодом 0. Первая строка - `tracker`, под ней с отступом `github-issues`,
  `gitlab-issues` и `jira`; под `prose`, `secret-scan` и `lsp` строк расширений нет.
- Модули идут в порядке `order`, а набор строк совпадает с каталогом `installer/modules.json`.
- Справка называет команду `modules` с описанием.
