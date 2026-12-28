# ts_bot/charts.py
"""Картинки для Telegram: matplotlib, цвета проекта и фирменная плашка TRENDSETTER."""
from __future__ import annotations

import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as mt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Circle, FancyBboxPatch  # noqa: E402

C = {"dark": "#22312D", "accent": "#2F6656", "accent2": "#3C7A67", "soft": "#CFE3DA", "bg": "#F3F8F6",
     "muted": "#6B7280", "grid": "#E8ECEA", "ret": "#A33A3A", "cost": "#9AA6A1", "margin": "#B45309",
     "blue": "#3B6B8F", "brand": "#962F2B", "yellow": "#F5EB4E", "navy": "#1F3B6E", "text": "#111827"}
MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": C["grid"],
                     "axes.labelcolor": C["muted"], "xtick.color": C["muted"], "ytick.color": C["muted"],
                     "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False})


def short(v: float) -> str:
    if v is None or pd.isna(v):
        return ""
    a = abs(v)
    if a >= 1e9:
        return f"{v / 1e9:.1f} млрд".replace(".", ",")
    if a >= 1e6:
        return f"{v / 1e6:.1f} млн".replace(".", ",")
    if a >= 1e3:
        return f"{v / 1e3:.0f} тыс"
    return f"{v:.0f}"


def _brand(fig, white: bool = False):
    """Красная полоса сверху, надпись TRENDSETTER и мяч-смайлик справа."""
    from . import assets
    w, h = fig.get_figwidth(), fig.get_figheight()
    if not white:
        fig.add_artist(plt.Rectangle((0, 1 - 0.05 / h), 1, 0.05 / h, transform=fig.transFigure,
                                     color=C["brand"], zorder=10))
    mark, ball = assets.img("wordmark_white.png" if white else "wordmark.png"), assets.img("smile.png")
    cy = 1 - 0.36 / h
    bs = 0.26
    if ball is not None:
        ax = fig.add_axes([1 - (0.14 + bs) / w, cy - bs / 2 / h, bs / w, bs / h])
        ax.imshow(ball)
        ax.axis("off")
    if mark is not None:
        mh = 0.13
        mw = mh * mark.shape[1] / mark.shape[0]
        ax = fig.add_axes([1 - (0.14 + bs + 0.08 + mw) / w, cy - mh / 2 / h, mw / w, mh / h])
        ax.imshow(mark)
        ax.axis("off")


def _fig(w=9.0, h=4.4):
    fig, ax = plt.subplots(figsize=(w, h), dpi=170)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.grid(axis="y", color=C["grid"], lw=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.yaxis.set_major_formatter(mt.FuncFormatter(lambda v, _: short(v)))
    return fig, ax


def _png(fig, title, sub="", legend_ax=None) -> bytes:
    h = fig.get_figheight()
    top = 1 - 0.34 / h
    fig.text(0.012, top, title, ha="left", va="center", fontsize=13, fontweight="bold", color=C["dark"])
    if sub:
        fig.text(0.012, top - 0.27 / h, sub, ha="left", va="center", fontsize=8.8, color=C["muted"])
    fig.tight_layout(rect=(0, 0, 1, 1 - (0.95 if sub else 0.65) / h))
    _brand(fig)
    if legend_ax is not None:
        legend_ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=4, fontsize=8.5,
                         handlelength=1.2, columnspacing=1.4)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def pnl(labels, cost, profit, ret, margin, title: str, sub: str = "", weekend=None, label_every: int = 1) -> bytes:
    """Столбец — выручка: себестоимость + валовая прибыль; ниже нуля — возвраты; линия — маржа, %."""
    fig, ax = _fig(9.2, 4.6)
    n = len(labels)
    x = list(range(n))
    cost, profit, ret = list(cost), list(profit), [abs(v) for v in ret]
    ax.bar(x, cost, color=C["cost"], width=0.68, label="Себестоимость", zorder=2)
    ax.bar(x, profit, bottom=cost, color=C["accent"], width=0.68, label="Валовая прибыль", zorder=2)
    ax.bar(x, [-v for v in ret], color=C["ret"], width=0.68, label="Возвраты", zorder=2)
    if weekend is not None:
        for i, w in enumerate(weekend):
            if w:
                ax.axvspan(i - 0.5, i + 0.5, color=C["bg"], zorder=0)
    tops = [c + p for c, p in zip(cost, profit)]
    peak = max(tops + [1])
    if n <= 16:
        for i, t in enumerate(tops):
            ax.text(i, t + peak * 0.015, short(t), ha="center", va="bottom", fontsize=7.4, color=C["dark"])
    elif n:
        ax.text(n - 1, tops[-1] + peak * 0.015, short(tops[-1]), ha="center", va="bottom", fontsize=7.6,
                color=C["dark"], fontweight="bold")
    ax.set_ylim(-max(ret + [0]) * 1.6 - peak * 0.02, peak * 1.14)
    ax.axhline(0, color=C["grid"], lw=1)
    ax2 = ax.twinx()
    ax2.plot(x, list(margin), color=C["margin"], lw=1.8, marker="o", ms=3.5 if n <= 40 else 0, label="Маржа, %",
             zorder=4)
    ax2.set_ylim(0, 100)
    ax2.yaxis.set_major_formatter(mt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax2.tick_params(axis="y", colors=C["margin"], length=0, labelsize=8)
    for s in ax2.spines.values():
        s.set_visible(False)
    ax.set_xticks(x[::label_every])
    ax.set_xticklabels(list(labels)[::label_every], fontsize=7.6)
    ax.set_xlim(-0.6, n - 0.4)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=4, fontsize=8.3,
              handlelength=1.2, columnspacing=1.4)
    return _png(fig, title, sub)


