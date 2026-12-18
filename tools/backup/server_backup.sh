#!/bin/bash
# Еженедельная копия сервера dvprojects по проектам:
#   ~/backups/ts/ДАТА      — база ts, .env, загруженные файлы, файлы вне git
#   ~/backups/f7/ДАТА      — папка f7 и базы с «f7» в имени
#   ~/backups/server/ДАТА  — настройки сервера, прочие базы, служебные файлы
# Запускается таймером ts-backup.timer от root. Хранит последние KEEP копий каждого проекта.
set -uo pipefail

HOME_DIR="${HOME_DIR:-/home/daria}"
OWNER="${OWNER:-daria}"
KEEP="${KEEP:-4}"
ROOT="$HOME_DIR/backups"
DAY="$(date +%F)"
TS="$ROOT/ts/$DAY"; F7="$ROOT/f7/$DAY"; SRV="$ROOT/server/$DAY"
mkdir -p "$TS" "$F7" "$SRV"
exec > >(tee -a "$SRV/backup.log") 2>&1
echo "== $(date '+%F %T') копия сервера"

TS_DB="$(grep -E '^DB_NAME=' "$HOME_DIR/ts/.env" | head -1 | cut -d= -f2- | tr -d '\"'"'"' ')"

dump() {                                     # база → файл; сырые выгрузки WB без данных
    sudo -u postgres pg_dump -Fc -d "$1" --exclude-table-data='wb_raw.*' -f "/tmp/$1.dump" \
        && mv "/tmp/$1.dump" "$2/$1.dump" && echo "-- база $1 → $2" || echo "!! база $1 не сохранена"
}

# --- базы PostgreSQL
sudo -u postgres pg_dumpall --globals-only > "$SRV/pg_globals.sql" || echo "!! роли и права"
for db in $(sudo -u postgres psql -Atc "SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres'"); do
    if [ "$db" = "$TS_DB" ]; then dump "$db" "$TS"
    elif [[ "$db" == *f7* ]]; then dump "$db" "$F7"
    else dump "$db" "$SRV"; fi
done

# --- ts: секреты, загруженные файлы, мелкие данные, файлы вне git
G="sudo -u $OWNER git -C $HOME_DIR/ts"           # git — от владельца репозитория, не от root
cd "$HOME_DIR/ts" && {
    tar czf "$TS/ts_files.tgz" --ignore-failed-read -C "$HOME_DIR" ts/.env ts/media ts/data/zup ts/data/lots ts/logs
    $G ls-files --others --exclude-standard -z | tar czf "$TS/ts_untracked.tgz" --null -T -
    $G status --short > "$TS/git_status.txt"; $G diff > "$TS/git_uncommitted.diff"
}

# --- f7 (без виртуальных окружений и кэшей)
[ -d "$HOME_DIR/f7" ] && tar czf "$F7/f7.tgz" -C "$HOME_DIR" \
    --exclude='.venv' --exclude='venv' --exclude='node_modules' --exclude='__pycache__' --exclude='.cache' f7

# --- сервер: настройки, расписания, служебные файлы
tar czf "$SRV/server_conf.tgz" --ignore-failed-read /etc/systemd/system /usr/local/etc/xray /etc/nginx \
    /etc/cron.d /usr/local/bin 2>/dev/null
crontab -u "$OWNER" -l > "$SRV/crontab.txt" 2>/dev/null || true
crontab -u root -l > "$SRV/crontab_root.txt" 2>/dev/null || true
# скрипты вне ~/ts (например, /opt/wb_jobs — задание wb-balance), без виртуальных окружений
[ -d /opt ] && tar czf "$SRV/opt.tgz" --ignore-failed-read --exclude='venv' --exclude='.venv' \
    --exclude='__pycache__' --exclude='node_modules' -C / opt 2>/dev/null
tar czf "$SRV/home_extra.tgz" --ignore-failed-read -C "$HOME_DIR" wb_cron.txt wb_units.txt wb_timers.txt wb_jobs.tgz dataroom 2>/dev/null

chown -R "$OWNER:$OWNER" "$ROOT"
chmod -R go-rwx "$ROOT"
du -sh "$TS" "$F7" "$SRV"

# --- старые копии: в каждом проекте оставляем последние KEEP
for p in ts f7 server; do
    ls -1d "$ROOT/$p"/20??-??-?? 2>/dev/null | sort | head -n -"$KEEP" | while read -r old; do
        rm -rf "$old" && echo "-- удалена старая копия: $old"
    done
done
echo "== готово $(date '+%F %T')"
