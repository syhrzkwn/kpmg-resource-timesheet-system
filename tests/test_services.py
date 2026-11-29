"""Tests for the business rules in the timesheet services."""

import logging
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from accounts.models import User
from tests.conftest import MONDAY
from timesheets import services
from timesheets.exceptions import BusinessRuleViolation, InvalidTransition, NotAllowed
from timesheets.models import ProjectAssignment, Timesheet
from timesheets.services import EntryInput

pytestmark = pytest.mark.django_db


def week_entries(*hours, start=MONDAY):
    """Return one EntryInput per value in ``hours``, on consecutive days from ``start``."""
    return [
        EntryInput(date=start + timedelta(days=i), hours=Decimal(str(h)))
        for i, h in enumerate(hours)
    ]


@pytest.fixture
def submitted(assignment):
    """Return a timesheet submitted by the assigned consultant."""
    return services.save_timesheet(
        consultant=assignment.consultant,
        project=assignment.project,
        week_start=MONDAY,
        entries=week_entries(8, 8, 7.5),
        submit=True,
    )


# Assignments -----------------------------------------------------------------


def test_manager_assigns_consultant_to_own_project(project, pm, consultant):
    assignment = services.assign_consultant(project=project, consultant=consultant, assigned_by=pm)
    assert assignment.is_active
    assert assignment.assigned_by == pm


def test_manager_cannot_assign_to_another_managers_project(project, make_user, consultant):
    other_pm = make_user(User.Role.PROJECT_MANAGER)
    with pytest.raises(NotAllowed):
        services.assign_consultant(project=project, consultant=consultant, assigned_by=other_pm)


def test_only_consultants_can_be_assigned(project, pm, make_user):
    with pytest.raises(BusinessRuleViolation):
        services.assign_consultant(
            project=project, consultant=make_user(User.Role.PROJECT_MANAGER), assigned_by=pm
        )


def test_assigning_twice_is_rejected_but_inactive_assignment_is_reactivated(assignment, pm):
    with pytest.raises(BusinessRuleViolation):
        services.assign_consultant(
            project=assignment.project, consultant=assignment.consultant, assigned_by=pm
        )
    assignment.is_active = False
    assignment.save()
    services.assign_consultant(
        project=assignment.project, consultant=assignment.consultant, assigned_by=pm
    )
    assert ProjectAssignment.objects.get(pk=assignment.pk).is_active


# Saving and submitting -------------------------------------------------------


def test_consultant_cannot_log_time_on_unassigned_project(project, consultant):
    with pytest.raises(NotAllowed):
        services.save_timesheet(
            consultant=consultant, project=project, week_start=MONDAY, entries=week_entries(8)
        )


def test_saving_creates_a_draft_and_saving_again_replaces_entries(assignment):
    kwargs = {
        "consultant": assignment.consultant,
        "project": assignment.project,
        "week_start": MONDAY,
    }
    timesheet = services.save_timesheet(**kwargs, entries=week_entries(8, 8))
    assert timesheet.status == Timesheet.Status.DRAFT
    assert timesheet.total_hours == Decimal("16")

    timesheet = services.save_timesheet(**kwargs, entries=week_entries(4))
    assert timesheet.entries.count() == 1
    assert timesheet.total_hours == Decimal("4")


@pytest.mark.parametrize(
    "entries",
    [
        pytest.param(week_entries(8, start=MONDAY + timedelta(days=7)), id="outside-week"),
        pytest.param(week_entries(8, 8)[:1] * 2, id="duplicate-day"),
        pytest.param(week_entries(24.5), id="over-24-hours"),
        pytest.param(week_entries(7.125), id="too-many-decimals"),
    ],
)
def test_invalid_entries_are_rejected(assignment, entries):
    with pytest.raises(BusinessRuleViolation):
        services.save_timesheet(
            consultant=assignment.consultant,
            project=assignment.project,
            week_start=MONDAY,
            entries=entries,
        )


def test_future_dates_are_rejected(assignment):
    today = timezone.localdate()
    next_monday = today + timedelta(days=7 - today.weekday())
    with pytest.raises(BusinessRuleViolation, match="future"):
        services.save_timesheet(
            consultant=assignment.consultant,
            project=assignment.project,
            week_start=next_monday,
            entries=week_entries(8, start=next_monday),
        )


