"""Business operations for project assignments and the timesheet workflow.

This module is the single home for workflow rules: who may perform an action and
whether it is valid in the record's current state. Template views and REST API
views both call these functions rather than modifying models directly, so the
rules are enforced identically whichever interface is used.

Invariants that involve a single row (for example, hours between 0 and 24) are
also enforced by database constraints declared on the models.

Status workflow::

    DRAFT ──submit──> SUBMITTED ──approve──> APPROVED (locked)
      ^                   │
      │                   └──reject───> REJECTED
      └───────── edit and resubmit ────────┘
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounts.models import User

from .exceptions import BusinessRuleViolation, InvalidTransition, NotAllowed
from .models import ProjectAssignment, Timesheet, TimesheetEntry

logger = logging.getLogger(__name__)

MAX_HOURS_PER_DAY = Decimal("24")


@dataclass(frozen=True)
class EntryInput:
    """Hours for one day, as supplied by a form or an API request."""

    date: date
    hours: Decimal
    description: str = ""


def _not_allowed(message, *, user, action):
    """Log a denied action and return the exception for the caller to raise."""
    # Log identifiers only, never names or email addresses.
    logger.warning("Denied %s for user_id=%s: %s", action, user.pk, message)
    return NotAllowed(message)


def _is_admin(user):
    return user.is_superuser or user.is_admin_role


def _has_active_assignment(consultant, project):
    return ProjectAssignment.objects.filter(
        project=project, consultant=consultant, is_active=True
    ).exists()


# ---------------------------------------------------------------------------
# Assignments
# ---------------------------------------------------------------------------


@transaction.atomic
def assign_consultant(*, project, consultant, assigned_by):
    """Assign a consultant to a project, reactivating a previous assignment if any.

    Args:
        project: The project to assign to.
        consultant: The user to assign. Must be an active Consultant.
        assigned_by: The acting user. Must be the project's manager or an
            Administrator.

    Returns:
        The active ``ProjectAssignment``.

    Raises:
        NotAllowed: If ``assigned_by`` may not manage this project's team.
        BusinessRuleViolation: If the project is inactive, the user is not an
            active Consultant, or the consultant is already assigned.
    """
    if not (_is_admin(assigned_by) or project.manager_id == assigned_by.pk):
        raise _not_allowed(
            "Only the project's manager can assign consultants.",
            user=assigned_by,
            action="assign_consultant",
        )
    if not project.is_active:
        raise BusinessRuleViolation("Consultants cannot be assigned to an inactive project.")
    if not (consultant.is_active and consultant.role == User.Role.CONSULTANT):
        raise BusinessRuleViolation(
            "Only active consultants can be assigned to projects.", field="consultant"
        )

    assignment, created = ProjectAssignment.objects.select_for_update().get_or_create(
        project=project,
        consultant=consultant,
        defaults={"assigned_by": assigned_by},
    )
    if not created:
        if assignment.is_active:
            raise BusinessRuleViolation(
                "This consultant is already assigned to the project.", field="consultant"
            )
        assignment.is_active = True
        assignment.assigned_by = assigned_by
        assignment.save(update_fields=["is_active", "assigned_by"])

    logger.info(
        "Assignment %s: consultant_id=%s project_id=%s by user_id=%s",
        "created" if created else "reactivated",
        consultant.pk,
        project.pk,
        assigned_by.pk,
    )
    return assignment


# ---------------------------------------------------------------------------
# Timesheet entry and submission
# ---------------------------------------------------------------------------


def _validate_entries(*, consultant, project, week_start, entries):
    """Check entry dates and hours against the week, the project and the daily limit.

    Raises:
        BusinessRuleViolation: On the first rule that is broken.
    """
    week_end = week_start + timedelta(days=6)
    today = timezone.localdate()
    seen_dates = set()

    for entry in entries:
        if entry.date in seen_dates:
            raise BusinessRuleViolation(f"{entry.date} appears more than once.", field="entries")
        seen_dates.add(entry.date)

        if not week_start <= entry.date <= week_end:
            raise BusinessRuleViolation(
                f"{entry.date} is outside the week {week_start} to {week_end}.", field="entries"
            )
        if entry.date > today:
            raise BusinessRuleViolation(
                f"Hours cannot be logged for a future date ({entry.date}).", field="entries"
            )
        if entry.date < project.start_date or (project.end_date and entry.date > project.end_date):
            raise BusinessRuleViolation(
                f"{entry.date} is outside the project's dates.", field="entries"
            )
        if not Decimal("0") < entry.hours <= MAX_HOURS_PER_DAY:
            raise BusinessRuleViolation(
                f"Hours on {entry.date} must be more than 0 and at most 24.", field="entries"
            )
        if entry.hours.as_tuple().exponent < -2:
            raise BusinessRuleViolation(
                f"Hours on {entry.date} can have at most 2 decimal places.", field="entries"
            )

    # A consultant cannot work more than 24 hours in a day across all projects.
    # This spans several timesheets, so it cannot be a database constraint.
    other_hours = defaultdict(
        Decimal,
        TimesheetEntry.objects.filter(timesheet__consultant=consultant, date__in=seen_dates)
        .exclude(timesheet__project=project, timesheet__week_start=week_start)
        .values_list("date")
        .annotate(total=Sum("hours")),
    )
    for entry in entries:
        if other_hours[entry.date] + entry.hours > MAX_HOURS_PER_DAY:
            raise BusinessRuleViolation(
                f"Total hours on {entry.date} across all projects would exceed 24.",
                field="entries",
            )


@transaction.atomic
def save_timesheet(*, consultant, project, week_start, entries, submit=False):
    """Create or update a consultant's timesheet for one project and week.

    The supplied entries replace any existing ones. The timesheet must be in an
    editable status (draft or rejected).

    Args:
        consultant: The acting user, who owns the timesheet.
        project: The project the hours are for.
        week_start: The Monday that starts the week.
        entries: Iterable of ``EntryInput``, at most one per day.
        submit: If True, also submit the timesheet for approval in the same
            transaction.

    Returns:
        The saved ``Timesheet``.

    Raises:
        NotAllowed: If the user is not a Consultant actively assigned to the project.
        BusinessRuleViolation: If the week or any entry breaks a rule.
        InvalidTransition: If the timesheet is already submitted or approved.
    """
    entries = list(entries)
    if not consultant.is_consultant:
        raise _not_allowed(
            "Only consultants can record timesheets.", user=consultant, action="save_timesheet"
        )
    if not _has_active_assignment(consultant, project):
        raise _not_allowed(
            "You are not assigned to this project.", user=consultant, action="save_timesheet"
        )
    if not project.is_active:
        raise BusinessRuleViolation("Hours cannot be logged on an inactive project.")
    if week_start.weekday() != 0:
        raise BusinessRuleViolation("The week must start on a Monday.", field="week_start")

    _validate_entries(
        consultant=consultant, project=project, week_start=week_start, entries=entries
    )

    # Lock the row so that a concurrent review cannot interleave with this edit.
    timesheet, created = Timesheet.objects.select_for_update().get_or_create(
        consultant=consultant, project=project, week_start=week_start
    )
    if not timesheet.is_editable:
        raise InvalidTransition(
            f"A {timesheet.get_status_display().lower()} timesheet can no longer be edited."
        )

    timesheet.entries.all().delete()
    TimesheetEntry.objects.bulk_create(
        TimesheetEntry(timesheet=timesheet, date=e.date, hours=e.hours, description=e.description)
        for e in entries
    )
    timesheet.save(update_fields=["updated_at"])
    logger.info(
        "Timesheet %s %s by user_id=%s",
        timesheet.pk,
        "created" if created else "updated",
        consultant.pk,
    )

    if submit:
        timesheet = submit_timesheet(timesheet=timesheet, submitted_by=consultant)
    return timesheet


@transaction.atomic
def submit_timesheet(*, timesheet, submitted_by):
    """Submit a draft or rejected timesheet to the project's manager for approval.

    Any previous rejection details are cleared on resubmission.

    Args:
        timesheet: The timesheet to submit.
        submitted_by: The acting user. Must own the timesheet.

    Returns:
        The submitted ``Timesheet``.

    Raises:
        NotAllowed: If the user does not own the timesheet or is no longer
            assigned to the project.
        InvalidTransition: If the timesheet is not a draft or rejected.
        BusinessRuleViolation: If the timesheet has no entries.
    """
    timesheet = Timesheet.objects.select_for_update().get(pk=timesheet.pk)
    if timesheet.consultant_id != submitted_by.pk:
        raise _not_allowed(
            "You can only submit your own timesheets.",
            user=submitted_by,
            action="submit_timesheet",
        )
    if not _has_active_assignment(submitted_by, timesheet.project):
        raise _not_allowed(
            "You are no longer assigned to this project.",
            user=submitted_by,
            action="submit_timesheet",
        )
    if not timesheet.is_editable:
        raise InvalidTransition(
            f"A {timesheet.get_status_display().lower()} timesheet cannot be submitted."
        )
    if not timesheet.entries.exists():
        raise BusinessRuleViolation("Add at least one day's hours before submitting.")

    timesheet.status = Timesheet.Status.SUBMITTED
    timesheet.submitted_at = timezone.now()
    timesheet.reviewed_by = None
    timesheet.reviewed_at = None
    timesheet.rejection_reason = ""
    timesheet.save(
        update_fields=[
            "status",
            "submitted_at",
            "reviewed_by",
            "reviewed_at",
            "rejection_reason",
            "updated_at",
        ]
    )
    logger.info("Timesheet %s submitted by user_id=%s", timesheet.pk, submitted_by.pk)
    return timesheet


# ---------------------------------------------------------------------------
# Review
# ---------------------------------------------------------------------------


def _lock_for_review(timesheet, reviewer, action):
    """Lock a submitted timesheet and check the reviewer may act on it.

    Returns:
        A fresh, row-locked copy of the timesheet.

    Raises:
        NotAllowed: If the reviewer is not the project's manager.
        InvalidTransition: If the timesheet is not awaiting review.
    """
    # select_for_update() blocks a second reviewer until this transaction ends,
    # so two simultaneous decisions on one timesheet cannot both succeed.
    timesheet = Timesheet.objects.select_for_update().select_related("project").get(pk=timesheet.pk)
    if not (reviewer.is_project_manager and timesheet.project.manager_id == reviewer.pk):
        raise _not_allowed(
            "Only the project's manager can review its timesheets.", user=reviewer, action=action
        )
    if timesheet.status != Timesheet.Status.SUBMITTED:
        raise InvalidTransition(
            f"Only submitted timesheets can be reviewed; this one is "
            f"{timesheet.get_status_display().lower()}."
        )
    return timesheet


def _record_review(timesheet, reviewer, status, reason=""):
    timesheet.status = status
    timesheet.reviewed_by = reviewer
    timesheet.reviewed_at = timezone.now()
    timesheet.rejection_reason = reason
    timesheet.save(
        update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason", "updated_at"]
    )
    logger.info(
        "Timesheet %s %s by user_id=%s",
        timesheet.pk,
        timesheet.get_status_display().lower(),
        reviewer.pk,
    )
    return timesheet


@transaction.atomic
def approve_timesheet(*, timesheet, reviewer):
    """Approve a submitted timesheet. Approved timesheets are locked.

    Args:
        timesheet: The timesheet to approve.
        reviewer: The acting user. Must be the project's manager.

    Returns:
        The approved ``Timesheet``.

    Raises:
        NotAllowed: If the reviewer is not the project's manager.
        InvalidTransition: If the timesheet is not awaiting review.
    """
    timesheet = _lock_for_review(timesheet, reviewer, "approve_timesheet")
    return _record_review(timesheet, reviewer, Timesheet.Status.APPROVED)


@transaction.atomic
def reject_timesheet(*, timesheet, reviewer, reason):
    """Reject a submitted timesheet so the consultant can correct and resubmit it.

    Args:
        timesheet: The timesheet to reject.
        reviewer: The acting user. Must be the project's manager.
        reason: Explanation shown to the consultant. Required.

    Returns:
        The rejected ``Timesheet``.

    Raises:
        BusinessRuleViolation: If no reason is given.
        NotAllowed: If the reviewer is not the project's manager.
        InvalidTransition: If the timesheet is not awaiting review.
    """
    reason = (reason or "").strip()
    if not reason:
        raise BusinessRuleViolation("A reason is required to reject a timesheet.", field="reason")
    timesheet = _lock_for_review(timesheet, reviewer, "reject_timesheet")
    return _record_review(timesheet, reviewer, Timesheet.Status.REJECTED, reason)
