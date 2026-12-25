# gear/app/am_ops/charts.py
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from ..retail_sales import charts as rc
from ..retail_sales.charts import _base, empty  # noqa: F401
from .config import COLORS, MONTHS_RU, PAY_COLORS, PAY_LABELS

days = rc.days
heatmap = rc.heatmap


def weeks(w: pd.DataFrame, cur: str) -> go.Figure:
    return rc.weeks(w.assign(days=w.get("days", 0)), cur)


def _short(v: float) -> str:
    a = abs(v)
    if a >= 1e6:
        return f"{v / 1e6:.1f} млн".replace(".", ",")
    if a >= 1e3:
        return f"{v / 1e3:.0f} тыс"
    return f"{v:.0f}"


def top_articles(g: pd.DataFrame, cur: str, n: int = 15) -> go.Figure:
    g = g[g["rev"] > 0].head(n)
    if g.empty:
        return empty(height=460)
    g = g.iloc[::-1]
    label = [f"{a} · {str(nm)[:36]}" if nm else str(a) for a, nm in zip(g["article"], g.get("name", g["article"]))]
    fig = go.Figure(go.Bar(
        x=g["rev"], y=label, orientation="h", marker_color=COLORS["accent"],
        customdata=g[["margin", "qty", "share"]].fillna(0).values,
        text=[f"{v:.0f}%" for v in g["margin"].fillna(0)], textposition="outside",
        textfont={"size": 11, "color": COLORS["muted"]},
        hovertemplate=("<b>%{y}</b><br>Выручка: %{x:,.0f} " + cur + "<br>Маржа: %{customdata[0]:.1f}%"
                       "<br>Продано: %{customdata[1]:,.0f} шт<br>Доля: %{customdata[2]:.1f}%<extra></extra>"),
    ))
    _base(fig, height=460, legend=False)
    fig.update_layout(hovermode="closest", bargap=0.28)
    fig.update_yaxes(tickfont={"size": 11, "color": COLORS["text"]}, gridcolor="rgba(0,0,0,0)")
    fig.update_xaxes(showgrid=True, gridcolor=COLORS["grid"], tickformat=",.0f")
    return fig


def treemap(g: pd.DataFrame, dim_label: str, cur: str) -> go.Figure:
    g = g[(g["rev"] > 0)].head(40)
    if g.empty:
        return empty(height=420)
    key = g.columns[0]
    labels = [str(v) or "Не указано" for v in g[key]]
    fig = go.Figure(go.Treemap(
        labels=labels, parents=[""] * len(g), values=g["rev"], branchvalues="total",
        marker={"colors": g["margin"].fillna(0), "line": {"width": 2, "color": COLORS["white"]},
                "colorscale": [[0, "#F6E3C8"], [0.5, "#A8CFC1"], [1, "#1F4A3E"]],
                "colorbar": {"title": {"text": "Маржа, %", "font": {"size": 11}}, "thickness": 10,
                             "outlinewidth": 0, "ticksuffix": "%"}},
        customdata=g[["share", "margin", "qty"]].fillna(0).values,
        texttemplate="<b>%{label}</b><br>%{customdata[0]:.1f}% · маржа %{customdata[1]:.0f}%",
        hovertemplate=("<b>%{label}</b><br>Выручка: %{value:,.0f} " + cur + "<br>Доля: %{customdata[0]:.1f}%"
                       "<br>Маржа: %{customdata[1]:.1f}%<br>Продано: %{customdata[2]:,.0f} шт<extra></extra>"),
        textfont={"size": 12},
    ))
    _base(fig, height=420, legend=False)
    fig.update_layout(margin={"l": 2, "r": 2, "t": 2, "b": 2}, hovermode="closest")
    return fig


def share_vs_stock(g: pd.DataFrame, dim_label: str) -> go.Figure:
    """Доля в продажах против доли в остатке (по себестоимости): где товара больше, чем он продаётся."""
    if g.empty or "stock_cost" not in g:
        return empty(height=420)
    key = g.columns[0]
    t = g.copy()
    t["rev_sh"] = t["rev"].clip(lower=0) / max(t["rev"].clip(lower=0).sum(), 1) * 100
    t["st_sh"] = t["stock_cost"].fillna(0) / max(t["stock_cost"].fillna(0).sum(), 1) * 100
    t = t.sort_values("rev_sh", ascending=False).head(15).iloc[::-1]
    y = [str(v) or "Не указано" for v in t[key]]
    fig = go.Figure()
    fig.add_bar(y=y, x=t["rev_sh"], orientation="h", name="Доля в продажах", marker_color=COLORS["accent"],
                hovertemplate="%{y}<br>Доля в продажах: %{x:.1f}%<extra></extra>")
    fig.add_bar(y=y, x=t["st_sh"], orientation="h", name="Доля в остатке", marker_color=COLORS["cost"],
                hovertemplate="%{y}<br>Доля в остатке: %{x:.1f}%<extra></extra>")
    _base(fig, height=420)
    fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.05, hovermode="closest")
    fig.update_xaxes(ticksuffix="%", showgrid=True, gridcolor=COLORS["grid"], tickformat=".0f")
    fig.update_yaxes(gridcolor="rgba(0,0,0,0)", tickfont={"color": COLORS["text"]})
    return fig


