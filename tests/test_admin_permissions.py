"""Tests for what the Administrator role and superusers can do in the Django admin."""

import pytest
from rest_framework.authtoken.models import Token

from accounts.models import User
from tests.conftest import PASSWORD

pytestmark = pytest.mark.django_db

USERS = "/admin/accounts/user/"


@pytest.fixture
def administrator(make_user):
    return make_user(User.Role.ADMIN)


@pytest.fixture
def administrator_client(client, administrator):
    client.force_login(administrator)
    return client


def add_user_data(role, email="new.person@example.com"):
    return {
        "email": email,
        "first_name": "New",
        "last_name": "Person",
        "role": role,
        "usable_password": "true",
        "password1": PASSWORD,
        "password2": PASSWORD,
    }


def test_administrator_reaches_the_pages_the_requirements_give_them(
    administrator_client, timesheet
):
    for url in [
        "/admin/",
        USERS,
        f"{USERS}add/",
        "/admin/timesheets/project/",
        "/admin/timesheets/project/add/",
        f"/admin/timesheets/project/{timesheet.project_id}/change/",
        "/admin/timesheets/timesheet/",
        f"/admin/timesheets/timesheet/{timesheet.pk}/change/",
        "/admin/authtoken/tokenproxy/",
        "/admin/authtoken/tokenproxy/add/",
    ]:
        assert administrator_client.get(url).status_code == 200, url


def test_administrator_creates_consultants_and_project_managers(administrator_client):
    for role in (User.Role.CONSULTANT, User.Role.PROJECT_MANAGER):
        email = f"{role.lower()}.new@example.com"
        response = administrator_client.post(f"{USERS}add/", add_user_data(role, email))
        assert response.status_code == 302, role
        assert User.objects.get(email=email).role == role


def test_administrator_cannot_create_administrators(administrator_client):
    response = administrator_client.post(f"{USERS}add/", add_user_data(User.Role.ADMIN))
    assert response.status_code == 200
    assert "role" in response.context["adminform"].form.errors
    assert not User.objects.filter(email="new.person@example.com").exists()


def test_administrator_cannot_see_administrator_or_superuser_accounts(
    administrator_client, administrator, admin_user, consultant
):
    listed = set(administrator_client.get(USERS).context["cl"].result_list)
    assert consultant in listed
    assert administrator not in listed
    assert admin_user not in listed
    # Opening a hidden account redirects with "doesn't exist" rather than showing it.
    assert administrator_client.get(f"{USERS}{admin_user.pk}/change/").status_code == 302


def test_administrator_cannot_grant_privileges(administrator_client, consultant):
    page = administrator_client.get(f"{USERS}{consultant.pk}/change/").content.decode()
    assert 'name="is_active"' in page
    for field in ("is_superuser", "groups", "user_permissions"):
        assert f'name="{field}"' not in page, field


@pytest.mark.parametrize(
    "url",
    [
        "/admin/auth/group/",
        "/admin/timesheets/timesheet/add/",
    ],
)
def test_administrator_is_refused_outside_their_remit(administrator_client, url):
    assert administrator_client.get(url).status_code == 403


def test_administrator_cannot_delete_users_or_change_timesheets(
    administrator_client, consultant, timesheet
):
    assert administrator_client.get(f"{USERS}{consultant.pk}/delete/").status_code == 403
    response = administrator_client.post(
        f"/admin/timesheets/timesheet/{timesheet.pk}/change/", {"status": "APPROVED"}
    )
    assert response.status_code == 403


def test_administrator_issues_tokens_for_consultants_only(
    administrator_client, consultant, admin_user
):
    add = "/admin/authtoken/tokenproxy/add/"
    assert administrator_client.post(add, {"user": consultant.pk}).status_code == 302
    assert Token.objects.filter(user=consultant).exists()

    response = administrator_client.post(add, {"user": admin_user.pk})
    assert response.status_code == 200, "superuser accounts are not offered"
    assert not Token.objects.filter(user=admin_user).exists()


def test_other_roles_get_no_admin_permissions(make_user):
    for role in (User.Role.CONSULTANT, User.Role.PROJECT_MANAGER):
        user = make_user(role)
        assert not user.has_perm("timesheets.view_project")
        assert not user.has_module_perms("timesheets")


def test_inactive_administrator_loses_permissions(administrator):
    administrator.is_active = False
    administrator.save()
    assert not administrator.has_perm("accounts.view_user")


def test_superuser_keeps_full_access(admin_client, administrator, consultant):
    assert administrator in set(admin_client.get(USERS).context["cl"].result_list)
    assert admin_client.get("/admin/auth/group/").status_code == 200
    assert admin_client.get(f"{USERS}{consultant.pk}/delete/").status_code == 200
    page = admin_client.get(f"{USERS}{consultant.pk}/change/").content.decode()
    assert 'name="is_superuser"' in page
    response = admin_client.post(
        f"{USERS}add/", add_user_data(User.Role.ADMIN, "second.admin@example.com")
    )
    assert response.status_code == 302
