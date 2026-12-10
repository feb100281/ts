# gear/app/retail_sales/charts.py
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from .config import COLORS, FONT, MONTHS_RU, WEEKDAYS


def _base(fig: go.Figure, height: int = 340, legend: bool = True) -> go.Figure:
    fig.update_layout(
        template="plotly_white", height=height, font={"family": FONT, "size": 12, "color": COLORS["text"]},
        paper_bgcolor=COLORS["white"], plot_bgcolor=COLORS["white"],
        margin={"l": 8, "r": 8, "t": 8, "b": 8}, hovermode="x unified", separators=", ",
        showlegend=legend,
        legend={"orientation": "h", "y": 1.08, "x": 0, "font": {"size": 11}, "bgcolor": "rgba(0,0,0,0)"},
        hoverlabel={"font": {"family": FONT, "size": 12, "color": COLORS["text"]}, "bgcolor": COLORS["white"],
                    "bordercolor": COLORS["border"]},
    )
    fig.update_xaxes(showgrid=False, linecolor=COLORS["border"], tickfont={"color": COLORS["muted"]})
    fig.update_yaxes(gridcolor=COLORS["grid"], zeroline=False, tickfont={"color": COLORS["muted"]},
                     tickformat=",.0f")
    return fig


def empty(text: str = "Нет данных за выбранный период", height: int = 340) -> go.Figure:
    fig = _base(go.Figure(), height, legend=False)
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    fig.add_annotation(text=text, x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
                       font={"size": 13, "color": COLORS["muted"]})
    return fig


def _mlabel(ts) -> str:
    return f"{MONTHS_RU[ts.month - 1]} {ts:%y}"


def months(m: pd.DataFrame, cur: str) -> go.Figure:
    if m.empty:
        return empty()
    x = [_mlabel(t) for t in m["month"]]
    fig = go.Figure()
    gp = m["rev"] - m["cogs"]
    rev_txt = [f"{v / 1e6:.1f} млн".replace(".", ",") if abs(v) >= 1e6 else f"{v / 1e3:.0f} тыс" for v in m["rev"]]
    fig.add_bar(x=x, y=m["cogs"], name="Себестоимость", marker_color=COLORS["cost"],
                hovertemplate="Себестоимость: %{y:,.0f} " + cur + "<extra></extra>")
    fig.add_bar(x=x, y=gp, name="Валовая прибыль", marker_color=COLORS["accent"], customdata=m["rev"],
                hovertemplate=("Валовая прибыль: %{y:,.0f} " + cur
                               + "<br><b>Выручка нетто: %{customdata:,.0f} " + cur + "</b><extra></extra>"),
                text=rev_txt, textposition="outside",
                textfont={"size": 10, "color": COLORS["muted"]}, cliponaxis=False)
    fig.add_bar(x=x, y=-m["ret"], name="Возвраты", marker_color=COLORS["returns"],
                hovertemplate="Возвраты: %{y:,.0f} " + cur + "<extra></extra>")
    fig.add_scatter(x=x, y=m["margin"], name="Маржа, %", yaxis="y2", mode="lines+markers",
                    line={"color": COLORS["amber"], "width": 2}, marker={"size": 7},
                    hovertemplate="Маржа: %{y:.1f}%<extra></extra>")
    _base(fig)
    fig.update_layout(barmode="relative", bargap=0.35,
                      yaxis2={"overlaying": "y", "side": "right", "showgrid": False, "ticksuffix": "%",
                              "rangemode": "tozero", "tickfont": {"color": COLORS["amber"]}})
    return fig


