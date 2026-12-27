# Окружения

> **Тип (Diataxis):** Практическое руководство

## Доступ к хосту Linux

Расширение `linux` дает агенту чтение хоста: состояние, журналы контейнеров и pod, снимок репозитория. Агент ходит по SSH ключом, который на хосте запускает только диспетчер чтения.

### Хост

Нужны `sshd`, `sudo`, `python3` 3.8 или новее и программы, которые диспетчер зовет: `docker`, `kubectl`. Скопируй на хост каталог [cli/](../../src/modules/environments/extensions/linux/environments_linux/cli) и открытый ключ, рядом напиши `stand.json` по образцу ниже, затем от root в этом каталоге:

```bash
DIR=/usr/local/libexec/ah-reader
ACCOUNT=ah-reader
install -d -m 0755 "$DIR"
install -m 0755 dispatcher.py entry.sh "$DIR"/
install -m 0644 messages.env "$DIR"/
install -m 0600 stand.json "$DIR"/
useradd --system --no-create-home --home-dir "/var/lib/$ACCOUNT" --shell /bin/sh "$ACCOUNT"
install -d -m 0755 "/var/lib/$ACCOUNT/.ssh"
printf 'restrict,command="%s/entry.sh" %s\n' "$DIR" "$(cat id_ed25519.pub)" > "/var/lib/$ACCOUNT/.ssh/authorized_keys"
sed -e "s|@USER@|$ACCOUNT|" -e "s|@DIR@|$DIR|" sudoers.template > "/etc/sudoers.d/$ACCOUNT"
chmod 0440 "/etc/sudoers.d/$ACCOUNT"
visudo -cf "/etc/sudoers.d/$ACCOUNT"
```

Адреса агентов постоянны - добавь в `authorized_keys` перед `restrict` поле `from="<адреса>",`. Не добавляй `ah-reader` в группу `docker`: она дает права root. Чтобы закрыть доступ, удали `/etc/sudoers.d/ah-reader`, пользователя и каталог `/usr/local/libexec/ah-reader`.

Что агенту можно читать, решает `stand.json` на хосте. Время работы, память и диски хоста открыты всегда, остальное - только с полем:

```json
{
  "units": ["docker"],
  "backups": {"directory": "/var/backups/app", "marks": ["last-success"]},
  "docker": true,
  "kubernetes": {"command": ["kubectl"], "namespaces": ["app"]},
  "repository": "/var/lib/app/repository.zip"
}
```

- `units` - юниты systemd в состоянии хоста, `backups.marks` - имена файлов отметок бэкапа в каталоге `directory`, без пути.
- `kubernetes.namespaces` - пространства имен, которые можно читать; первое берется, если агент не назвал свое.
- `repository` - снимок развернутого коммита. Деплой пишет его командой `git archive --format=zip -o repository.zip <коммит>`.

### Проект

```yaml
environments:
  prod:
    use: linux
    host: 192.0.2.10
    user: ah-reader
```

Закрытый ключ один на все окружения: переменная `AH_SSH_KEY` или запись `AH_SSH_KEY` раздела `secrets` в `~/.config/agent-harness/config.yaml`. `ah config set` читает одну строку, поэтому ключ целиком не примет. Без него `ssh` берет ключи пользователя. Ключ хоста должен быть в `known_hosts` пользователя, файл `~/.ssh/config` не читается. Доступ проверяет `ah doctor`.

Ответ длиннее 24 000 знаков агент читает частями: сервер окружения помнит последний такой ответ и до семи прежних, пока вместе они занимают не больше 128 МиБ.
