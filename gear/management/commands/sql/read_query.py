# gear/management/commands/sql/read_query.py
from pathlib import Path

SQL_DIR = Path(__file__).resolve().parent


def read_sql(name: str) -> str:
    """Текст запроса; строка «-- @include <файл>» заменяется текстом файла из sql/."""
    out = []
    for line in (SQL_DIR / name).read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("-- @include "):
            out.append(read_sql(s[len("-- @include "):].strip()))
        else:
            out.append(line)
    return "\n".join(out)


def ensure_pl_src(con) -> bool:
    """Временное представление pl_src: pl_for_csv + зарплата по начислению.

    Расчётные ведомости в базе (payroll_pl_all) — все компании; РФ за месяцы, которых в базе нет, —
    из ЗУП (data/zup/*.parquet, переходный период). За месяц компании с ведомостью
    оплата труда 550100 из банка заменяется начислением; без ведомости — кассовый метод.
    Возвращает True, если данные ЗУП подключены.
    """
    from django.conf import settings
    zup = Path(settings.BASE_DIR) / "data" / "zup"
    from . import scope as _scope
    key = getattr(con, "scope", None)
    with_ru = _scope.has_ru(key or _scope.DEFAULT)
    with_zup = bool(with_ru and list(zup.glob("payroll*.parquet")) and list(zup.glob("contributions*.parquet")))
    with_pay = True                                # ведомости из базы; компании — как в pl_for_csv

    def build(zup_on: bool):
        sql = read_sql("pl_src.txt")
        if zup_on:
            sql = (sql.replace("{payroll}", str(zup / "payroll*.parquet").replace("'", "''"))
                      .replace("{contrib}", str(zup / "contributions*.parquet").replace("'", "''")))
        sql = _section(sql, "ZUP", zup_on)
        sql = _section(sql, "PAY", with_pay)
        con.execute(sql)

    try:
        build(with_zup)
        return with_zup
    except Exception as e:
        print(f"[pl_src] начисление не подключено, кассовый метод: {type(e).__name__}: {e}", flush=True)
    try:
        build(False)
    except Exception as e:
        print(f"[pl_src] ведомости не подключены: {type(e).__name__}: {e}", flush=True)
        con.execute("CREATE OR REPLACE TEMP VIEW pl_src AS SELECT * FROM pg.public.pl_for_csv")
    return False


def _section(sql: str, tag: str, keep: bool) -> str:
    """Блоки между «-- <tag>{» и «-- }<tag>» оставляются или вырезаются."""
    import re
    pat = re.compile(rf"--\s*{tag}\{{\n(.*?)--\s*\}}{tag}\n", re.S)
    return pat.sub(lambda m: m.group(1) if keep else "", sql)


base = read_sql("base.txt")
base_stocks = read_sql("base_stocks.txt")
wb_costs = read_sql("wb_costs.txt")
dayly_sales_agg = read_sql("dayly_sales_agg.txt")
margin = read_sql("margin.txt")
opex = read_sql("opex.txt")
cf = read_sql("cf.txt")
treasury = read_sql("treasury.txt")
deposits = read_sql("deposits.txt")
pl_notes = read_sql("pl_notes.txt")
wb_payouts = read_sql("wb_payouts.txt")

