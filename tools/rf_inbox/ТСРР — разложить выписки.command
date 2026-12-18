#!/bin/bash
# Кнопка: раскладка выписок ТРЕНДСЕТТЕР РИТЕЙЛ РУС по папкам (банк / счёт / год / месяц).
clear
TS="$HOME/Documents/Projects/ts"
PY="$TS/venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"
ROOT="$(cd "$(dirname "$0")" && pwd)"            # папка, где лежит кнопка
"$PY" "$TS/tools/rf_inbox/rf_sort.py" --root "$ROOT"
echo
read -n 1 -s -r -p "Готово. Нажмите любую клавишу, чтобы закрыть окно."
echo