def stock_by_dim(g: pd.DataFrame, cur: str) -> go.Figure:
    if g.empty:
        return empty(height=380)
    key = g.columns[0]
    t = g.sort_values("stock_cost", ascending=False).head(15).iloc[::-1]
    y = [str(v) or "Не указано" for v in t[key]]
    fig = go.Figure(go.Bar(
        y=y, x=t["stock_cost"], orientation="h", marker_color=COLORS["blue"],
        customdata=t[["on_hand", "cover", "dead_cost"]].fillna(0).values,
        text=[("—" if pd.isna(c) else f"{c:.0f} дн") for c in t["cover"]], textposition="outside",
        textfont={"size": 11, "color": COLORS["muted"]},
        hovertemplate=("<b>%{y}</b><br>Остаток по себестоимости: %{x:,.0f} " + cur
                       + "<br>Штук: %{customdata[0]:,.0f}<br>Хватит на: %{customdata[1]:.0f} дн"
                       + "<br>Залежалось: %{customdata[2]:,.0f} " + cur + "<extra></extra>")))
    _base(fig, height=380, legend=False)
    fig.update_layout(hovermode="closest", bargap=0.28)
    fig.update_yaxes(gridcolor="rgba(0,0,0,0)", tickfont={"color": COLORS["text"]})
    fig.update_xaxes(showgrid=True, gridcolor=COLORS["grid"])
    return fig


def stock_status(k: dict) -> go.Figure:
    labels = ["В норме", "Заканчивается", "Нет в наличии", "Залежалось"]
    vals = [max(k.get("ok", 0), 0), k["low"], k["out"], k["dead"]]
    colors = [COLORS["accent"], COLORS["amber"], COLORS["returns"], COLORS["cost"]]
    if not sum(vals):
        return empty(height=380)
    fig = go.Figure(go.Pie(labels=labels, values=vals, hole=0.62, marker={"colors": colors},
                           sort=False, textinfo="value", hovertemplate="%{label}: %{value} позиций<extra></extra>"))
    _base(fig, height=380)
    fig.update_layout(hovermode="closest", legend={"orientation": "v", "y": 0.5, "x": 1.02})
    return fig


def sellers(g: pd.DataFrame, cur: str) -> go.Figure:
    if g.empty:
        return empty(height=380)
    t = g.head(15).iloc[::-1]
    fig = go.Figure()
    fig.add_bar(y=t["seller"], x=t["rev"], orientation="h", name="Выручка", marker_color=COLORS["accent"],
                customdata=t[["checks", "avg_check", "upt", "disc_man_pct"]].fillna(0).values,
                text=[_short(v) for v in t["rev"]], textposition="outside",
                textfont={"size": 11, "color": COLORS["muted"]},
                hovertemplate=("<b>%{y}</b><br>Выручка: %{x:,.0f} " + cur + "<br>Чеков: %{customdata[0]:,.0f}"
                               "<br>Средний чек: %{customdata[1]:,.0f} " + cur + "<br>Шт в чеке: %{customdata[2]:.2f}"
                               "<br>Ручные скидки: %{customdata[3]:.1f}%<extra></extra>"))
    _base(fig, height=380, legend=False)
    fig.update_layout(hovermode="closest", bargap=0.3)
    fig.update_yaxes(gridcolor="rgba(0,0,0,0)", tickfont={"color": COLORS["text"]})
    fig.update_xaxes(showgrid=True, gridcolor=COLORS["grid"])
    return fig


def payments(p: pd.DataFrame, cur: str, gran: str) -> go.Figure:
    if p.empty:
        return empty(height=360)
    fig = go.Figure()
    total = p.sum(axis=1)
    for m in p.columns:
        share = (p[m] / total.where(total != 0) * 100).fillna(0)
        fig.add_bar(x=p.index, y=p[m], name=PAY_LABELS.get(m, m), marker_color=PAY_COLORS.get(m, COLORS["cost"]),
                    customdata=share, hovertemplate=(PAY_LABELS.get(m, m) + ": %{y:,.0f} " + cur
                                                     + " (%{customdata:.0f}%)<extra></extra>"))
    _base(fig, height=360)
    fig.update_layout(barmode="stack", bargap=0.25)
    fig.update_xaxes(tickformat="%d.%m" if gran != "month" else "%b %y")
    return fig


def pay_share(p: pd.DataFrame) -> go.Figure:
    if p.empty:
        return empty(height=360)
    s = p.sum().sort_values(ascending=False)
    fig = go.Figure(go.Pie(labels=[PAY_LABELS.get(m, m) for m in s.index], values=s.values, hole=0.6,
                           marker={"colors": [PAY_COLORS.get(m, COLORS["cost"]) for m in s.index]},
                           textinfo="percent", hovertemplate="%{label}: %{value:,.0f}<extra></extra>"))
    _base(fig, height=360)
    fig.update_layout(hovermode="closest", legend={"orientation": "v", "y": 0.5, "x": 1.02})
    return fig


