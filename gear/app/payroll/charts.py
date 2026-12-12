# gear/app/payroll/charts.py
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from ..retail_sales.charts import _base, empty  # noqa: F401
from .config import COLORS, MONTHS_RU


def _m(t) -> str:
    return f"{MONTHS_RU[t.month - 1]} {t:%y}"


def months(m: pd.DataFrame, cur: str) -> go.Figure:
    if m.empty:
        return empty()
    x = [_m(t) for t in m["period"]]
    fig = go.Figure()
    fig.add_bar(x=x, y=m["net"], name="На руки", marker_color=COLORS["accent"],
                hovertemplate="На руки: %{y:,.0f} " + cur + "<extra></extra>")
    fig.add_bar(x=x, y=m["taxes"], name="Налоги и взносы", marker_color=COLORS["amber"], opacity=.85,
                customdata=m["fot"],
                text=[f"{v / 1e6:.1f} млн".replace(".", ",") if v >= 1e6 else f"{v / 1e3:.0f} тыс" for v in m["fot"]],
                textposition="outside", textfont={"size": 10, "color": COLORS["muted"]}, cliponaxis=False,
                hovertemplate=("Налоги и взносы: %{y:,.0f} " + cur
                               + "<br><b>ФОТ: %{customdata:,.0f} " + cur + "</b><extra></extra>"))
    fig.add_scatter(x=x, y=m["people"], name="Сотрудников", yaxis="y2", mode="lines+markers",
                    line={"color": COLORS["blue"], "width": 2}, marker={"size": 7},
                    hovertemplate="Сотрудников: %{y}<extra></extra>")
    _base(fig)
    fig.update_layout(barmode="stack", bargap=0.35,
                      yaxis2={"overlaying": "y", "side": "right", "showgrid": False, "rangemode": "tozero",
                              "tickfont": {"color": COLORS["blue"]}})
    return fig


def avg_salary(m: pd.DataFrame, cur: str) -> go.Figure:
    if m.empty:
        return empty()
    x = [_m(t) for t in m["period"]]
    fig = go.Figure()
    fig.add_scatter(x=x, y=m["avg"], name="Средняя начисленная", mode="lines+markers+text",
                    line={"color": COLORS["accent"], "width": 2.4}, marker={"size": 7},
                    text=[f"{v / 1e3:.0f}k" for v in m["avg"].fillna(0)], textposition="top center",
                    textfont={"size": 10, "color": COLORS["muted"]},
                    hovertemplate="Средняя: %{y:,.0f} " + cur + "<extra></extra>")
    _base(fig, legend=False)
    return fig


def structure(g: pd.DataFrame, cur: str) -> go.Figure:
    """Состав начислений за период."""
    parts = [("base", "Оклад"), ("hourly", "Почасовая и надбавки"), ("other", "Прочие доплаты"),
             ("vacation", "Отпускные"), ("sick", "Больничные"), ("final", "Окончательный расчёт")]
    vals = [(lbl, g[c].sum()) for c, lbl in parts if c in g and g[c].sum()]
    if not vals:
        return empty()
    vals.sort(key=lambda t: t[1])
    tot = sum(v for _, v in vals)
    fig = go.Figure(go.Bar(
        y=[l for l, _ in vals], x=[v for _, v in vals], orientation="h", marker_color=COLORS["accent_2"],
        text=[f"{v / tot * 100:.0f}%" for _, v in vals], textposition="outside",
        textfont={"size": 11, "color": COLORS["muted"]}, cliponaxis=False,
        hovertemplate="%{y}: %{x:,.0f} " + cur + "<extra></extra>"))
    _base(fig, legend=False)
    fig.update_layout(hovermode="closest", margin={"l": 8, "r": 40, "t": 8, "b": 8})
    fig.update_xaxes(showgrid=True, gridcolor=COLORS["grid"], tickformat=",.0f")
    return fig


def departments(x: pd.DataFrame, cur: str) -> go.Figure:
    if x.empty:
        return empty()
    g = x.groupby(["period", "department"])["fot"].sum().reset_index()
    fig = go.Figure()
    palette = [COLORS["accent"], COLORS["blue"], COLORS["amber"], COLORS["cost"], COLORS["accent_2"]]
    for i, (dep, d) in enumerate(g.groupby("department")):
        fig.add_bar(x=[_m(t) for t in d["period"]], y=d["fot"], name=f"Подразделение {dep or '—'}",
                    marker_color=palette[i % len(palette)],
                    hovertemplate=f"{dep or '—'}: " + "%{y:,.0f} " + cur + "<extra></extra>")
    _base(fig)
    fig.update_layout(barmode="stack", bargap=0.35)
    return fig
