"""Projects, consultant assignments and weekly timesheets."""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

from accounts.models import User


class ProjectQuerySet(models.QuerySet):
    """Query helpers for projects."""

    def visible_to(self, user):
        """Return the projects the given user may see.

        Administrators see every project, Project Managers see the projects they
        manage and Consultants see the projects they are actively assigned to.
        Anonymous and inactive users see nothing.
        """
        if not user.is_authenticated or not user.is_active:
            return self.none()
        if user.is_superuser or user.is_admin_role:
            return self.all()
        if user.is_project_manager:
            return self.filter(manager=user)
        if user.is_consultant:
            # The unique (project, consultant) constraint means this join cannot
            # produce duplicate rows, so distinct() is not needed.
            return self.filter(assignments__consultant=user, assignments__is_active=True)
        return self.none()


class TimesheetQuerySet(models.QuerySet):
    """Query helpers for timesheets."""

    def visible_to(self, user):
        """Return the timesheets the given user may see.

        Administrators see every timesheet. Consultants see their own, including
        drafts. Project Managers see timesheets for the projects they manage, but
        not drafts, which remain private until submitted.
        """
        if not user.is_authenticated or not user.is_active:
            return self.none()
        if user.is_superuser or user.is_admin_role:
            return self.all()
        if user.is_project_manager:
            return self.filter(project__manager=user).exclude(status=TimesheetStatus.DRAFT)
        if user.is_consultant:
            return self.filter(consultant=user)
        return self.none()

    def awaiting_review(self):
        """Return timesheets that have been submitted and not yet reviewed."""
        return self.filter(status=TimesheetStatus.SUBMITTED)

    def with_details(self):
        """Return timesheets with related rows loaded, avoiding N+1 queries in lists."""
        return self.select_related("consultant", "project", "reviewed_by").prefetch_related(
            "entries"
        )


