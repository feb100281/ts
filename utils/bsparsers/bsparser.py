# Парсер банковских выписок для TS

import numpy as np
import pandas as pd
from .xls_parser import adjust_df


# Поля выписок
FIELDS_LIST = {
    "СекцияДокумент": "doc_type",
    "Номер": "doc_numner",
    "Дата": "doc_date",
    "Сумма": "amount",
    #'ПлательщикСчет':'payer_account',
    "Плательщик": "payer",
    "ПлательщикИНН": "payer_tax_id",
    "Плательщик1": "payer1",
    #'ПлательщикРасчСчет':'payer_account',
    "ПлательщикБанк1": "payer_bank1",
    "ПлательщикБанк2": "payer_bank2",
    "ПлательщикБИК": "payer_bik",
    "ПлательщикКорсчет": "payer_corr_acount",
    #'ПолучательСчет':'reciver_account',
    "ДатаПоступило": "recieve_date",
    "Получатель": "reciver",
    "ПолучательИНН": "reciver_tax_id",
    "Получатель1": "reciver1",
    #'ПолучательРасчСчет':'reciver_account',
    "ПолучательБанк1": "reciver_bank1",
    "ПолучательБанк2": "reciver_bank2",
    "ПолучательБИК": "reciver_bik",
    "ПолучательКорсчет": "reciver_corr_acount",
    "ВидОплаты": "payment_type",
    "СтатусСоставителя": "status_pmt",
    "ПоказательОснования": "usless_field",
    "ПоказательПериода": "usless_field2",
    "ПоказательНомера": "usless_field3",
    "ДатаСписано": "date_paid",
    "КодНазПлатежа": "pmt_code",
    "НазначениеПлатежа": "temp",  # оставим legacy name что бы не заморачиваться
}

# Поля которые нам нужны

FIELDS_TO_KEEP = [
    "doc_type",
    "doc_numner",
    "doc_date",
    "date",
    "dt",
    "cr",
    "tax_id",
    "temp",
    "cp_bs_name",
    "intercompany",
    "payer_account",
    "reciver_account"
    
]


# для теста передаем

wb = "/Users/pavelustenko/Desktop/Банковские_счета/Вайлдберриз.txt"
bk = "/Users/pavelustenko/Desktop/Банковские_счета/Банк Казани.txt"
sb = "/Users/pavelustenko/Desktop/Банковские_счета/Хлынов 293.txt"
sb1 = "/Users/pavelustenko/Desktop/Банковские_счета/Хлынов 370.txt"
ab = '/Users/pavelustenko/Desktop/Банковские_счета/Выписка_40702810802430004523_01.01.2024–18.01.2026.txt'

# Очень важно брать в дальнейшем из БД
ts_inn_default = ["9719052621"]
ts_banks_accounts = [
    "40702810300000000394",
    "40702810000010018499",
    "40702810200009105293",
    "40702810000009105370",

]


# Функция декодирования выписок 1С
def bs_decode(filepath) -> str:
    """
    Args:
        file (str): путь к файлу
    """
    try:
        with open(filepath, "r", encoding="windows-1251") as f:
            lines = f.readlines()
    except UnicodeDecodeError:
        with open(filepath, "r", encoding="cp866") as f:
            lines = f.readlines()

    return lines


