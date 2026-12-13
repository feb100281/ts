#!/bin/bash
# Еженедельная копия сервера: базы, .env, загруженные файлы, файлы вне git, настройки.
# Запускается таймером ts-backup.timer от root. Хранит последние KEEP копий.
set -uo pipefail

HOME_DIR="${HOME_DIR:-/home/daria}"
OWNER="${OWNER:-daria}"
KEEP="${KEEP:-4}"
DEST_ROOT="$HOME_DIR/backups"
DEST="$DEST_ROOT/$(date +%F)"
LOG="$DEST/backup.log"

mkdir -p "$DEST"
exec > >(tee -a "$LOG") 2>&1
echo "== $(date '+%F %T') копия в $DEST"

# --- базы PostgreSQL (сырые выгрузки WB — без данных, их можно выкачать заново)
sudo -u postgres pg_dumpall --globals-only > "$DEST/pg_globals.sql" || echo "!! pg_globals"
for db in $(sudo -u postgres psql -Atc "SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres'"); do
    echo "-- база $db"
    sudo -u postgres pg_dump -Fc -d "$db" --exclude-table-data='wb_raw.*' -f "/tmp/${db}.dump" \
        && mv "/tmp/${db}.dump" "$DEST/${db}.dump" || echo "!! база $db не сохранена"
done

# --- проект ts: секреты, загруженные файлы, мелкие данные, файлы вне git
cd "$HOME_DIR/ts" && {
    tar czf "$DEST/ts_files.tgz" --ignore-failed-read -C "$HOME_DIR" ts/.env ts/media ts/data/zup ts/data/lots ts/logs
    git ls-files --others --exclude-standard -z | tar czf "$DEST/ts_untracked.tgz" --null -T -
    git status --short > "$DEST/ts_git_status.txt"; git diff > "$DEST/ts_git_uncommitted.diff"
}

# --- другие проекты в домашней папке (без виртуальных окружений и кэшей)
for p in f7 dataroom; do
    [ -d "$HOME_DIR/$p" ] && tar czf "$DEST/${p}.tgz" -C "$HOME_DIR" \
        --exclude='.venv' --exclude='venv' --exclude='node_modules' --exclude='__pycache__' --exclude='.cache' "$p"
done
tar czf "$DEST/home_extra.tgz" --ignore-failed-read -C "$HOME_DIR" wb_cron.txt wb_units.txt wb_timers.txt wb_jobs.tgz 2>/dev/null

# --- настройки сервера
tar czf "$DEST/server_conf.tgz" --ignore-failed-read /etc/systemd/system /usr/local/etc/xray /etc/nginx 2>/dev/null
crontab -u "$OWNER" -l > "$DEST/crontab.txt" 2>/dev/null || true

chown -R "$OWNER:$OWNER" "$DEST"
chmod -R go-rwx "$DEST"
du -sh "$DEST"

# --- старые копии: оставляем последние KEEP
ls -1d "$DEST_ROOT"/20??-??-?? 2>/dev/null | sort | head -n -"$KEEP" | while read -r old; do
    mkdir -p "$DEST_ROOT/_old" && mv "$old" "$DEST_ROOT/_old/" && echo "-- старая копия перенесена: $old"
done
rm -rf "$DEST_ROOT/_old"
echo "== готово $(date '+%F %T')"
