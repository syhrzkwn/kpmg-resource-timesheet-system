"""Smoke test that the custom user model is wired up."""

import pytest
from django.contrib.auth import get_user_model


@pytest.mark.django_db
def test_admin_role_user_is_staff():
    User = get_user_model()
    user = User.objects.create_user(
        email="superadmin@example.com",
        password="******",
        first_name="Super",
        last_name="Admin",
        role=User.Role.ADMIN,
    )
    assert user.is_staff