def test_daily_hours_are_capped_across_projects(assignment, make_project, pm):
    consultant = assignment.consultant
    other_project = make_project()
    services.assign_consultant(project=other_project, consultant=consultant, assigned_by=pm)
    services.save_timesheet(
        consultant=consultant,
        project=assignment.project,
        week_start=MONDAY,
        entries=week_entries(16),
    )
    with pytest.raises(BusinessRuleViolation, match="across all projects"):
        services.save_timesheet(
            consultant=consultant,
            project=other_project,
            week_start=MONDAY,
            entries=week_entries(9),
        )


def test_empty_timesheet_cannot_be_submitted(assignment):
    with pytest.raises(BusinessRuleViolation):
        services.save_timesheet(
            consultant=assignment.consultant,
            project=assignment.project,
            week_start=MONDAY,
            entries=[],
            submit=True,
        )
    assert not Timesheet.objects.exists(), "the failed submit must roll back the draft"


def test_submitted_timesheet_is_locked_for_editing(submitted):
    assert submitted.status == Timesheet.Status.SUBMITTED
    assert submitted.submitted_at is not None
    with pytest.raises(InvalidTransition):
        services.save_timesheet(
            consultant=submitted.consultant,
            project=submitted.project,
            week_start=MONDAY,
            entries=week_entries(1),
        )


def test_only_the_owner_can_submit(assignment, make_user, pm):
    draft = services.save_timesheet(
        consultant=assignment.consultant,
        project=assignment.project,
        week_start=MONDAY,
        entries=week_entries(8),
    )
    for intruder in (make_user(User.Role.CONSULTANT), pm):
        with pytest.raises(NotAllowed):
            services.submit_timesheet(timesheet=draft, submitted_by=intruder)


# Review ----------------------------------------------------------------------


def test_project_manager_approves_and_approved_timesheet_is_locked(submitted, pm):
    approved = services.approve_timesheet(timesheet=submitted, reviewer=pm)
    assert approved.status == Timesheet.Status.APPROVED
    assert approved.reviewed_by == pm
    assert approved.reviewed_at is not None

    with pytest.raises(InvalidTransition):
        services.approve_timesheet(timesheet=approved, reviewer=pm)
    with pytest.raises(InvalidTransition):
        services.save_timesheet(
            consultant=approved.consultant,
            project=approved.project,
            week_start=MONDAY,
            entries=week_entries(1),
        )


@pytest.mark.parametrize("reviewer_kind", ["other_pm", "owner", "administrator"])
def test_only_the_projects_manager_can_review(submitted, make_user, admin_user, reviewer_kind):
    reviewer = {
        "other_pm": lambda: make_user(User.Role.PROJECT_MANAGER),
        "owner": lambda: submitted.consultant,
        "administrator": lambda: admin_user,
    }[reviewer_kind]()
    with pytest.raises(NotAllowed):
        services.approve_timesheet(timesheet=submitted, reviewer=reviewer)
    with pytest.raises(NotAllowed):
        services.reject_timesheet(timesheet=submitted, reviewer=reviewer, reason="No")
    submitted.refresh_from_db()
    assert submitted.status == Timesheet.Status.SUBMITTED


def test_draft_cannot_be_reviewed(assignment, pm):
    draft = services.save_timesheet(
        consultant=assignment.consultant,
        project=assignment.project,
        week_start=MONDAY,
        entries=week_entries(8),
    )
    with pytest.raises(InvalidTransition):
        services.approve_timesheet(timesheet=draft, reviewer=pm)


def test_rejection_requires_reason_and_allows_correction_and_resubmission(submitted, pm):
    with pytest.raises(BusinessRuleViolation):
        services.reject_timesheet(timesheet=submitted, reviewer=pm, reason="   ")

    rejected = services.reject_timesheet(
        timesheet=submitted, reviewer=pm, reason="Wednesday hours look wrong."
    )
    assert rejected.status == Timesheet.Status.REJECTED
    assert rejected.rejection_reason == "Wednesday hours look wrong."

    resubmitted = services.save_timesheet(
        consultant=rejected.consultant,
        project=rejected.project,
        week_start=MONDAY,
        entries=week_entries(8, 8, 6),
        submit=True,
    )
    assert resubmitted.status == Timesheet.Status.SUBMITTED
    assert resubmitted.rejection_reason == ""
    assert resubmitted.reviewed_by is None


def test_logs_identify_users_by_id_without_personal_data(submitted, pm, caplog):
    with caplog.at_level(logging.INFO, logger="timesheets.services"):
        services.approve_timesheet(timesheet=submitted, reviewer=pm)
    assert f"user_id={pm.pk}" in caplog.text
    assert pm.email not in caplog.text
    assert pm.last_name not in caplog.text
