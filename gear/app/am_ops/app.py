# gear/app/am_ops/app.py
from __future__ import annotations

from django_plotly_dash import DjangoDash

from .callbacks import register
from .data import warm
from .config import APP_NAME
from .layout import layout

app = DjangoDash(
    APP_NAME,
    external_scripts=["/static/js/dashapps.js"],
    external_stylesheets=["/static/css/dash/aggrid_compact.css"],
    suppress_callback_exceptions=True,
)
app.layout = layout
register(app)
warm()
