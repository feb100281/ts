#!/bin/bash
# Кнопка: скачать свежие копии серверов в «Документы/Backup».
#   dvprojects → ts, f7, server;  cosmo → cosmo;  manu → manu.  Пароль спросит у каждого сервера.
clear
DEST="$HOME/Documents/Backup"
mkdir -p "$DEST/cosmo" "$DEST/manu"
echo "== dvprojects (ts, f7)";  rsync -avP daria@82.202.197.94:~/backups/ "$DEST/"
echo; echo "== cosmo";          rsync -avP daria@37.46.129.233:~/backups/cosmo/ "$DEST/cosmo/"
echo; echo "== manu";           rsync -avP daria@62.109.2.166:~/backups/manu/ "$DEST/manu/"
echo
du -sh "$DEST"/* 2>/dev/null
echo
read -n 1 -s -r -p "Готово. Нажмите любую клавишу, чтобы закрыть окно."
echo
