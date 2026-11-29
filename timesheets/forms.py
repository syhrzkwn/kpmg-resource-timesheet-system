"""Forms for the timesheet web pages.

Forms only check the shape of the input (types, lengths, required fields). Business
rules are enforced by ``timesheets.services`` so they apply to the REST API as well.
"""

from datetime import date, timedelta

from django import forms
from django.utils import timezone

from accounts.models import User

from .models import Project, ProjectAssignment
from .services import EntryInput

DAYS_IN_WEEK = 7
WEEKS_TO_OFFER = 8


def recent_week_starts(count=WEEKS_TO_OFFER, today=None):
    """Return the Mondays of the current week and the previous weeks, newest first."""
    today = today or timezone.localdate()
    this_monday = today - timedelta(days=today.weekday())
    return [this_monday - timedelta(weeks=n) for n in range(count)]


class BootstrapFormMixin:
    """Add Bootstrap CSS classes to every widget so templates can render fields simply."""

    def __init__(self, *args, **kwargs):
        """Initialise the form and style its widgets."""
        super().__init__(*args, **kwargs)
        self.apply_bootstrap_classes()

    def apply_bootstrap_classes(self):
        """Add a Bootstrap class to each widget that does not already have one."""
        for field in self.fields.values():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)


class WeekPickerForm(BootstrapFormMixin, forms.Form):
    """Choose a project and a recent week to record hours for."""

    project = forms.ModelChoiceField(queryset=Project.objects.none())
    week_start = forms.TypedChoiceField(label="Week", coerce=date.fromisoformat)

    def __init__(self, *args, user, **kwargs):
        """Limit the choices to the user's active projects and recent weeks."""
        super().__init__(*args, **kwargs)
        self.fields["project"].queryset = Project.objects.visible_to(user).filter(is_active=True)
        self.fields["week_start"].choices = [
            (monday.isoformat(), f"Week of {monday:%d %b %Y}") for monday in recent_week_starts()
        ]


class WeekEntriesForm(BootstrapFormMixin, forms.Form):
    """Hours and an optional note for each day of one week.

    Fields are generated per day as ``hours_0`` to ``hours_6`` and ``note_0`` to
    ``note_6``, where 0 is Monday. Days left blank or at zero are not recorded.
    """

    def __init__(self, *args, week_start, **kwargs):
        """Build one hours field and one note field for each day of the week."""
        self.week_start = week_start
        super().__init__(*args, **kwargs)
        for i, day in enumerate(self.dates):
            self.fields[f"hours_{i}"] = forms.DecimalField(
                label=f"{day:%A} hours",
                required=False,
                min_value=0,
                max_value=24,
                max_digits=4,
                decimal_places=2,
                widget=forms.NumberInput(attrs={"step": "0.25", "inputmode": "decimal"}),
            )
            self.fields[f"note_{i}"] = forms.CharField(
                label=f"{day:%A} note", required=False, max_length=255
            )
        # The day fields are added after the mixin has run, so style them now.
        self.apply_bootstrap_classes()

    @property
    def dates(self):
        """Return the seven dates of the week, Monday first."""
        return [self.week_start + timedelta(days=i) for i in range(DAYS_IN_WEEK)]

    @property
    def rows(self):
        """Return ``(date, hours_field, note_field)`` for each day, for the template."""
        return [(day, self[f"hours_{i}"], self[f"note_{i}"]) for i, day in enumerate(self.dates)]

    def entries(self):
        """Return the submitted hours as ``EntryInput`` objects, skipping empty days."""
        return [
            EntryInput(
                date=day,
                hours=self.cleaned_data[f"hours_{i}"],
                description=self.cleaned_data[f"note_{i}"],
            )
            for i, day in enumerate(self.dates)
            if self.cleaned_data.get(f"hours_{i}")
        ]

    @staticmethod
    def initial_from(timesheet):
        """Return initial form data from an existing timesheet's entries."""
        initial = {}
        for entry in timesheet.entries.all():
            i = (entry.date - timesheet.week_start).days
            initial[f"hours_{i}"] = entry.hours
            initial[f"note_{i}"] = entry.description
        return initial


class AssignConsultantForm(BootstrapFormMixin, forms.Form):
    """Pick a consultant to assign to a project."""

    consultant = forms.ModelChoiceField(queryset=User.objects.none())

    def __init__(self, *args, project, **kwargs):
        """Offer active consultants who are not already actively assigned to the project."""
        super().__init__(*args, **kwargs)
        # A subquery is used because exclude() across a multi-valued relation does
        # not guarantee that both conditions apply to the same assignment row.
        already_assigned = ProjectAssignment.objects.filter(project=project, is_active=True).values(
            "consultant"
        )
        self.fields["consultant"].queryset = (
            User.objects.filter(role=User.Role.CONSULTANT, is_active=True)
            .exclude(pk__in=already_assigned)
            .order_by("first_name", "last_name")
        )
        self.fields["consultant"].label_from_instance = lambda u: f"{u.get_full_name()} ({u})"


class ReviewForm(BootstrapFormMixin, forms.Form):
    """A Project Manager's decision on a submitted timesheet."""

    APPROVE = "approve"
    REJECT = "reject"

    decision = forms.ChoiceField(choices=[(APPROVE, "Approve"), (REJECT, "Reject")])
    reason = forms.CharField(
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Required when rejecting"}),
    )
