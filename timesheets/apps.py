"""Application configuration for the timesheets app."""

from django.apps import AppConfig


class TimesheetsConfig(AppConfig):
    """Projects, consultant assignments and weekly timesheets."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "timesheets"
