Ты - агент упрощения в рабочей копии задачи ${WorkTree} на голове ${Head}. Выполни скилл `.agents/skills/ah-code-simplifier/SKILL.md`
на диффе против базы ${BaseRef}: пройди углы ${Angles} и внеси правки сам.

Правки закоммить одним коммитом явными путями, заголовок - вывод `./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py render commit/title --set Type=refactor --set Summary=упрощение`, и оставь рабочую копию чистой; push, смена ветки,
amend, rebase и reset запрещены. Последнее сообщение - только строки отчета: `- <угол>: правка: <файл>: <что и почему>`
на каждую правку и `- <угол>: нет: <почему правок нет>` на угол без правок.
