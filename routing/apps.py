from django.apps import AppConfig
import sys

class RoutingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = 'routing'
    def ready(self):
        if any(cmd in sys.argv for cmd in ["makemigrations", "migrate", "load_fuel_data"]):
            return
        from .optimizer import engine
        engine.load_from_db()