class TimestampedModel(models.Model):
    """Abstract base model that records creation and last-update times."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Project(TimestampedModel):
    """A client engagement run by exactly one Project Manager.

    Consultants are linked through ``ProjectAssignment``, available as
    ``project.consultants``.
    """

    code = models.CharField(max_length=20, unique=True, help_text="Short unique code, e.g. ACME-01")
    name = models.CharField(max_length=200)
    client = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,  # A project must never lose its manager.
        related_name="managed_projects",
        limit_choices_to={"role": User.Role.PROJECT_MANAGER},
    )
    consultants = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through="ProjectAssignment",
        through_fields=("project", "consultant"),
        related_name="assigned_projects",
        blank=True,
    )
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    objects = ProjectQuerySet.as_manager()

    class Meta:
        ordering = ["code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__isnull=True) | Q(end_date__gte=F("start_date")),
                name="project_end_on_or_after_start",
            ),
        ]

    def __str__(self):
        return f"{self.code} – {self.name}"

    def clean(self):
        """Validate that the manager has the Project Manager role.

        Raises:
            ValidationError: If the manager is not a Project Manager.
        """
        super().clean()
        if self.manager_id and self.manager.role != User.Role.PROJECT_MANAGER:
            raise ValidationError({"manager": "The manager must have the Project Manager role."})


class ProjectAssignment(models.Model):
    """A consultant's assignment to a project.

    Assignments are deactivated rather than deleted so that history is kept.
    """

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="assignments")
    consultant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assignments",
        limit_choices_to={"role": User.Role.CONSULTANT},
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",  # No reverse accessor is needed on User.
    )
    assigned_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["project__code", "consultant__email"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "consultant"], name="unique_project_consultant"
            ),
        ]

    def __str__(self):
        return f"{self.consultant} on {self.project.code}"

    def clean(self):
        """Validate that the assigned user has the Consultant role.

        Raises:
            ValidationError: If the user is not a Consultant.
        """
        super().clean()
        if self.consultant_id and self.consultant.role != User.Role.CONSULTANT:
            raise ValidationError({"consultant": "Only consultants can be assigned to projects."})


class TimesheetStatus(models.TextChoices):
    """Approval workflow states of a timesheet."""

    DRAFT = "DRAFT", "Draft"
    SUBMITTED = "SUBMITTED", "Submitted"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"


class Timesheet(TimestampedModel):
    """One consultant's hours on one project for one week (Monday to Sunday)."""

    # TimesheetStatus is defined at module level so that Meta.constraints can
    # reference it. This alias keeps the familiar Timesheet.Status spelling.
    Status = TimesheetStatus

    EDITABLE_STATUSES = (Status.DRAFT, Status.REJECTED)

    consultant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="timesheets"
    )
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="timesheets")
    week_start = models.DateField(help_text="Monday of the timesheet week.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,  # Keep the approval audit trail intact.
        null=True,
        blank=True,
        related_name="reviewed_timesheets",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    objects = TimesheetQuerySet.as_manager()

    class Meta:
        ordering = ["-week_start", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["consultant", "project", "week_start"], name="unique_timesheet_per_week"
            ),
            models.CheckConstraint(
                condition=Q(week_start__iso_week_day=1), name="timesheet_week_starts_monday"
            ),
            models.CheckConstraint(
                condition=Q(status__in=TimesheetStatus.values), name="timesheet_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(status=TimesheetStatus.DRAFT) | Q(submitted_at__isnull=False),
                name="timesheet_submitted_has_submitted_at",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=[TimesheetStatus.APPROVED, TimesheetStatus.REJECTED])
                | Q(reviewed_by__isnull=False, reviewed_at__isnull=False),
                name="timesheet_reviewed_has_reviewer",
            ),
            models.CheckConstraint(
                condition=~Q(status=TimesheetStatus.REJECTED) | ~Q(rejection_reason=""),
                name="timesheet_rejected_has_reason",
            ),
        ]
        indexes = [
            # Supports the review queue query: submitted timesheets for a project.
            models.Index(fields=["project", "status"], name="timesheet_project_status_idx"),
        ]

    def __str__(self):
        return f"{self.consultant} · {self.project.code} · week of {self.week_start:%d %b %Y}"

    @property
    def week_end(self):
        """Return the Sunday that ends the timesheet week."""
        return self.week_start + timedelta(days=6)

    @property
    def is_editable(self) -> bool:
        """Return True if the consultant may still change the entries."""
        return self.status in self.EDITABLE_STATUSES

    @property
    def total_hours(self) -> Decimal:
        """Return the sum of hours across all entries.

        Uses prefetched entries when the queryset was built with
        ``prefetch_related("entries")``, avoiding one query per timesheet.
        """
        return sum((entry.hours for entry in self.entries.all()), Decimal("0"))

    def clean(self):
        """Validate that the week starts on a Monday and the owner is a Consultant.

        Raises:
            ValidationError: If either rule is broken.
        """
        super().clean()
        errors = {}
        if self.week_start and self.week_start.weekday() != 0:
            errors["week_start"] = "The week must start on a Monday."
        if self.consultant_id and self.consultant.role != User.Role.CONSULTANT:
            errors["consultant"] = "Only consultants can own timesheets."
        if errors:
            raise ValidationError(errors)


class TimesheetEntry(models.Model):
    """Hours worked on a single day within a timesheet's week."""

    timesheet = models.ForeignKey(Timesheet, on_delete=models.CASCADE, related_name="entries")
    date = models.DateField()
    hours = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(Decimal("24"))],
    )
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["date"]
        verbose_name_plural = "timesheet entries"
        constraints = [
            models.UniqueConstraint(fields=["timesheet", "date"], name="unique_entry_per_day"),
            models.CheckConstraint(
                condition=Q(hours__gt=0, hours__lte=24), name="entry_hours_between_0_and_24"
            ),
        ]

    def __str__(self):
        return f"{self.date:%a %d %b}: {self.hours}h"

    def clean(self):
        """Validate that the entry date falls within the timesheet's week.

        Raises:
            ValidationError: If the date is outside the week.
        """
        super().clean()
        if self.timesheet_id and self.date:
            ts = self.timesheet
            if not ts.week_start <= self.date <= ts.week_end:
                raise ValidationError(
                    {"date": f"Date must fall within {ts.week_start} to {ts.week_end}."}
                )
