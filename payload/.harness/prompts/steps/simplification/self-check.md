# self-check

Перед PR пройди сам классы проверки проходов ревью: пронумерованные списки `.harness/kit/prompts/review/<проход>.md`
проходов `review.passes` в `.harness/kit/methodology.json`. Найденное исправь и закоммить до PR; классы о теле PR сверяй по описанию, которое соберешь
для PR, так что строка верна и после его открытия. На каждый номер запиши строку
`` - <проход>.<номер>: <найдено и исправлено: адрес | нет находок | неприменимо: причина> `` в слот заготовки
`./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py form SelfCheckReport` и собери отчет без `--out` командой
`./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py render report/self-check --set-file SelfCheckReport=<файл>`:
`--done self-check` примет только отчет текущей головы со строкой на каждый номер, а описание PR возьмет его само.
