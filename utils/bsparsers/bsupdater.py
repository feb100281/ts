from django.db.models import Q
# Скрипты для апдейта выписок

from django.conf import settings
from django.db import connection
import locale

locale.setlocale(locale.LC_TIME, "ru_RU.UTF-8")
import pandas as pd
import numpy as np
import re

from .bsparser import make_final_statemens, get_bs_details
from treasury.models import CfData, ContractsRexex
from corporate.models import Owners, BankAccount
from contracts.models import Contracts


# Грузим паттерны для выделения ставки НДС
from .vat_patterns import NO_VAT, VAT_RATE

from counterparties.models import Counterparty


# --------------------------
# Это последняя функция которая вставляет данные в модель CfData
# --------------------------


def upsert_cf_data(df: pd.DataFrame) -> str:

    df = df.where(df.notna(), None)

    sql = """
        INSERT INTO treasury_cfdata (
            bs_id, doc_type, doc_numner, doc_date, date,
            dt, cr, tax_id, temp, cp_bs_name, intercompany,
            payer_account, reciver_account, vat_rate,
            cp_id, cp_final_id, owner_id, contract_id, cfitem_id, ba_id
        )
        VALUES (
            %(bs_id)s, %(doc_type)s, %(doc_numner)s, %(doc_date)s, %(date)s,
            %(dt)s, %(cr)s, %(tax_id)s, %(temp)s, %(cp_bs_name)s, %(intercompany)s,
            %(payer_account)s, %(reciver_account)s, %(vat_rate)s,
            %(cp_id)s, %(cp_final_id)s, %(owner_id)s, %(contract_id)s, %(cfitem_id)s, %(ba_id)s
        )
        ON CONFLICT (bs_id, doc_numner, date, dt, cr)
        DO UPDATE SET
            doc_type = EXCLUDED.doc_type,
            doc_date = EXCLUDED.doc_date,
            tax_id = EXCLUDED.tax_id,
            temp = EXCLUDED.temp,
            cp_bs_name = EXCLUDED.cp_bs_name,
            intercompany = EXCLUDED.intercompany,
            payer_account = EXCLUDED.payer_account,
            reciver_account = EXCLUDED.reciver_account,
            vat_rate = EXCLUDED.vat_rate,
            cp_id = EXCLUDED.cp_id,
            cp_final_id = EXCLUDED.cp_final_id,
            owner_id = EXCLUDED.owner_id,
            contract_id = EXCLUDED.contract_id,
            cfitem_id = EXCLUDED.cfitem_id,
            ba_id = EXCLUDED.ba_id
    """

    rows = df.to_dict(orient="records")

    with connection.cursor() as cursor:
        cursor.executemany(sql, rows)

    return f"Загружено {len(df)} операций"


# --------------------------
# Тут магия и геморой начинается ниже функции для авторазностки выписок
# --------------------------


