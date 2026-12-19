#!/bin/bash
# Кнопка: на сервере — продажи WB, витрины, остатки, перезапуск сайта (то же, что ночью в 03:00 МСК).
clear
echo "Даты продаж. Enter — последние 3 дня по вчера."
read -r -p "С (ГГГГ-ММ-ДД): " FROM
[ -n "$FROM" ] && read -r -p "По (ГГГГ-ММ-ДД): " TO
echo
echo "Сервер спросит пароль дважды: вход и sudo."
ssh -t daria@82.202.197.94 "sudo bash ~/ts/tools/daily/daily_update.sh $FROM ${TO:-$FROM}"
echo
read -n 1 -s -r -p "Готово. Нажмите любую клавишу, чтобы закрыть окно."
echo
