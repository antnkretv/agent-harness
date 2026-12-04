# merge

Используй объявленную запись `processes.merge.steps` и её `handoff`. Auto-merge без прямой
просьбы не включай. Сообщение коммита слияния собери командой `render commit/message --change <PR>`
([тексты агента]({{harness.docs}}/templates.md#тексты-агента)) и передай при мерже, как требует [`.harness/kit/CONTRIBUTING.md` §3](../../../CONTRIBUTING.md#3-pull-requests): номер
запроса в коммите слияния нужен релизу; там же способ мержа. Принятые правки после апрува команда перечислит в теле сама.
