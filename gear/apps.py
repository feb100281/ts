# gear/apps.py
from django.apps import AppConfig


class GearConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "gear"
    verbose_name = "Dash Board"
    
    
    def ready(self):       
            # Импортируем Dash-приложение при старте Django
            from .app.segement_sales import app as segments_sales_app
            from .app.daily_sales import app as dayly_sales_app
            from .app.costs_control import app as costs_control_app
            from .app.stats import app as stats_app
            from .app.loans import app as loans_app
            from .app.manpack import app as manpack_app
            from .app.retail_sales import app as retail_sales_app
            from .app.payroll import app as payroll_app
            try:                    # ошибка нового дашборда не должна ронять сайт и manage.py
                from .app.am_ops import app as am_ops_app  # noqa: F401
            except Exception:
                import logging
                logging.getLogger(__name__).exception("am_ops_app не загружен")
            
            
  