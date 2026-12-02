"""URL routes for version 1 of the integration API, mounted at ``/api/v1/``.

Every route also answers without its trailing slash. Otherwise Django's
``APPEND_SLASH`` would redirect such requests, which API clients handle poorly and
which fails outright for ``POST`` because a redirect cannot carry the request body.
"""

from django.urls import path

from . import views

app_name = "api"


def slash_optional(route, view, name):
    """Return routes for ``route`` both with and without its trailing slash.

    Only the slashed form is named, so ``reverse()`` keeps producing the canonical
    URL documented in the README.

    Args:
        route: A ``path()`` route string ending in ``/``.
        view: The view callable to serve.
        name: The URL name for the canonical, slashed route.

    Returns:
        A list of two URL patterns, to be unpacked into ``urlpatterns``.
    """
    return [path(route, view, name=name), path(route.removesuffix("/"), view)]


urlpatterns = [
    *slash_optional("auth/token/", views.ObtainTokenView.as_view(), "token"),
    *slash_optional(
        "projects/assigned/", views.AssignedProjectListView.as_view(), "assigned-projects"
    ),
    *slash_optional(
        "projects/<int:pk>/timesheets/",
        views.ProjectTimesheetListView.as_view(),
        "project-timesheets",
    ),
    *slash_optional("timesheets/", views.TimesheetSubmitView.as_view(), "timesheet-submit"),
    *slash_optional(
        "timesheets/<int:pk>/review/", views.TimesheetReviewView.as_view(), "timesheet-review"
    ),
]
