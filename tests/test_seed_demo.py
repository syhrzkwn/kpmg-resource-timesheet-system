"""Tests for the seed_demo management command."""

from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings

from accounts.models import User
from timesheets.models import Project, Timesheet

pytestmark = pytest.mark.django_db


def seed(*args):
    out = StringIO()
    call_command("seed_demo", "--force", *args, stdout=out)
    return out.getvalue()


def test_seed_creates_every_role_and_timesheet_status():
    output = seed()
    assert "Demo data created." in output
    assert set(User.objects.values_list("role", flat=True)) == set(User.Role.values)
    assert User.objects.filter(is_superuser=True).count() == 1
    assert Project.objects.count() == 3
    statuses = set(Timesheet.objects.values_list("status", flat=True))
    assert {"APPROVED", "SUBMITTED", "REJECTED"} <= statuses


def test_seed_is_safe_to_run_twice_and_can_reset():
    seed()
    counts = (User.objects.count(), Timesheet.objects.count())
    assert "already exists" in seed()
    assert (User.objects.count(), Timesheet.objects.count()) == counts
    seed("--reset")
    assert (User.objects.count(), Timesheet.objects.count()) == counts


def test_demo_accounts_can_sign_in(client):
    seed("--password", "another-demo-pass")
    assert client.login(email="farah.lim@example.com", password="another-demo-pass")


@override_settings(DEBUG=False)
def test_seed_refuses_to_run_without_debug_unless_forced():
    with pytest.raises(CommandError):
        call_command("seed_demo", stdout=StringIO())
