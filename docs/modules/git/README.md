# Коммиты PR

> **Тип (Diataxis):** Справочник

Гейт `git/commit-format` сверяет каждый коммит PR, в том числе сделанный человеком без комплекта. Коммиты слияния он пропускает. Гейт входит в пресеты `minimal` и `recommended` и идет на этапе `ready` и в `ah cicd check`.

```text
feat(notes): #7 Add search

Notes are found by their text.

Task-Branch: feature/7-add-search
Issue: 7
```

- **Заголовок** - по настройке `git.commit-title`, до `git.commitTitleMax` символов. Тип - из `git.commit-types`, область и ключ задачи можно пропустить.
- **Тело** - до `git.commitBodyWords` слов, можно без него.
- **`Task-Branch`** обязателен: имя ветки PR или другой ветки по шаблонам настроек `git`. `Issue` гейт не требует.

Последний коммит без `Task-Branch`, который еще не ушел в origin, исправь командой:

```bash
git commit --amend --no-edit --trailer "Task-Branch: $(git branch --show-current)"
```

В PR выпуска и обратного слияния гейт сверяет только коммиты самого выпуска. Требование `Task-Branch` снимает свой шаблон `git.commit-message` без строки с `${Branch}`, весь гейт - запись `git/commit-format: off` в разделе `checks` файла `.ah/config.yaml`.
