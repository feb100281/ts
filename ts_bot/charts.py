# ts_bot/charts.py
"""Картинки для Telegram: matplotlib, зелёная гамма проекта."""
from __future__ import annotations

import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as mt  # noqa: E402
import pandas as pd  # noqa: E402

C = {"dark": "#22312D", "accent": "#2F6656", "accent2": "#3C7A67", "soft": "#CFE3DA", "bg": "#F3F8F6",
     "muted": "#6B7280", "grid": "#E3E8E6", "red": "#A33A3A", "amber": "#B45309", "blue": "#3B6B8F"}
MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": C["grid"],
                     "axes.labelcolor": C["muted"], "xtick.color": C["muted"], "ytick.color": C["muted"],
                     "axes.spines.top": False, "axes.spines.right": False})


def short(v: float) -> str:
    a = abs(v)
    if a >= 1e9:
        return f"{v / 1e9:.1f} млрд".replace(".", ",")
    if a >= 1e6:
        return f"{v / 1e6:.1f} млн".replace(".", ",")
    if a >= 1e3:
        return f"{v / 1e3:.0f} тыс"
    return f"{v:.0f}"


def _fig(w=9.0, h=4.2):
    fig, ax = plt.subplots(figsize=(w, h), dpi=160)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.grid(axis="y", color=C["grid"], lw=0.8)
    ax.set_axisbelow(True)
    ax.yaxis.set_major_formatter(mt.FuncFormatter(lambda v, _: short(v)))
    return fig, ax


def _png(fig, title, sub="") -> bytes:
    h = fig.get_figheight()
    top = 1 - 0.32 / h
    fig.text(0.012, top, title, ha="left", va="center", fontsize=13, fontweight="bold", color=C["dark"])
    if sub:
        fig.text(0.012, top - 0.27 / h, sub, ha="left", va="center", fontsize=9, color=C["muted"])
    fig.tight_layout(rect=(0, 0, 1, 1 - (0.85 if sub else 0.6) / h))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def days(g: pd.DataFrame, title: str, sub: str = "", unit: str = "֏") -> bytes:
    """Выручка по дням: столбики, выходные темнее, линия — среднее за 7 дней, последний день подписан."""
    fig, ax = _fig()
    x = range(len(g))
    colors = [C["accent2"] if d.weekday() >= 5 else C["soft"] for d in g["d"]]
    if len(g):
        colors[-1] = C["accent"]
    ax.bar(x, g["rev"], color=colors, width=0.78, zorder=2)
    if "ma7" in g:
        ax.plot(list(x), g["ma7"], color=C["dark"], lw=1.8, zorder=3, label="среднее за 7 дней")
        ax.legend(frameon=False, loc="lower right", bbox_to_anchor=(1, 1), fontsize=8.5)
    if len(g):
        ax.annotate(short(g["rev"].iloc[-1]), (len(g) - 1, g["rev"].iloc[-1]), ha="center", va="bottom",
                    fontsize=8.5, color=C["dark"], fontweight="bold", xytext=(0, 3), textcoords="offset points")
    step = max(1, len(g) // 12)
    ax.set_xticks(list(x)[::step])
    ax.set_xticklabels([f"{d:%d.%m}\n{WD[d.weekday()]}" for d in g["d"]][::step], fontsize=8)
    ax.set_xlim(-0.6, len(g) - 0.4)
    return _png(fig, title, sub or f"выручка без НДС, {unit}")


def bars(labels, values, title: str, sub: str = "", highlight_last: bool = True, fmt=short) -> bytes:
    """Столбики с подписями сверху (недели, месяцы)."""
    fig, ax = _fig()
    vals = list(values)
    colors = [C["soft"]] * len(vals)
    if vals and highlight_last:
        colors[-1] = C["accent"]
    ax.bar(range(len(vals)), vals, color=colors, width=0.7, zorder=2)
    top = max([abs(v) for v in vals] or [1])
    for i, v in enumerate(vals):
        ax.text(i, v + top * 0.015, fmt(v), ha="center", va="bottom", fontsize=8, color=C["dark"])
    ax.set_xticks(range(len(vals)))
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylim(0, top * 1.12)
    return _png(fig, title, sub)


def hbars(labels, values, title: str, sub: str = "", shares=None, color=None) -> bytes:
    """Горизонтальные столбики — топы брендов, продавцов, статей."""
    n = len(labels)
    fig, ax = _fig(8.6, max(2.6, 0.42 * n + 1.3))
    ax.grid(axis="x", color=C["grid"], lw=0.8)
    ax.grid(axis="y", visible=False)
    ax.xaxis.set_major_formatter(mt.FuncFormatter(lambda v, _: short(v)))
    y = list(range(n))[::-1]
    vals = list(values)
    cols = color or [C["accent"] if v >= 0 else C["red"] for v in vals]
    ax.barh(y, vals, color=cols, height=0.66, zorder=2)
    top = max([abs(v) for v in vals] or [1])
    for yi, v, i in zip(y, vals, range(n)):
        t = short(v) + (f"  ·  {shares[i]:.0f}%" if shares is not None else "")
        ax.text(v + top * 0.012 if v >= 0 else v - top * 0.012, yi, t, va="center",
                ha="left" if v >= 0 else "right", fontsize=8.5, color=C["dark"])
    ax.set_yticks(y)
    ax.set_yticklabels([str(s)[:34] for s in labels], fontsize=9)
    lo = min(0, min(vals or [0]))
    ax.set_xlim(lo * 1.25 if lo < 0 else 0, top * 1.28)
    return _png(fig, title, sub)


def stacked(index, series: dict, colors: dict, title: str, sub: str = "", labels: dict | None = None) -> bytes:
    """Столбики с накоплением — оплаты по способам."""
    fig, ax = _fig()
    bottom = [0.0] * len(index)
    for k, vals in series.items():
        vals = list(vals)
        ax.bar(range(len(index)), vals, bottom=bottom, color=colors.get(k, C["muted"]), width=0.75,
               label=(labels or {}).get(k, k), zorder=2)
        bottom = [a + b for a, b in zip(bottom, vals)]
    step = max(1, len(index) // 12)
    ax.set_xticks(range(len(index))[::step])
    ax.set_xticklabels([f"{d:%d.%m}" for d in index][::step], fontsize=8)
    ax.legend(frameon=False, ncol=min(5, len(series)), fontsize=8.5, loc="upper left")
    ax.set_ylim(0, max(bottom or [1]) * 1.18)
    return _png(fig, title, sub)


def line(dates, values, title: str, sub: str = "", fmt=lambda v: f"{v:.2f}".replace(".", ",")) -> bytes:
    fig, ax = _fig(9, 3.6)
    ax.yaxis.set_major_formatter(mt.FuncFormatter(lambda v, _: fmt(v)))
    ax.plot(list(dates), list(values), color=C["accent"], lw=2)
    ax.fill_between(list(dates), list(values), min(values), color=C["soft"], alpha=0.5)
    ax.annotate(fmt(values[-1]), (dates[-1], values[-1]), xytext=(4, 0), textcoords="offset points",
                fontsize=9, fontweight="bold", color=C["dark"], va="center")
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d.%m"))
    return _png(fig, title, sub)
