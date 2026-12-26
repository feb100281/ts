#!/bin/bash
# Ежедневное обновление: продажи WB, витрины, остатки, перезапуск сайта.
#   daily_update.sh                     — продажи за последние 3 дня (по вчера, МСК)
#   daily_update.sh 2026-12-17 2026-12-19 — продажи за указанные даты
# Запуск от root (таймер ts-daily.timer или sudo); команды Django — от владельца проекта.
set -uo pipefail

OWNER="${OWNER:-daria}"
TS="${TS:-/home/$OWNER/ts}"
LOG="$TS/logs/daily_update.log"
FROM="${1:-$(TZ=Europe/Moscow date -d '3 days ago' +%F)}"
TO="${2:-$(TZ=Europe/Moscow date -d 'yesterday' +%F)}"
mkdir -p "$TS/logs" && chown "$OWNER:$OWNER" "$TS/logs"
exec > >(tee -a "$LOG") 2>&1

echo "=== $(TZ=Europe/Moscow date '+%F %T') МСК: обновление, продажи $FROM — $TO"
failed=()
step() {                                   # шаг от владельца проекта; ошибка не останавливает остальные
    echo "--- $*"
    if ! runuser -u "$OWNER" -- bash -c "cd '$TS' && source .venv/bin/activate && python manage.py $*"; then
        echo "!!! ошибка: $*"
        failed+=("$*")
    fi
}

step load_currency_rates --from "$(TZ=Europe/Moscow date -d '5 days ago' +%F)" --to "$(TZ=Europe/Moscow date -d 'tomorrow' +%F)"
step fin_report_range "$FROM" "$TO" --overwrite
step duck_etl --update
step stocks_etl
step fbs_stocks_etl
step fbs_orders_etl
step fbs_dicts_etl
step inventories

echo "--- перезапуск сайта"
systemctl restart gunicorn-ts && echo "gunicorn-ts перезапущен" || failed+=("restart gunicorn-ts")

if [ ${#failed[@]} -eq 0 ]; then
    echo "=== готово без ошибок $(TZ=Europe/Moscow date '+%T')"
else
    echo "=== готово, ошибки: ${failed[*]}"
    exit 1
fi
