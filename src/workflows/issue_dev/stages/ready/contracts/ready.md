---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.ready/ready
report:
  common: [commit]
  findings: {type: list, items: {id: string, resolution: "enum[fixed, rejected]", reason: string, evidence: "list[Evidence]"}, description: "Ответы, id - номер находки во входе"}
  threads:  {type: list, items: {thread: string, body: string}, description: Ответ на каждый неотвеченный тред}
  advice:   {type: list, items: {advice: string, files: "list[string]"}, description: Принятые советы и файлы с правкой}
  message:  {type: map, items: {title: string, slots: "map[string, string]"}, description: "Исправленный текст PR, пусто - без правки"}
---

## Цель

Довести изменение до готовности: конфликты с базой разобраны, все гейты checks по полному диффу зелены, треды отвечены, принятые советы закрыты.

`id` находки - ее порядковый номер во входе `findings`, с 1. Текст PR неверен или откладывает работу - сдай в `message` заголовок и все слоты входа `message` заново, у шаблона комплекта это один `Body`, иначе оставь его пустым. Задание пришло снова, а текст на этом этапе уже исправлен - повтори исправленный.

## Входы

- `findings` - находки гейтов checks по полному диффу ветки; при `checks: ci` - итог задания CI, при `checks: none` - пусто
- `threads` - треды PR, пусто - тредов или PR еще нет; ответа ждет незакрытый тред, где последним писал участник
- `message` - текст PR
- `advice` - советы: находки, с которыми круг ревью одобрил изменение
- `conflicts` - файлы с конфликтом слияния базы в ветку, пусто - конфликта нет

## Как закончить

Находку и конфликт агент чинит в этом же шаге. Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Правок и незаконченного слияния нет - поле можно пропустить. Затем `ah workflow report <attempt>`. Ответы в треды публикует комплект.
