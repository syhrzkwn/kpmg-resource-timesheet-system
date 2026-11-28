import pytest


@pytest.fixture
def admin_user(db, django_user_model):
    """Override pytest-django's admin_user: our User model requires first and last names."""
    return django_user_model.objects.create_superuser(
        email="admin@example.com", password="password", first_name="Admin", last_name="User"
    )