# Функция которая делает словарь из декодированных выписок 1С
def bs_to_dict(filepath: str) -> pd.DataFrame:
    """
    Args:
        filepath (str): путь к файлу выписок
    Returns:
        df: df для работы
    """

    doc_index = []
    init_dic_list = []

    lines = bs_decode(filepath)

    # Находим номер манковского счета
    def get_bank_account(lines) -> str:
        account_id = ""
        for line in lines:
            line = line.strip()
            if "РасчСчет" in line:
                part = line.split("=")
                account_id = part[1].strip()
                break
        return account_id
    
    def get_bb(lines) -> float:
        b_ballance = 0.00
        for line in lines:
            line = line.strip()  
            if 'НачальныйОстаток' in line:
                part = line.split('=')
                try:
                    b_ballance = float(part[1].strip())
                except:
                    b_ballance = 0.00
                break
        return b_ballance
    
    def get_eb(lines) -> float:
        b_ballance = 0.00
        for line in lines:
            line = line.strip()  
            if 'КонечныйОстаток' in line:
                part = line.split('=')
                try:
                    b_ballance = float(part[1].strip())
                except:
                    b_ballance = 0.00
                break
        return b_ballance
    
    def get_start_date(lines) -> str:        
        date_start = ''
        for line in lines:
            line = line.strip()  
            if 'ДатаНачала' in line:
                part = line.split('=')
                date_start = part[1].strip()
                break
        return  pd.to_datetime(date_start,errors='coerce',dayfirst=True)
    
    def get_end_date(lines) -> str:
        date_start = ''
        for line in lines:
            line = line.strip()  
            if 'ДатаКонца' in line:
                part = line.split('=')
                date_start = part[1].strip()
                break
        return  pd.to_datetime(date_start,errors='coerce',dayfirst=True)

    for index, line in enumerate(lines):
        line = line.strip()
        if "СекцияДокумент" in line:
            doc_index.append(index)

    for index in doc_index:
        entry = {}
        for i in range(500):
            line = lines[int(index) + i].strip()
            if "КонецДокумента" in line:
                break
            if line == "":
                continue
            parts = line.split("=")
            entry[parts[0]] = parts[1]
        init_dic_list.append(entry)

    from .onec import parse
    parsed = parse(lines)
    if len(parsed.sections) > 1:                       # в файле несколько счетов — основной, с платёжками
        sec = parsed.main()
        acc = sec.account
        keys = ("ПлательщикСчет", "ПлательщикРасчСчет", "ПолучательСчет", "ПолучательРасчСчет")
        rows = [e for e in init_dic_list if acc in {e.get(k) for k in keys}]
        when = lambda k: pd.to_datetime(sec.values.get(k, ""), errors="coerce", dayfirst=True)
        return (pd.DataFrame(rows), acc, when("ДатаНачала"), when("ДатаКонца"),
                sec.num("НачальныйОстаток"), sec.num("КонечныйОстаток"))
    return pd.DataFrame(init_dic_list), get_bank_account(lines), get_start_date(lines), get_end_date(lines),get_bb(lines),get_eb(lines)

def get_bs_details(filepath:str):
    if filepath.endswith('xlsx'):
       df, bank, start_date,end_date,bb,eb = adjust_df(filepath) 
    else:
        df, bank, start_date,end_date,bb,eb = bs_to_dict(filepath)
    return bank, start_date,end_date,bb,eb
    
# df = bs_to_dict('/Users/pavelustenko/Desktop/Банковские_счета/Вайлдберриз.txt')[0]
# df.to_excel('tr.xlsx')

