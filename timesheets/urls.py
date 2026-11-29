"""URL routes for the timesheet web pages."""

from datetime import date

from django.urls import path, register_converter

from . import views


class IsoDateConverter:
    """Match a date in ``YYYY-MM-DD`` form and convert it to ``datetime.date``.

    An impossible date such as 2026-02-30 raises ValueError, which Django treats as
    "no match", so the request returns 404.
    """

    regex = r"\d{4}-\d{2}-\d{2}"

    def to_python(self, value):
        """Convert the URL segment to a date."""
        return date.fromisoformat(value)

    def to_url(self, value):
        """Convert a date to its URL segment."""
        return value.isoformat()


register_converter(IsoDateConverter, "isodate")

app_name = "timesheets"

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("projects/", views.ProjectListView.as_view(), name="project-list"),
    path("projects/<int:pk>/", views.ProjectDetailView.as_view(), name="project-detail"),
    path("projects/<int:pk>/assign/", views.AssignConsultantView.as_view(), name="project-assign"),
    path("timesheets/", views.TimesheetListView.as_view(), name="timesheet-list"),
    path("timesheets/log/", views.LogTimeView.as_view(), name="timesheet-log"),
    path(
        "timesheets/week/<int:project_id>/<isodate:week_start>/",
        views.TimesheetWeekView.as_view(),
        name="timesheet-week",
    ),
    path("timesheets/<int:pk>/", views.TimesheetDetailView.as_view(), name="timesheet-detail"),
    path(
        "timesheets/<int:pk>/submit/", views.SubmitTimesheetView.as_view(), name="timesheet-submit"
    ),
    path(
        "timesheets/<int:pk>/review/", views.ReviewTimesheetView.as_view(), name="timesheet-review"
    ),
]
