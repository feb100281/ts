#!/bin/bash
# Еженедельная копия сервера cosmo или manu в ~/backups/<имя>/ДАТА.
# Запуск от root: proj-backup.sh cosmo | manu (таймер proj-backup@<имя>.timer).
# Хранит последние KEEP копий. Ничего на сервере не останавливает и не перезапускает.
set -uo pipefail

NAME="${1:?укажите cosmo или manu}"
HOME_DIR="${HOME_DIR:-/home/daria}"
OWNER="${OWNER:-daria}"
KEEP="${KEEP:-4}"
ROOT="$HOME_DIR/backups"
OUT="$ROOT/$NAME/$(date +%F)"
mkdir -p "$OUT"
exec > >(tee -a "$OUT/backup.log") 2>&1
echo "== $(date '+%F %T') копия $NAME"

EXC=(--exclude='venv' --exclude='.venv' --exclude='node_modules' --exclude='__pycache__' --exclude='.cache'
     --exclude='staticfiles' --exclude='*.log' --exclude='*.deb' --exclude='gunicorn.stdout')

my() {                                   # база MySQL → .sql.gz
    mysqldump --single-transaction --routines --triggers "$1" | gzip > "$OUT/$1.sql.gz" \
        && echo "-- MySQL $1" || echo "!! MySQL $1 не сохранена"
}
pg() {                                   # база PostgreSQL → .dump
    sudo -u postgres pg_dump -Fc -d "$1" -f "/tmp/$1.dump" && mv "/tmp/$1.dump" "$OUT/" \
        && echo "-- PostgreSQL $1" || echo "!! PostgreSQL $1 не сохранена"
}
proj() {                                 # папка проекта целиком (с .git и .env), без окружений и кэшей
    local d="$1"; shift
    [ -d "$HOME_DIR/$d" ] || { echo "!! нет папки $d"; return; }
    tar czf "$OUT/$d.tgz" --ignore-failed-read "${EXC[@]}" "$@" -C "$HOME_DIR" "$d" \
        && echo "-- папка $d" || echo "!! папка $d"
    [ -d "$HOME_DIR/$d/.git" ] && sudo -u "$OWNER" git -C "$HOME_DIR/$d" status -sb > "$OUT/$d.git_status.txt" 2>&1
}
conf() {                                 # настройки сервера и пользовательские службы
    tar czf "$OUT/server_conf.tgz" --ignore-failed-read /etc/systemd/system /etc/nginx /etc/letsencrypt \
        /etc/cron.d /usr/local/bin "$HOME_DIR/.config/systemd" "$@" 2>/dev/null
    crontab -u "$OWNER" -l > "$OUT/crontab.txt" 2>/dev/null || true
    crontab -u root -l > "$OUT/crontab_root.txt" 2>/dev/null || true
    echo "-- настройки"
}

case "$NAME" in
cosmo)
    my djangodb
    proj cosmo
    proj cosmodash
    proj crapp --exclude='crapp/backups'
    tar czf "$OUT/home_extra.tgz" --ignore-failed-read -C "$HOME_DIR" \
        install.sh make_restore.py log.sql cosmo-nextcloud.old 2>/dev/null
    conf -h /var/snap/nextcloud/current/nextcloud/config        # Nextcloud: только настройки, без файлов
    ;;
manu)
    my manudb
    pg django_db
    sudo -u postgres pg_dumpall --globals-only > "$OUT/pg_globals.sql" || echo "!! роли PostgreSQL"
    proj manu
    proj manu_bot
    proj manuf
    proj ppa
    conf
    ;;
*) echo "!! неизвестный сервер: $NAME"; exit 1 ;;
esac

chown -R "$OWNER:$OWNER" "$ROOT"
chmod -R go-rwx "$ROOT"
du -sh "$OUT"

ls -1d "$ROOT/$NAME"/20??-??-?? 2>/dev/null | sort | head -n -"$KEEP" | while read -r old; do
    rm -rf "$old" && echo "-- удалена старая копия: $old"
done
echo "== готово $(date '+%F %T')"
