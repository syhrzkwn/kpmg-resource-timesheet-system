"""Tests for data integrity rules enforced by the database and model validation.

These rules hold regardless of how data is written. Workflow rules, such as who may
submit or approve a timesheet, are tested separately.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.utils import timezone

from accounts.models import User
from tests.conftest import MONDAY
from timesheets.models import ProjectAssignment, Timesheet, TimesheetEntry

pytestmark = pytest.mark.django_db


def test_project_end_date_cannot_precede_start_date(make_project):
    with pytest.raises(IntegrityError):
        make_project(start_date=date(2026, 6, 1), end_date=date(2026, 5, 31))


def test_project_manager_must_have_pm_role(project, consultant):
    project.manager = consultant
    with pytest.raises(ValidationError) as exc:
        project.full_clean()
    assert "manager" in exc.value.message_dict


def test_consultant_cannot_be_assigned_twice_to_same_project(assignment):
    with pytest.raises(IntegrityError):
        ProjectAssignment.objects.create(
            project=assignment.project, consultant=assignment.consultant
        )


def test_only_consultants_can_be_assigned(project, pm):
    with pytest.raises(ValidationError) as exc:
        ProjectAssignment(project=project, consultant=pm).full_clean()
    assert "consultant" in exc.value.message_dict


def test_one_timesheet_per_consultant_project_week(timesheet):
    with pytest.raises(IntegrityError):
        Timesheet.objects.create(
            consultant=timesheet.consultant, project=timesheet.project, week_start=MONDAY
        )


def test_week_must_start_on_monday(assignment):
    tuesday = MONDAY + timedelta(days=1)
    ts = Timesheet(consultant=assignment.consultant, project=assignment.project, week_start=tuesday)
    with pytest.raises(ValidationError) as exc:
        ts.full_clean()
    assert "week_start" in exc.value.message_dict
    with pytest.raises(IntegrityError):  # The database rejects it as well.
        ts.save()


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"status": Timesheet.Status.SUBMITTED}, id="submitted-without-submitted_at"),
        pytest.param(
            {"status": Timesheet.Status.APPROVED, "submitted_at": "now"},
            id="approved-without-reviewer",
        ),
        pytest.param(
            {"status": Timesheet.Status.REJECTED, "submitted_at": "now", "reviewer": True},
            id="rejected-without-reason",
        ),
    ],
)
def test_database_rejects_inconsistent_status_data(timesheet, pm, fields):
    now = timezone.now()
    timesheet.status = fields["status"]
    if fields.get("submitted_at"):
        timesheet.submitted_at = now
    if fields.get("reviewer"):
        timesheet.reviewed_by, timesheet.reviewed_at = pm, now
    with pytest.raises(IntegrityError):
        timesheet.save()


@pytest.mark.parametrize("hours", [Decimal("0"), Decimal("-1"), Decimal("24.01")])
def test_entry_hours_must_be_between_0_and_24(timesheet, hours):
    with pytest.raises(IntegrityError):
        TimesheetEntry.objects.create(timesheet=timesheet, date=MONDAY, hours=hours)


def test_one_entry_per_day(timesheet):
    TimesheetEntry.objects.create(timesheet=timesheet, date=MONDAY, hours=Decimal("8"))
    with pytest.raises(IntegrityError):
        TimesheetEntry.objects.create(timesheet=timesheet, date=MONDAY, hours=Decimal("1"))


def test_entry_date_must_fall_within_timesheet_week(timesheet):
    next_monday = MONDAY + timedelta(days=7)
    with pytest.raises(ValidationError) as exc:
        TimesheetEntry(timesheet=timesheet, date=next_monday, hours=Decimal("8")).full_clean()
    assert "date" in exc.value.message_dict


def test_total_hours_sums_entries(timesheet):
    for offset, hours in enumerate(["7.5", "8", "0.5"]):
        TimesheetEntry.objects.create(
            timesheet=timesheet, date=MONDAY + timedelta(days=offset), hours=Decimal(hours)
        )
    assert timesheet.total_hours == Decimal("16.0")
    assert timesheet.is_editable


def test_users_with_timesheets_cannot_be_deleted(timesheet):
    """PROTECT preserves history, so users are deactivated rather than deleted."""
    with pytest.raises(ProtectedError):
        User.objects.filter(pk=timesheet.consultant_id).delete()
