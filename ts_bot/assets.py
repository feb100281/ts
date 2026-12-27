# ts_bot/assets.py
"""Фирменные картинки: смайлик-мяч и надпись TRENDSETTER."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).resolve().parent / "assets"


@lru_cache(maxsize=None)
def img(name: str):
    import matplotlib.image as mpimg
    p = DIR / name
    return mpimg.imread(p) if p.exists() else None