# Здесь основная функция которая делает df для дальнейшей загрузки в базу данных
# В дальнейшем подставляем id из связанных моделей. НЕ ЗАБЫТЬ
def make_final_statemens(filepath: str, ts_inn=None, ts_banks_accounts=None):
    
    if filepath.endswith('xlsx'):
       return adjust_df(filepath)[0]
     
    init_df, account_id, start_date, end_date,bb,eb = bs_to_dict(filepath)
    
    ts_inn = ts_inn if ts_inn else ts_inn_default

    # payer_src = (
    #     "ПлательщикСчет"
    #     if "ПлательщикСчет" in init_df.columns
    #     else "ПлательщикРасчСчет"
    # )
    # reciver_src = (
    #     "ПолучательСчет"
    #     if "ПолучательСчет" in init_df.columns
    #     else "ПолучательРасчСчет"
    # )

    # init_df["payer_account"] = init_df[payer_src]
    # init_df["reciver_account"] = init_df[reciver_src]
    
    
    payer_src = None
    if "ПлательщикСчет" in init_df.columns:
        payer_src = "ПлательщикСчет"
    elif "ПлательщикРасчСчет" in init_df.columns:
        payer_src = "ПлательщикРасчСчет"

    reciver_src = None
    if "ПолучательСчет" in init_df.columns:
        reciver_src = "ПолучательСчет"
    elif "ПолучательРасчСчет" in init_df.columns:
        reciver_src = "ПолучательРасчСчет"

    init_df["payer_account"] = init_df[payer_src] if payer_src else pd.NA
    init_df["reciver_account"] = init_df[reciver_src] if reciver_src else pd.NA

    init_df = init_df.rename(columns=FIELDS_LIST)
    
    # гарантируем наличие колонок, которые могут отсутствовать в выписке
    required_cols = [
        "date_paid",
        "recieve_date",
        "payer_tax_id",
        "reciver_tax_id",
        "payer",
        "payer1",
        "reciver",
        "reciver1",
        "temp",
        "doc_date",
    ]

    for col in required_cols:
        if col not in init_df.columns:
            init_df[col] = pd.NA
            
            
            
            

    def fix_str_amount(df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df["amount"] = (
            df["amount"]
            .astype(str)
            .str.replace(",", ".", regex=False)
            .str.replace("-", ".", regex=False)
            .str.strip()
            .astype(float)
        )
        return df

    # проверяем на float
    try:
        init_df["amount"] = init_df["amount"].astype(float)
    except (ValueError, TypeError):
        init_df = fix_str_amount(init_df)

    df = init_df.copy(deep=True)

    # делаем dt / cr
    df["dt"] = np.where(df.payer_account != account_id, df.amount, 0.0)
    df["cr"] = np.where(df.payer_account == account_id, df.amount, 0.0)

    # # Конвертируем даты
    # df["date"] = np.where(df["date_paid"].isna(), df.recieve_date, df.date_paid)

    # s = df["date"]

    # # если строки/объекты — чистим пробелы и превращаем пустые в NA
    # s = s.astype("string").str.replace("\xa0", " ", regex=False).str.strip()
    # s = s.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})

    # df["date"] = s.combine_first(df["doc_date"].astype("string"))
    # df.date = pd.to_datetime(df.date, errors="coerce", dayfirst=True)
    
    
    # Конвертируем даты
    df["date"] = df["date_paid"].combine_first(df["recieve_date"])

    s = df["date"].astype("string").str.replace("\xa0", " ", regex=False).str.strip()
    s = s.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})

    doc_date_s = df["doc_date"].astype("string").str.replace("\xa0", " ", regex=False).str.strip()
    doc_date_s = doc_date_s.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})

    df["date"] = s.combine_first(doc_date_s)
    df["date"] = pd.to_datetime(df["date"], errors="coerce", dayfirst=True)

    # ИНН Контрагента проставляем
    df["tax_id"] = np.where(df.dt == 0, df.reciver_tax_id, df.payer_tax_id)

    # Выделям intercompany trasactions
    df["intercompany"] = np.where(df["tax_id"].isin(ts_inn), True, False)
    
    
    
    from .intercompany_rules import (
    INTERCOMPANY_EXCLUDE,
    INTERCOMPANY_INCLUDE,
    apply_intercompany_overrides,
        )

    df = apply_intercompany_overrides(
        df,
        exclude=INTERCOMPANY_EXCLUDE,
        include=INTERCOMPANY_INCLUDE,
    )
    


    # Выделяем контрагента по выписки
    # if 'reciver1' in df.columns:
    #     df["cp_bs_name"] = np.where(df.dt == 0, df.reciver1, df.payer1)
    # if 'reciver' in df.columns:
    #     df["cp_bs_name"] = np.where(df.dt == 0, df.reciver, df.payer)
    
    if "reciver" in df.columns and "payer" in df.columns:
        df["cp_bs_name"] = np.where(df["dt"] == 0, df["reciver"], df["payer"])
    elif "reciver1" in df.columns and "payer1" in df.columns:
        df["cp_bs_name"] = np.where(df["dt"] == 0, df["reciver1"], df["payer1"])
    else:
        df["cp_bs_name"] = pd.NA
    
    
    s = df["temp"].fillna("").str.lower()
    
    
    
        

    return df[FIELDS_TO_KEEP]

