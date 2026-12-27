# ts_bot/cards.py
"""Открытка-приглашение и картинка профиля бота."""
from __future__ import annotations

import io

import numpy as np

from . import assets
from .charts import C, plt

RED_DARK, RED, RED_LIGHT = "#6E1F1C", "#962F2B", "#B8443E"


def _gradient(ax, c1, c2):
    from matplotlib.colors import LinearSegmentedColormap
    g = np.linspace(0, 1, 256)
    grid = np.outer(np.ones(256), g) * 0.6 + np.outer(g[::-1], np.ones(256)) * 0.4
    ax.imshow(grid, extent=(0, 1, 0, 1), cmap=LinearSegmentedColormap.from_list("g", [c1, c2]),
              aspect="auto", zorder=0)


def _canvas(w, h):
    fig = plt.figure(figsize=(w, h), dpi=160)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    return fig, ax


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def _place(fig, image, x, y, w_in, h_in=None):
    if image is None:
        return
    W, H = fig.get_figwidth(), fig.get_figheight()
    h_in = h_in or w_in * image.shape[0] / image.shape[1]
    ax = fig.add_axes([x, y, w_in / W, h_in / H])
    ax.imshow(image)
    ax.axis("off")


def invite(name: str, access: list[str], until: str, bot_name: str) -> bytes:
    """Открытка 1000×600: имя, что откроется, срок ссылки."""
    W, H = 7.5, 4.5
    fig, ax = _canvas(W, H)
    _gradient(ax, RED_DARK, RED_LIGHT)
    ax.add_patch(plt.Rectangle((0, 1 - 0.06 / H), 1, 0.06 / H, color=C["yellow"], zorder=2))
    ax.add_patch(plt.Circle((0.83, 0.56), 0.36, color="white", alpha=0.06, zorder=1))
    ax.add_patch(plt.Circle((0.83, 0.56), 0.27, color="white", alpha=0.07, zorder=1))
    _place(fig, assets.img("wordmark_white.png"), 0.06, 1 - 0.55 / H, 2.3)
    ax.text(0.06, 0.74, "ПРИГЛАШЕНИЕ В БОТ", fontsize=10, color=C["yellow"], fontweight="bold", va="center")
    ax.text(0.06, 0.62, "Продажи и финансы", fontsize=23, color="white", fontweight="bold", va="center")
    ax.text(0.06, 0.51, name, fontsize=17, color="white", va="center")
    y = 0.39
    for t in access[:6]:
        ax.add_patch(plt.Circle((0.072, y), 0.009, color=C["yellow"], zorder=3, transform=ax.transData))
        ax.text(0.095, y, t, fontsize=10.5, color="white", va="center")
        y -= 0.058
    ax.text(0.06, 0.055, f"@{bot_name} · ссылка одноразовая, действует до {until} · нажмите кнопку ниже",
            fontsize=8.2, color="#F3D9D6", va="center")
    _place(fig, assets.img("smile.png"), 0.83 - 1.85 / W / 2, 0.56 - 1.85 / H / 2, 1.85, 1.85)
    return _png(fig)


def avatar() -> bytes:
    """Аватар 640×640: мордочка робота-помощника на фирменном красном (Telegram обрежет до круга)."""
    from matplotlib.patches import Circle, Ellipse, FancyBboxPatch, Arc
    fig, ax = _canvas(4, 4)
    _gradient(ax, RED_DARK, RED_LIGHT)
    ax.add_patch(Circle((0.5, 0.47), 0.40, color="white", alpha=0.06))
    navy, face, shade = C["navy"], "#FBF7F2", "#E9E1D8"
    # антенна с мячиком
    ax.plot([0.5, 0.5], [0.76, 0.86], color=face, lw=6, solid_capstyle="round", zorder=3)
    ax.add_patch(Circle((0.5, 0.885), 0.045, color=C["yellow"], zorder=4))
    ax.add_patch(Arc((0.5, 0.885), 0.07, 0.07, theta1=200, theta2=300, color="white", lw=2.2, zorder=5))
    # уши-болты
    for x in (0.165, 0.835):
        ax.add_patch(FancyBboxPatch((x - 0.045, 0.40), 0.09, 0.17, boxstyle="round,pad=0,rounding_size=0.03",
                                    color=shade, zorder=2))
    # голова
    ax.add_patch(FancyBboxPatch((0.21, 0.22), 0.58, 0.55, boxstyle="round,pad=0,rounding_size=0.13",
                                color=face, zorder=3))
    # экран-лицо
    ax.add_patch(FancyBboxPatch((0.27, 0.30), 0.46, 0.38, boxstyle="round,pad=0,rounding_size=0.09",
                                color=navy, zorder=4))
    # глаза и блики
    for x in (0.405, 0.595):
        ax.add_patch(Ellipse((x, 0.53), 0.075, 0.10, color=C["yellow"], zorder=5))
        ax.add_patch(Circle((x + 0.014, 0.548), 0.012, color="white", zorder=6))
    # улыбка и щёчки
    ax.add_patch(Arc((0.5, 0.44), 0.17, 0.11, theta1=200, theta2=340, color=C["yellow"], lw=5, zorder=5))
    for x in (0.335, 0.665):
        ax.add_patch(Ellipse((x, 0.43), 0.06, 0.035, color="#F28C8C", alpha=0.85, zorder=5))
    # «рот-график» на подбородке
    xs = [0.40, 0.45, 0.50, 0.55, 0.60]
    for i, (x, h) in enumerate(zip(xs, [0.025, 0.04, 0.03, 0.05, 0.065])):
        ax.add_patch(plt.Rectangle((x - 0.015, 0.245), 0.03, h, color=[C["accent"], C["accent2"]][i % 2], zorder=5))
    return _png(fig)
