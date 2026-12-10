Нужен локальный круг: ${RoundReason}. Запусти его из ${WorkTree} одной командой: скрипт запустит агента ревью `agents.reviewer` манифеста и опубликует вердикты. Нет исполнителя - назови отказ и оставь PR в Draft.
./.harness/hooks/python.cmd .harness/kit/scripts/review/review-local.py --pr ${ChangeNumber} --reason ${LocalReasonKey} --context ${LocalContext} ${PassFlags} --publish
