"""Tests for the email-based User model, its manager and the admin user forms."""

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from accounts.forms import UserCreationForm

User = get_user_model()

PASSWORD = "s3cure-Passw0rd!"


def make_user(**overrides):
    """Create a consultant named Jane Doe, overriding any field given."""
    fields = {
        "email": "jane.doe@example.com",
        "password": PASSWORD,
        "first_name": "Jane",
        "last_name": "Doe",
    }
    fields.update(overrides)
    return User.objects.create_user(**fields)


def test_user_model_has_no_username():
    field_names = {f.name for f in User._meta.get_fields()}
    assert "username" not in field_names
    assert User.USERNAME_FIELD == "email"
    assert User.REQUIRED_FIELDS == ["first_name", "last_name"]


@pytest.mark.django_db
def test_create_user_normalises_email():
    user = make_user(email="  Jane.Doe@Example.COM ")
    assert user.email == "jane.doe@example.com"
    assert str(user) == "jane.doe@example.com"
    assert not user.is_staff
    assert user.role == User.Role.CONSULTANT


@pytest.mark.django_db
def test_create_user_requires_email():
    with pytest.raises(ValueError):
        make_user(email="")


@pytest.mark.django_db
@pytest.mark.parametrize("field", ["first_name", "last_name"])
def test_create_user_requires_names(field):
    with pytest.raises(ValidationError) as exc:
        make_user(**{field: ""})
    assert field in exc.value.message_dict


@pytest.mark.django_db
@pytest.mark.parametrize("field", ["first_name", "last_name"])
def test_database_rejects_blank_names(field):
    user = make_user()
    setattr(user, field, "")
    with pytest.raises(IntegrityError):
        user.save()


@pytest.mark.django_db
def test_email_is_unique_case_insensitively():
    make_user()
    with pytest.raises(ValidationError) as exc:
        make_user(email="JANE.DOE@example.com")
    assert "email" in exc.value.message_dict


@pytest.mark.django_db
def test_create_superuser_defaults():
    user = User.objects.create_superuser(
        email="root@example.com", password=PASSWORD, first_name="Root", last_name="User"
    )
    assert user.is_staff
    assert user.is_superuser
    assert user.role == User.Role.ADMIN


@pytest.mark.django_db
def test_authenticate_with_email_case_insensitive():
    user = make_user()
    assert authenticate(email="Jane.Doe@Example.com", password=PASSWORD) == user
    assert authenticate(email="jane.doe@example.com", password="wrong") is None


@pytest.mark.django_db
def test_login_with_email(client):
    make_user()
    assert client.login(email="jane.doe@example.com", password=PASSWORD)


@pytest.mark.django_db
def test_admin_creation_form_requires_names_and_rejects_duplicate_email():
    make_user()
    form = UserCreationForm(
        data={
            "email": "Jane.Doe@example.com",
            "first_name": "",
            "last_name": "",
            "role": User.Role.CONSULTANT,
            "usable_password": "true",
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
    )
    assert not form.is_valid()
    assert {"email", "first_name", "last_name"} <= set(form.errors)


@pytest.mark.django_db
def test_admin_creation_form_creates_user():
    form = UserCreationForm(
        data={
            "email": "New.User@Example.com",
            "first_name": "New",
            "last_name": "User",
            "role": User.Role.PROJECT_MANAGER,
            "usable_password": "true",
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
    )
    assert form.is_valid(), form.errors
    user = form.save()
    assert user.email == "new.user@example.com"
    assert user.check_password(PASSWORD)


@pytest.mark.django_db
def test_admin_add_and_changelist_pages_render(admin_client):
    assert admin_client.get("/admin/accounts/user/add/").status_code == 200
    assert admin_client.get("/admin/accounts/user/").status_code == 200


@pytest.mark.django_db
def test_database_rejects_case_insensitive_duplicate_email_from_bulk_writes():
    make_user()
    with pytest.raises(IntegrityError):
        User.objects.bulk_create(
            [User(email="JANE.DOE@example.com", first_name="J", last_name="D")]
        )


@pytest.mark.django_db
@pytest.mark.parametrize("field", ["first_name", "last_name"])
def test_whitespace_only_names_are_rejected(field):
    with pytest.raises(ValidationError) as exc:
        make_user(**{field: "   "})
    assert field in exc.value.message_dict


@pytest.mark.django_db
def test_names_are_trimmed():
    user = make_user(first_name="  Jane ", last_name=" Doe  ")
    assert (user.first_name, user.last_name) == ("Jane", "Doe")


@pytest.mark.django_db
def test_admin_site_access_follows_role():
    user = make_user(role=User.Role.ADMIN)
    assert user.is_staff

    user.role = User.Role.CONSULTANT
    user.save()
    user.refresh_from_db()
    assert not user.is_staff, "demoting an administrator must revoke admin-site access"

    user.is_staff = True  # A manual grant is ignored for non-admin roles.
    user.save()
    user.refresh_from_db()
    assert not user.is_staff


@pytest.mark.django_db
def test_superuser_keeps_admin_site_access_regardless_of_role():
    user = User.objects.create_superuser(
        email="root@example.com",
        password=PASSWORD,
        first_name="Root",
        last_name="User",
        role=User.Role.CONSULTANT,
    )
    assert user.is_staff
