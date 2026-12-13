#!/bin/bash
# Кнопка: скачать свежие копии сервера dvprojects (ts, f7, server) в «Документы/Backup».
clear
DEST="$HOME/Documents/Backup"
mkdir -p "$DEST"
rsync -avP daria@82.202.197.94:~/backups/ "$DEST/"
echo
du -sh "$DEST"/* 2>/dev/null
echo
read -n 1 -s -r -p "Готово. Нажмите любую клавишу, чтобы закрыть окно."
echo
