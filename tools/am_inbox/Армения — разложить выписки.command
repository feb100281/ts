#!/bin/bash
# Кнопка: раскладка выписок банков Армении по папкам (без загрузки на сервер).
clear
ROOT="$(cd "$(dirname "$0")" && pwd)"
TS="$HOME/Documents/Projects/ts"
PY="$TS/venv/bin/python"
[ -x "$PY" ] || PY="$TS/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"
"$PY" "$TS/tools/am_inbox/am_sort.py" --statements "$ROOT"
echo
read -n 1 -s -r -p "Готово. Нажмите любую клавишу, чтобы закрыть окно."
echo
