Описание PR:
1. Возьми заготовку из stdout и заполни ее слоты:
   `./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py form ChangeBody`
2. Собери описание, подав заполненную заготовку в stdin:
   `./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py render change/description --set-file ChangeBody=- ${DescriptionFlags}`
3. Опубликуй вывод без правок: `forge.py` принимает его в stdin через `--body -`. Если назвать
   модель нельзя, убери ее имя.
