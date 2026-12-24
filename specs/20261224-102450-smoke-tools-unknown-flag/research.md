# Research: отказ smoke-tools на неизвестном флаге

## Текст отказа

- **Decision**: сообщение пишет сам скрипт.
- **Rationale**: ему нужны ошибочный аргумент и допустимые значения. Соседний `.claude/hooks/session-start.sh`
  тоже держит свое сообщение в строке кода.
- **Alternatives considered**: `reject_arg` из `payload/.harness/utils/provisioning/lib/shell-common.sh` не
  называет допустимых значений, а менять его ради одного скрипта значит менять поставку проектам.

## Код завершения

- **Decision**: 2.
- **Rationale**: тот же код дает `usage_die` в скриптах установки комплекта.
- **Alternatives considered**: 1 - не отличает ошибку вызова от сбоя установки.