def pnl_frame(g: pd.DataFrame, gran: str, title: str, sub: str) -> bytes:
    """g: колонки t (дата), cost, profit, ret, margin."""
    if gran == "day":
        labels = [f"{d:%d.%m}\n{WD[d.weekday()]}" for d in g["t"]]
        wk = [d.weekday() >= 5 for d in g["t"]]
        every = max(1, len(g) // 14)
    elif gran == "week":
        labels = [f"{d:%d.%m}" for d in g["t"]]
        wk, every = None, max(1, len(g) // 14)
    else:
        labels = [f"{MONTHS[d.month - 1]}\n{d:%y}" for d in g["t"]]
        wk, every = None, 1
    return pnl(labels, g["cost"], g["profit"], g["ret"], g["margin"].fillna(0), title, sub, wk, every)


def compare(labels, cur_vals, prev_vals, names, title: str, sub: str = "") -> bytes:
    """Два ряда рядом: эта неделя и прошлая."""
    fig, ax = _fig()
    n = len(labels)
    x = list(range(n))
    w = 0.38
    ax.bar([i - w / 2 for i in x], list(prev_vals), width=w, color=C["soft"], label=names[1], zorder=2)
    ax.bar([i + w / 2 for i in x], list(cur_vals), width=w, color=C["accent"], label=names[0], zorder=2)
    top = max(list(cur_vals) + list(prev_vals) + [1])
    for i, v in enumerate(cur_vals):
        ax.text(i + w / 2, v + top * 0.015, short(v), ha="center", va="bottom", fontsize=7.4, color=C["dark"])
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5)
    ax.set_ylim(0, top * 1.15)
    return _png(fig, title, sub, legend_ax=ax)


def burnup(days, fact_cum, plan_cum, title: str, sub: str = "") -> bytes:
    """Месяц нарастающим итогом: факт и план по дням."""
    fig, ax = _fig(9, 4.2)
    x = list(range(1, len(plan_cum) + 1))
    ax.plot(x, list(plan_cum), color=C["navy"], lw=2, ls="--", label="план", zorder=3)
    xf = x[:len(fact_cum)]
    ax.plot(xf, list(fact_cum), color=C["accent"], lw=2.6, label="факт", zorder=4)
    ax.fill_between(xf, list(fact_cum), color=C["soft"], alpha=0.5, zorder=2)
    if fact_cum:
        ax.annotate(short(fact_cum[-1]), (xf[-1], fact_cum[-1]), xytext=(6, -2), textcoords="offset points",
                    fontsize=9, fontweight="bold", color=C["dark"])
    ax.annotate(short(plan_cum[-1]), (x[-1], plan_cum[-1]), xytext=(-4, 6), textcoords="offset points",
                fontsize=9, color=C["navy"], ha="right")
    ax.set_xticks([d for d in x if d == 1 or d % 5 == 0])
    ax.set_xlim(0.5, len(x) + 0.5)
    return _png(fig, title, sub, legend_ax=ax)


def bars(labels, values, title: str, sub: str = "", highlight_last: bool = True, fmt=short) -> bytes:
    fig, ax = _fig()
    vals = list(values)
    colors = [C["soft"]] * len(vals)
    if vals and highlight_last:
        colors[-1] = C["accent"]
    ax.bar(range(len(vals)), vals, color=colors, width=0.7, zorder=2)
    top = max([abs(v) for v in vals] or [1])
    for i, v in enumerate(vals):
        ax.text(i, v + top * 0.015, fmt(v), ha="center", va="bottom", fontsize=7.6, color=C["dark"])
    ax.set_xticks(range(len(vals)))
    ax.set_xticklabels(labels, fontsize=7.8)
    ax.set_ylim(0, top * 1.14)
    return _png(fig, title, sub)


def hbars(labels, values, title: str, sub: str = "", shares=None, margins=None, color=None) -> bytes:
    """Топ: столбик — выручка, подпись — сумма · доля; справа — маржа."""
    n = len(labels)
    fig, ax = _fig(8.8, max(2.8, 0.44 * n + 1.5))
    ax.grid(axis="x", color=C["grid"], lw=0.8)
    ax.grid(axis="y", visible=False)
    ax.spines["bottom"].set_visible(False)
    ax.tick_params(axis="x", length=0)
    ax.xaxis.set_major_formatter(mt.FuncFormatter(lambda v, _: short(v)))
    y = list(range(n))[::-1]
    vals = list(values)
    cols = color or [C["brand"] if i == 0 else C["accent"] if v >= 0 else C["ret"] for i, v in enumerate(vals)]
    ax.barh(y, vals, color=cols, height=0.66, zorder=2)
    top = max([abs(v) for v in vals] or [1])
    for yi, v, i in zip(y, vals, range(n)):
        t = short(v) + (f" · {shares[i]:.0f}%" if shares is not None else "")
        ax.text(v + top * 0.012 if v >= 0 else v - top * 0.012, yi, t, va="center",
                ha="left" if v >= 0 else "right", fontsize=8.4, color=C["dark"])
        if margins is not None and margins[i] is not None and not pd.isna(margins[i]):
            ax.text(top * 1.42, yi, f"{margins[i]:.0f}%", va="center", ha="right", fontsize=8.4,
                    color=C["margin"], fontweight="bold")
    if margins is not None:
        ax.text(top * 1.42, n - 0.35, "маржа", va="bottom", ha="right", fontsize=7.5, color=C["margin"])
    ax.set_yticks(y)
    ax.set_yticklabels([str(s)[:30] for s in labels], fontsize=8.8)
    lo = min(0, min(vals or [0]))
    ax.set_xlim(lo * 1.3 if lo < 0 else 0, top * (1.45 if margins is not None else 1.3))
    return _png(fig, title, sub)


def stacked(index, series: dict, colors: dict, title: str, sub: str = "", labels: dict | None = None) -> bytes:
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
    ax.set_ylim(0, max(bottom or [1]) * 1.12)
    return _png(fig, title, sub, legend_ax=ax)


def donut(labels, values, colors, title: str, sub: str = "", center: str = "") -> bytes:
    fig, ax = plt.subplots(figsize=(7.2, 4.2), dpi=170)
    fig.patch.set_facecolor("white")
    vals = [max(v, 0) for v in values]
    ax.pie(vals, colors=colors, startangle=90, counterclock=False,
           wedgeprops={"width": 0.36, "edgecolor": "white", "linewidth": 2})
    ax.text(0, 0, center, ha="center", va="center", fontsize=12, fontweight="bold", color=C["dark"])
    tot = sum(vals) or 1
    ax.legend([f"{lab}  {v / tot * 100:.0f}%" for lab, v in zip(labels, vals)], frameon=False,
              loc="center left", bbox_to_anchor=(1.0, 0.5), fontsize=9.5)
    ax.set_aspect("equal")
    return _png(fig, title, sub)


def line(dates, values, title: str, sub: str = "", fmt=lambda v: f"{v:.2f}".replace(".", ",")) -> bytes:
    fig, ax = _fig(9, 3.6)
    ax.yaxis.set_major_formatter(mt.FuncFormatter(lambda v, _: fmt(v)))
    ax.plot(list(dates), list(values), color=C["accent"], lw=2)
    ax.fill_between(list(dates), list(values), min(values), color=C["soft"], alpha=0.5)
    ax.annotate(fmt(values[-1]), (dates[-1], values[-1]), xytext=(4, 0), textcoords="offset points",
                fontsize=9, fontweight="bold", color=C["dark"], va="center")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    return _png(fig, title, sub)


def card(title: str, sub: str, tiles: list[dict], cols: int = 3) -> bytes:
    """Карточка с крупными цифрами. tile: {label, value, note, tone: up|down|flat|None}."""
    rows = (len(tiles) + cols - 1) // cols
    w, h = 9.2, 1.1 + rows * 1.32
    fig = plt.figure(figsize=(w, h), dpi=170)
    fig.patch.set_facecolor("white")
    gap, pad_x = 0.018, 0.012
    tw = (1 - 2 * pad_x - gap * (cols - 1)) / cols
    th = 1.15 / h
    top0 = 1 - 1.0 / h
    tone_col = {"up": C["accent"], "down": C["ret"], "flat": C["muted"]}
    nod = lambda v: str(v or "").replace(" ֏", "").replace("֏", "")  # noqa: E731  (в шрифте нет знака драма)
    for i, t in enumerate(tiles):
        t = {**t, "label": nod(t.get("label")), "value": nod(t.get("value")), "note": nod(t.get("note"))}
        r, c = divmod(i, cols)
        x0 = pad_x + c * (tw + gap)
        y0 = top0 - (r + 1) * th - r * (0.17 / h)
        fig.add_artist(FancyBboxPatch((x0, y0), tw, th, boxstyle="round,pad=0,rounding_size=0.012",
                                      transform=fig.transFigure, facecolor=C["bg"], edgecolor="none"))
        fig.add_artist(plt.Rectangle((x0, y0), 0.006, th, transform=fig.transFigure,
                                     color=t.get("bar") or (C["brand"] if i == 0 else C["accent"])))
        fig.text(x0 + 0.02, y0 + th - 0.24 / h, t["label"], fontsize=8.6, color=C["muted"], va="center")
        fig.text(x0 + 0.02, y0 + th * 0.47, t["value"], fontsize=17, fontweight="bold", color=C["dark"],
                 va="center")
        if t.get("note"):
            fig.text(x0 + 0.02, y0 + 0.2 / h, t["note"], fontsize=8.4, va="center",
                     color=tone_col.get(t.get("tone"), C["muted"]),
                     fontweight="bold" if t.get("tone") in ("up", "down") else "normal")
    fig.text(0.012, 1 - 0.34 / h, title, ha="left", va="center", fontsize=13.5, fontweight="bold", color=C["dark"])
    fig.text(0.012, 1 - 0.62 / h, sub, ha="left", va="center", fontsize=8.8, color=C["muted"])
    _brand(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def avatar(smile: bytes | None = None) -> bytes:
    """Картинка профиля бота: красный круг, TS и мяч-смайлик."""
    fig = plt.figure(figsize=(5.12, 5.12), dpi=125)
    fig.patch.set_facecolor(C["brand"])
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.text(0.5, 0.56, "TS", ha="center", va="center", fontsize=150, fontweight="bold", color="white")
    ax.text(0.5, 0.24, "GROUP · ФИНАНСЫ", ha="center", va="center", fontsize=19, fontweight="bold",
            color="white", alpha=0.92)
    if smile is not None:
        import matplotlib.image as mpimg
        img = mpimg.imread(io.BytesIO(smile), format="png")
        ax.imshow(img, extent=(0.70, 0.90, 0.70, 0.90), zorder=5)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=C["brand"])
    plt.close(fig)
    return buf.getvalue()
