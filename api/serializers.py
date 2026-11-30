"""Request and response serializers for the integration API.

Input serializers validate only the shape of a request (types, formats, required
fields). Business rules are applied by ``timesheets.services``, exactly as for the
web pages. Output serializers define the stable JSON contract for API clients.
"""

from django.contrib.auth import authenticate
from rest_framework import serializers

from timesheets.models import Project, Timesheet, TimesheetEntry
from timesheets.services import EntryInput

# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


class PersonSerializer(serializers.Serializer):
    """A user as shown to API clients: identifier and display name only."""

    id = serializers.IntegerField()
    name = serializers.CharField(source="get_full_name")


class ProjectSummarySerializer(serializers.ModelSerializer):
    """A project reference embedded in other resources."""

    class Meta:
        model = Project
        fields = ["id", "code", "name"]


class ProjectSerializer(serializers.ModelSerializer):
    """A project with its manager and dates."""

    manager = PersonSerializer()

    class Meta:
        model = Project
        fields = ["id", "code", "name", "client", "manager", "start_date", "end_date"]


class TimesheetEntrySerializer(serializers.ModelSerializer):
    """Hours recorded for one day."""

    class Meta:
        model = TimesheetEntry
        fields = ["date", "hours", "description"]


class TimesheetSerializer(serializers.ModelSerializer):
    """A weekly timesheet with its entries and approval details."""

    project = ProjectSummarySerializer()
    consultant = PersonSerializer()
    reviewed_by = PersonSerializer(allow_null=True)
    week_end = serializers.DateField()
    total_hours = serializers.DecimalField(max_digits=5, decimal_places=2)
    entries = TimesheetEntrySerializer(many=True)

    class Meta:
        model = Timesheet
        fields = [
            "id",
            "project",
            "consultant",
            "week_start",
            "week_end",
            "status",
            "total_hours",
            "entries",
            "submitted_at",
            "reviewed_by",
            "reviewed_at",
            "rejection_reason",
        ]


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------


class TokenRequestSerializer(serializers.Serializer):
    """Credentials exchanged for an API token."""

    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False, write_only=True)

    def validate(self, attrs):
        """Authenticate the credentials and attach the user.

        Raises:
            ValidationError: If the credentials are wrong or the account is inactive.
        """
        user = authenticate(
            request=self.context.get("request"),
            email=attrs["email"],
            password=attrs["password"],
        )
        if user is None:
            raise serializers.ValidationError(
                "Unable to sign in with the provided credentials.", code="authorization"
            )
        attrs["user"] = user
        return attrs


class EntryInputSerializer(serializers.Serializer):
    """One day of hours in a timesheet submission."""

    date = serializers.DateField()
    hours = serializers.DecimalField(max_digits=4, decimal_places=2)
    description = serializers.CharField(max_length=255, required=False, default="")


class TimesheetSubmissionSerializer(serializers.Serializer):
    """Request body for creating or replacing a week's timesheet.

    Example::

        {
            "project": 3,
            "week_start": "2026-11-23",
            "entries": [{"date": "2026-11-23", "hours": "8.00", "description": "Workshop"}],
            "submit": true
        }
    """

    project = serializers.PrimaryKeyRelatedField(queryset=Project.objects.none())
    week_start = serializers.DateField()
    entries = EntryInputSerializer(many=True, max_length=7)
    submit = serializers.BooleanField(default=True)

    def __init__(self, *args, **kwargs):
        """Limit ``project`` to projects visible to the requesting user.

        Projects the user cannot see are reported as not existing, so the API does
        not reveal which projects exist.
        """
        super().__init__(*args, **kwargs)
        user = self.context["request"].user
        self.fields["project"].queryset = Project.objects.visible_to(user)

    def entry_inputs(self):
        """Return the validated entries as service-layer ``EntryInput`` objects."""
        return [EntryInput(**entry) for entry in self.validated_data["entries"]]


class ReviewSerializer(serializers.Serializer):
    """Request body for a Project Manager's decision on a timesheet."""

    APPROVE = "approve"
    REJECT = "reject"

    decision = serializers.ChoiceField(choices=[APPROVE, REJECT])
    reason = serializers.CharField(max_length=1000, required=False, default="", allow_blank=True)
