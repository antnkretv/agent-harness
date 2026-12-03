Нужен локальный круг: ${RoundReason}. Запусти его из ${WorkTree} параллельными агентами этой сессии.
Провайдер - ${SessionAgent}. Модель каждого прохода - ${ReviewModel}; усилие сессии проходам не наследуется.

1. Подготовь пакет:
./.harness/hooks/python.cmd .harness/kit/scripts/review/review-local.py --pr ${ChangeNumber} --reason ${LocalReasonKey} --provider ${SessionAgent} --context ${LocalContext} ${PassFlags}
2. По round.json запусти параллельно отдельного агента с новым контекстом на каждый проход. Передай только его промпт и пути пакета, без истории разработки и авторского аудита; файл постановки - только проходу, у которого в round.json задан context. В сессии без человека передай и ограничения команд из общего промпта исполнителя, если он их задает. Агенты читают закрепленное дерево, ничего не правят и не публикуют; голову до ответов не меняй.
3. Ответ каждого агента сохрани дословно в его файл response из round.json, журнал его сессии в формате провайдера - в файл journal: прочитанное круг берет только из журнала. Собери вердикты без публикации:
./.harness/hooks/python.cmd .harness/kit/scripts/review/review-local.py --pr ${ChangeNumber} --collect --work <каталог круга из вывода подготовки>
Ответ, который сбор отклонил, передай тому же агенту с текстом отказа и собери заново.
4. Когда сбор принял все ответы, опубликуй вердикты тем же вызовом с --publish.

Если ${SessionAgent} не может запустить независимый проход, запусти круг одной командой: скрипт выберет исполнителя по порядку владельца и опубликует вердикты. Нет исполнителя - назови отказ и оставь PR в Draft.
./.harness/hooks/python.cmd .harness/kit/scripts/review/review-local.py --pr ${ChangeNumber} --reason ${LocalReasonKey} --provider ${SessionAgent} --context ${LocalContext} ${PassFlags} --execute --publish
