# Проверка: роли файлов поставки в kit.py

Из корня репозитория:

```bash
payload/.harness/hooks/python.cmd tools/kit.py roles
```

- Каждая строка - роль, табуляция, число файлов; числа не возрастают, равные идут по алфавиту.
- Сумма чисел равна числу файлов поставки:

```bash
payload/.harness/hooks/python.cmd tools/kit.py roles | awk '{sum += $2} END {print sum}'
payload/.harness/hooks/python.cmd -c "from pathlib import Path; from installer.catalog import load_kit; print(len(load_kit(Path.cwd())['files']))"
```
