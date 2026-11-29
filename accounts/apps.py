"""Application configuration for the accounts app."""

from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Users, authentication and business roles."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"