# Находим ставку НДС !!!! НУЖНО ДОДЕЛАТЬ ЭТО ГЕМОР через SQL тоже никак 
def find_vat_rate(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    s = df["temp"].fillna("").str.lower()

    # Выделяем ставку НДС
    df["vat_rate"] = None

    # без НДС → 0
    mask_no_vat = s.str.contains(NO_VAT, regex=True, flags=re.VERBOSE)
    df.loc[mask_no_vat, "vat_rate"] = 0

    # НДС со ставкой → число
    rates = s.str.extract(VAT_RATE, flags=re.VERBOSE)[0]
    mask_rate = rates.notna()
    df.loc[mask_rate, "vat_rate"] = rates[mask_rate].astype(int)

    return df

def find_contracts(bs_id):
    q = """
    -- 1. Сбрасываем договоры только для нужного bs_id
    UPDATE treasury_cfdata
    SET contract_id = NULL
    WHERE bs_id = %(bs_id)s;

    -- 2. Подбираем договоры только для нужного bs_id
    WITH contract_patterns AS (
        SELECT c.id AS contract_id, c.regex AS pattern, c.owner_id
        FROM contracts_contracts c
        JOIN corporate_owners o ON o.id = c.owner_id
        WHERE c.regex IS NOT NULL AND c.regex <> ''
          AND coalesce(o.country, 'RU') = 'RU'          -- договоры зарубежных компаний к выпискам РФ не подбираются
    ),
    matched AS (
        SELECT DISTINCT ON (d.id)
            d.id AS cf_id,
            cp.contract_id
        FROM treasury_cfdata d
        JOIN contract_patterns cp
          ON d.temp IS NOT NULL
         AND cp.owner_id = d.owner_id                  -- только договоры компании этой выписки
         AND d.temp ~* cp.pattern
        WHERE d.bs_id = %(bs_id)s
        ORDER BY d.id, length(cp.pattern) DESC, cp.contract_id ASC
    )
    UPDATE treasury_cfdata d
    SET contract_id = m.contract_id
    FROM matched m
    WHERE d.id = m.cf_id
      AND d.bs_id = %(bs_id)s
    RETURNING d.id;
    """
    
    q_count = """
    SELECT COUNT(*)
    FROM treasury_cfdata
    WHERE bs_id = %(bs_id)s
      AND contract_id IS NOT NULL;
    """

    with connection.cursor() as cursor:
        cursor.execute(q, {"bs_id": bs_id})
        cursor.execute(q_count, {"bs_id": bs_id})
        assigned_count = cursor.fetchone()[0]

    return assigned_count

# Ищем договор по exceptions и ИНН
def contracts_exceptions_cp(bs_id):
    q = """
        UPDATE treasury_cfdata
        SET contract_id = %(contract_id)s
        WHERE bs_id = %(bs_id)s
          AND cp_id = %(cp_id)s
          AND owner_id = %(owner_id)s
          AND temp IS NOT NULL
          AND temp ~* %(pattern)s
          AND contract_id IS NULL
    """

    total = 0

    qs = ContractsRexex.objects.filter(Q(contract__owner__country="RU") | Q(contract__owner__country__isnull=True)
                                       | Q(contract__owner__country="")).values("cp_id", "regex", "contract_id",
                                                                             "contract__owner_id")

    with connection.cursor() as cursor:
        for row in qs:
            cursor.execute(q, {
                "bs_id": bs_id,
                "cp_id": row["cp_id"],
                "pattern": row["regex"],
                "contract_id": row["contract_id"],
                "owner_id": row["contract__owner_id"],
            })
            total += cursor.rowcount

    return total

# Теперь обновляем конечных контрагентов по договорам
# ЛЮТЕЙШЕЕ НАРУШЕНИЕ ВСЕХ МЫСЛИМЫХ НФ НО БЛИН ТУТ НЕЧЕГО НЕ ПОДЕЛАЕШЬ
def find_cp_final(bs_id):
    q = """
    UPDATE treasury_cfdata d
    SET cp_final_id = c.cp_id
    FROM contracts_contracts c
    WHERE d.contract_id = c.id
     AND d.bs_id = %(bs_id)s;
    
    """
    with connection.cursor() as cursor:
        cursor.execute(q, {"bs_id": bs_id})
    
    return "Обновили финальных контрагентов"


def find_cfitem(bs_id):
    q = """
    with def_cf as (
    SELECT
    d.id,
    d.temp,
    d.dt,
    d.cr,
    CASE WHEN d.dt = 0 then t.defaultcfcr_id else t.defaultcfdt_id end as cf_id
    from treasury_cfdata as d
    join contracts_cfitemauto as t on 
    d.contract_id = t.contract_id AND d.temp ~* t.regex
    )

    UPDATE treasury_cfdata d
    SET cfitem_id = c.cf_id
    FROM def_cf c
    WHERE d.id = c.id
    and d.bs_id = %(bs_id)s;
    """
    q_count = """
    SELECT COUNT(*)
    FROM treasury_cfdata
    WHERE bs_id = %(bs_id)s
      AND cfitem_id IS NOT NULL;
    """
    
    with connection.cursor() as cursor:
        cursor.execute(q, {"bs_id": bs_id})
        cursor.execute(q_count, {"bs_id": bs_id})
        assigned_count = cursor.fetchone()[0]

    return assigned_count

def owner_id_to_null(bs_id,owner_tax_id):
    q = """
    UPDATE treasury_cfdata t
    SET 
        cp_id = NULL,
        intercompany = FALSE
    WHERE t.bs_id = %(bs_id)s and t.tax_id = %(owner_tax_id)s
      AND NOT (
          t.payer_account IN (SELECT account FROM corporate_bankaccount)
          AND
          t.reciver_account IN (SELECT account FROM corporate_bankaccount)
      );
    """
    with connection.cursor() as cursor:
        cursor.execute(q, {"bs_id": bs_id,"owner_tax_id":owner_tax_id})
    
    


# --------------------------
# Это основныя функция которая вызывается по кнопке migrate из админки и готовит df для записи в CfData
# --------------------------

def delete_cfdata(start_date,end_date,ba_id):
    q = """
    DELETE FROM public.treasury_cfdata
    where date between %(start_date)s and %(end_date)s and ba_id = %(ba_id)s    
    """
    with connection.cursor() as cursor:
        cursor.execute(q, {"start_date": start_date,"end_date":end_date,'ba_id':ba_id})


def update_cf_data(filename:str, bs_id):

    bank, start_date, end_date, bb, eb = get_bs_details(filepath=filename)
    account_number = bank    

    from treasury.models import BankStatements, CfData
    from treasury.rf_accounts import ensure_account
    notifications = []
    ba0 = ensure_account(filename, account_number, log=notifications.append)    # счёта нет — завести по выписке
    if account_number and ba0 is None:
        return "Выписка не загружена: " + "; ".join(notifications or [f"счёт {account_number} не найден"])
    # шапка выписки — по файлу (счёт, компания, период, остатки): могла быть сохранена до того, как счёт завели
    BankStatements.objects.filter(pk=bs_id).update(ba=ba0, owner_id=ba0.corporate_id if ba0 else None,
                                                   start=start_date, finish=end_date, bb=bb, eb=eb)
    CfData.objects.filter(bs_id=bs_id).delete()          # строки этой выписки загружаются заново

    if not filename.lower().endswith("xlsx"):          # выписка 1С без платёжек — загружать нечего
        from treasury.rf_accounts import _docs
        if not _docs(filename)[0]:
            ba = BankAccount.objects.filter(account=account_number).first()
            if ba:
                delete_cfdata(start_date, end_date, ba.id)
            return "Операций в выписке нет — остатки сохранены"

    # внутригрупповая — только операция со своим же ИНН (перевод между счетами одной компании);
    # переводы между компаниями группы галочку не получают — разносятся статьёй
    own_inn = [ba0.corporate.inn] if ba0 and ba0.corporate.inn else None
    df = make_final_statemens(filename, ts_inn=own_inn)

    company_name = "не найдено"
    bank_name = "не найдено"

    if account_number:
        ba = (
            BankAccount.objects.select_related("corporate", "bank")
            .filter(account=account_number)
            .first()
        )
        if ba:
            company_name = ba.corporate.name
            bank_name = ba.bank.name if ba.bank else "—"
            ba_id = ba.id
            owner_id = ba.corporate_id
            owner_inn = ba.corporate.inn  
    
    delete_cfdata(start_date,end_date,ba_id)

    df['vat_rate'] = None

    df["bs_id"] = int(bs_id)
    df["ba_id"] = int(ba_id)
    df["owner_id"] = int(owner_id)
    df['contract_id'] = None

    if filename.endswith('xlsx'):
       name_map = dict(Counterparty.objects.values_list("name","tax_id")) 
       df['tax_id'] = df['cp_bs_name'].map(name_map)
    
    
    # Мапим cp по ИНН
    cp_map = dict(Counterparty.objects.values_list("tax_id", "id"))
    df["cp_id"] = df["tax_id"].map(cp_map).astype("Int64")
    df["cp_id"] = df["cp_id"].where(df["cp_id"].notna(), None)

    df["cp_final_id"] = None
    df["cfitem_id"] = None

    notifications.append(
        f"Компания: {company_name}; {bank_name} Расчетный счет № ...{account_number[-4:]} "
    )
    notifications.append(f"Период выписки с {start_date.strftime("%d.%m.%Y")} по {end_date.strftime("%d.%m.%Y")}")
    notifications.append(f"Исх остаток {bb:,.2f} рублей; остаток {eb:,.2f}")
    notifications.append(
        f"Обороты по dt {df.dt.sum():,.2f}; Обороты по cr {df.cr.sum():,.2f}"
    )
    
    total_count = len(df.index)
    notifications.append(f"Количество операций по выписке: {len(df.index)}")
    notifications.append(upsert_cf_data(df))
    owner_id_to_null(bs_id,owner_inn)
    
    contracts_count = find_contracts(bs_id)
    exceptions_count = contracts_exceptions_cp(bs_id)
    tot_contracts = contracts_count + exceptions_count
    
    notifications.append(f"назначены договора на {contracts_count} строк")
    notifications.append(f"назначены исключения на {exceptions_count} строк")
    notifications.append(f"📌 Всего назначено договоров на {tot_contracts} строк из {total_count}")
    
    notifications.append(find_cp_final(bs_id))
    
    cfitems_count = find_cfitem(bs_id)
    notifications.append(f"Добавлено {cfitems_count} строк со статьями затрат")

    login_text = "<br>".join(notifications)

    return login_text