def customers_monthly(m: pd.DataFrame) -> go.Figure:
    if m is None or m.empty:
        return empty(height=360)
    x = [f"{MONTHS_RU[t.month - 1]} {t:%y}" for t in m["month"]]
    fig = go.Figure()
    fig.add_bar(x=x, y=m.get("back", 0), name="Вернулись", marker_color=COLORS["accent"],
                hovertemplate="Вернулись: %{y}<extra></extra>")
    fig.add_bar(x=x, y=m.get("new", 0), name="Новые", marker_color=COLORS["amber"],
                hovertemplate="Новые: %{y}<extra></extra>")
    _base(fig, height=360)
    fig.update_layout(barmode="stack", bargap=0.3)
    fig.update_yaxes(tickformat=",.0f")
    return fig


def weeks_chart(w: pd.DataFrame, cur: str) -> go.Figure:
    """По неделям: ось — даты понедельников, подписи прироста только если недель немного."""
    if w.empty:
        return empty()
    colors = [COLORS["accent"] if f else COLORS["accent_soft"] for f in w["full"]]
    end = w["week"] + pd.Timedelta(days=6)
    labels = [f"{a:%d.%m}–{b:%d.%m.%Y}" for a, b in zip(w["week"], end)]
    many = len(w) > 20
    fig = go.Figure()
    fig.add_bar(x=w["week"], y=w["rev"], name="Выручка за неделю", marker_color=colors,
                text=[_short(v) for v in w["rev"]], textposition="outside", cliponaxis=False,
                textangle=-90 if many else 0, textfont={"size": 9 if many else 10, "color": COLORS["muted"]},
                customdata=list(zip(labels, w["checks"].fillna(0), w["avg_check"].fillna(0),
                                    w["wow"].fillna(0))),
                hovertemplate=("<b>%{customdata[0]}</b><br>Выручка: %{y:,.0f} " + cur
                               + "<br>К прошлой неделе: %{customdata[3]:+.1f}%<br>Чеков: %{customdata[1]:,.0f}"
                               + "<br>Средний чек: %{customdata[2]:,.0f} " + cur + "<extra></extra>"))
    fig.add_scatter(x=w["week"], y=w["margin"], name="Маржа, %", yaxis="y2", mode="lines+markers",
                    line={"color": COLORS["amber"], "width": 2}, marker={"size": 5},
                    hovertemplate="Маржа: %{y:.1f}%<extra></extra>")
    _base(fig)
    fig.update_layout(bargap=0.25, hovermode="x", yaxis2={"overlaying": "y", "side": "right", "showgrid": False,
                                                          "ticksuffix": "%", "rangemode": "tozero",
                                                          "tickfont": {"color": COLORS["amber"]}})
    fig.update_xaxes(tickformat="%d.%m.%y", nticks=12)
    return fig


def months_chart(m: pd.DataFrame, cur: str, height: int = 340, partial_last: bool = False) -> go.Figure:
    if m.empty:
        return empty(height=height)
    x = [f"{MONTHS_RU[t.month - 1]} {t:%y}" for t in m["month"]]
    colors = [COLORS["accent"]] * len(m)
    if partial_last:
        colors[-1] = COLORS["accent_soft"]
    many = len(m) > 14
    fig = go.Figure()
    fig.add_bar(x=x, y=m["rev"], name="Выручка за месяц", marker_color=colors,
                text=[_short(v) for v in m["rev"]], textposition="outside", cliponaxis=False,
                textangle=-90 if many else 0, textfont={"size": 9 if many else 10, "color": COLORS["muted"]},
                customdata=m[["checks", "avg_check", "disc_pct", "days", "mom"]].fillna(0).values,
                hovertemplate=("<b>%{x}</b><br>Выручка: %{y:,.0f} " + cur
                               + "<br>К прошлому месяцу: %{customdata[4]:+.1f}%<br>Чеков: %{customdata[0]:,.0f}"
                               "<br>Средний чек: %{customdata[1]:,.0f} " + cur + "<br>Скидка: %{customdata[2]:.1f}%"
                               "<br>Дней с продажами: %{customdata[3]:.0f}<extra></extra>"))
    fig.add_scatter(x=x, y=m["margin"], name="Маржа, %", yaxis="y2", mode="lines+markers",
                    line={"color": COLORS["amber"], "width": 2}, marker={"size": 6},
                    hovertemplate="Маржа: %{y:.1f}%<extra></extra>")
    _base(fig, height=height)
    fig.update_layout(bargap=0.3, hovermode="x", yaxis2={"overlaying": "y", "side": "right", "showgrid": False,
                                                         "ticksuffix": "%", "rangemode": "tozero",
                                                         "tickfont": {"color": COLORS["amber"]}})
    fig.update_xaxes(type="category")
    return fig
