# gear/app/daily_sales/cogs_control/__init__.py
"""Вкладка «Себестоимость»: продажи без себестоимости по дням и артикулам."""
from .export import COGS_EXPORT_DOWNLOAD_ID, build_cogs_excel, register_cogs_callbacks
from .layout import COGS_TAB_VALUE, cogs_layout

__all__ = ["COGS_TAB_VALUE", "COGS_EXPORT_DOWNLOAD_ID", "cogs_layout",
           "build_cogs_excel", "register_cogs_callbacks"]