def days(d: pd.DataFrame, cur: str) -> go.Figure:
    if d.empty:
        return empty()
    fig = go.Figure()
    fig.add_bar(x=d["d"], y=d["rev"], name="Выручка за день", marker_color=COLORS["accent_soft"],
                marker_line={"color": COLORS["accent_2"], "width": 0.6},
                hovertemplate="Выручка: %{y:,.0f} " + cur + "<extra></extra>")
    fig.add_scatter(x=d["d"], y=d["ma7"], name="Среднее за 7 дней", mode="lines",
                    line={"color": COLORS["accent"], "width": 2.4},
                    hovertemplate="Среднее за 7 дней: %{y:,.0f} " + cur + "<extra></extra>")
    _base(fig)
    fig.update_xaxes(tickformat="%d.%m")
    return fig


def weeks(w: pd.DataFrame, cur: str) -> go.Figure:
    if w.empty:
        return empty()
    end = w["week"] + pd.Timedelta(days=6)
    x = [f"{a:%d.%m}–{b:%d.%m}" for a, b in zip(w["week"], end)]
    colors = [COLORS["accent"] if f else COLORS["accent_soft"] for f in w["full"]]
    wow = ["" if pd.isna(v) else f"{v:+.0f}%" for v in w["wow"]]
    fig = go.Figure()
    fig.add_bar(x=x, y=w["rev"], name="Выручка за неделю", marker_color=colors, text=wow, textposition="outside",
                textfont={"size": 10, "color": COLORS["muted"]},
                customdata=w[["checks", "avg_check", "days"]].fillna(0).values,
                hovertemplate=("Выручка: %{y:,.0f} " + cur + "<br>Чеков: %{customdata[0]:,.0f}"
                               "<br>Средний чек: %{customdata[1]:,.0f} " + cur + " с НДС"
                               "<br>Дней с продажами: %{customdata[2]}<extra></extra>"))
    fig.add_scatter(x=x, y=w["margin"], name="Маржа, %", yaxis="y2", mode="lines+markers",
                    line={"color": COLORS["amber"], "width": 2}, marker={"size": 6},
                    hovertemplate="Маржа: %{y:.1f}%<extra></extra>")
    _base(fig)
    fig.update_layout(bargap=0.3, yaxis2={"overlaying": "y", "side": "right", "showgrid": False, "ticksuffix": "%",
                                          "rangemode": "tozero", "tickfont": {"color": COLORS["amber"]}})
    fig.update_xaxes(type="category", tickangle=0)
    return fig


def top(g: pd.DataFrame, cur: str, n: int = 15) -> go.Figure:
    g = g[g["rev"] > 0].head(n)
    if g.empty:
        return empty()
    g = g.iloc[::-1]
    label = [f"{a} · {str(nm)[:38]}" if nm else str(a) for a, nm in zip(g["article_invoice"], g["name"])]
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


def heatmap(p: pd.DataFrame, cur: str) -> go.Figure:
    if p.empty:
        return empty(height=460)
    p = p.reindex(index=range(7), fill_value=0.0)
    active = [h for h in p.columns if p[h].sum() > p.values.sum() * 0.002]   # часы работы магазина
    hours = list(range(min(active), max(active) + 1)) if active else list(p.columns)
    p = p.reindex(columns=hours, fill_value=0.0)
    fig = go.Figure(go.Heatmap(
        z=p.values, x=[f"{h}:00" for h in hours], y=WEEKDAYS, xgap=2, ygap=2,
        colorscale=[[0, "#F3F8F6"], [0.35, "#A8CFC1"], [0.7, "#3C7A67"], [1, "#1F4A3E"]],
        hovertemplate="%{y}, %{x}<br>В среднем: %{z:,.0f} " + cur + "<extra></extra>",
        hoverlabel={"bgcolor": COLORS["white"], "font": {"color": COLORS["text"]}},
        colorbar={"thickness": 10, "outlinewidth": 0, "tickformat": ",.0f", "tickfont": {"size": 10}},
    ))
    _base(fig, height=460, legend=False)
    fig.update_layout(hovermode="closest")
    fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)", tickformat="")
    fig.update_xaxes(tickangle=0, type="category")
    return fig
