"""Environment variables the core gives to its child processes."""

# Разделы, на которые ссылается вид тестирования в схеме конфига: env и agent.tools.
ENVIRONMENTS = "environments"
TOOLS = "tools"

# Ветка разработки, от которой считается дифф.
BASE = "git.base"

# Настройка модуля с каталогом приложения: в нем идет гейт, чья команда взята из настройки расширения.
DIR = "dir"

# От чьего имени свое расширение с кодом зовет ah call.
CALLER_ENV = "AH_EXTENSION"

# Сколько секунд вложенный ah ждет свою команду при отмене.
GRACE_ENV = "AH_GRACE"
