"""URL routes for version 1 of the integration API, mounted at ``/api/v1/``."""

from django.urls import path

from . import views

app_name = "api"

urlpatterns = [
    path("auth/token/", views.ObtainTokenView.as_view(), name="token"),
    path("projects/assigned/", views.AssignedProjectListView.as_view(), name="assigned-projects"),
    path(
        "projects/<int:pk>/timesheets/",
        views.ProjectTimesheetListView.as_view(),
        name="project-timesheets",
    ),
    path("timesheets/", views.TimesheetSubmitView.as_view(), name="timesheet-submit"),
    path(
        "timesheets/<int:pk>/review/", views.TimesheetReviewView.as_view(), name="timesheet-review"
    ),
]
