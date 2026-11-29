"""Tests for the server-rendered pages: authentication, authorization and workflow wiring."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse

from accounts.models import User
from tests.conftest import MONDAY, PASSWORD
from timesheets import services
from timesheets.models import ProjectAssignment, Timesheet
from timesheets.services import EntryInput

pytestmark = pytest.mark.django_db


def week_url(project, week_start=MONDAY):
    return reverse("timesheets:timesheet-week", args=[project.pk, week_start])


def week_form(*hours, submit=False):
    """Return POST data for the weekly form, filling Monday onwards with ``hours``."""
    data = {f"hours_{i}": str(h) for i, h in enumerate(hours)}
    if submit:
        data["submit"] = ""
    return data


@pytest.fixture
def submitted(assignment):
    return services.save_timesheet(
        consultant=assignment.consultant,
        project=assignment.project,
        week_start=MONDAY,
        entries=[EntryInput(date=MONDAY, hours=Decimal("8"))],
        submit=True,
    )


# Authentication ----------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    ["/", "/projects/", "/timesheets/", "/timesheets/log/"],
)
def test_pages_require_login(client, url):
    response = client.get(url)
    assert response.status_code == 302
    assert response.url.startswith(reverse("login"))


def test_sign_in_with_email_and_sign_out(client, consultant):
    response = client.post(
        reverse("login"), {"username": consultant.email.upper(), "password": PASSWORD}
    )
    assert response.status_code == 302
    assert response.url == reverse("timesheets:dashboard")

    response = client.post(reverse("logout"))
    assert response.status_code == 302
    assert response.url == reverse("login")


def test_admin_sign_out_redirects_to_login(admin_client):
    response = admin_client.post("/admin/logout/")
    assert response.status_code == 302
    assert response.url == reverse("login")


@pytest.mark.parametrize("role", [User.Role.ADMIN, User.Role.PROJECT_MANAGER, User.Role.CONSULTANT])
def test_dashboard_renders_for_each_role(client, make_user, assignment, role):
    client.force_login(make_user(role))
    assert client.get(reverse("timesheets:dashboard")).status_code == 200


# Record-level authorization ------------------------------------------------------


def test_consultant_cannot_open_another_consultants_timesheet(client, submitted, make_user):
    other = make_user(User.Role.CONSULTANT)
    ProjectAssignment.objects.create(project=submitted.project, consultant=other)
    client.force_login(other)
    url = reverse("timesheets:timesheet-detail", args=[submitted.pk])
    assert client.get(url).status_code == 404


def test_manager_cannot_open_another_managers_project_or_timesheet(client, submitted, make_user):
    client.force_login(make_user(User.Role.PROJECT_MANAGER))
    assert (
        client.get(reverse("timesheets:project-detail", args=[submitted.project_id])).status_code
        == 404
    )
    assert (
        client.get(reverse("timesheets:timesheet-detail", args=[submitted.pk])).status_code == 404
    )


def test_consultant_cannot_open_week_page_for_unassigned_project(client, consultant, project):
    client.force_login(consultant)
    assert client.get(week_url(project)).status_code == 404


def test_week_page_rejects_a_week_not_starting_on_monday(client, assignment):
    client.force_login(assignment.consultant)
    tuesday = MONDAY + timedelta(days=1)
    assert client.get(week_url(assignment.project, tuesday)).status_code == 404


def test_consultant_cannot_review(client, submitted):
    client.force_login(submitted.consultant)
    url = reverse("timesheets:timesheet-review", args=[submitted.pk])
    assert client.post(url, {"decision": "approve"}).status_code == 403
    submitted.refresh_from_db()
    assert submitted.status == Timesheet.Status.SUBMITTED


# Workflow ------------------------------------------------------------------------


def test_consultant_saves_draft_then_submits_from_week_page(client, assignment):
    client.force_login(assignment.consultant)
    url = week_url(assignment.project)
    assert client.get(url).status_code == 200

    response = client.post(url, week_form(8, 7.5))
    timesheet = Timesheet.objects.get()
    assert response.url == reverse("timesheets:timesheet-detail", args=[timesheet.pk])
    assert timesheet.status == Timesheet.Status.DRAFT

    client.post(url, week_form(8, 8, submit=True))
    timesheet.refresh_from_db()
    assert timesheet.status == Timesheet.Status.SUBMITTED
    assert timesheet.total_hours == 16


def test_business_rule_errors_are_shown_on_the_form(client, assignment, make_project, pm):
    other_project = make_project()
    services.assign_consultant(
        project=other_project, consultant=assignment.consultant, assigned_by=pm
    )
    services.save_timesheet(
        consultant=assignment.consultant,
        project=other_project,
        week_start=MONDAY,
        entries=[EntryInput(date=MONDAY, hours=Decimal("20"))],
    )
    client.force_login(assignment.consultant)
    response = client.post(week_url(assignment.project), week_form(5))
    assert response.status_code == 200
    assert "across all projects would exceed 24" in response.content.decode()
    assert not Timesheet.objects.filter(project=assignment.project).exists()


def test_manager_rejects_then_approves_resubmission(client, submitted, pm):
    review_url = reverse("timesheets:timesheet-review", args=[submitted.pk])
    client.force_login(pm)

    client.post(review_url, {"decision": "reject", "reason": ""})
    submitted.refresh_from_db()
    assert submitted.status == Timesheet.Status.SUBMITTED, "a reason is required to reject"

    client.post(review_url, {"decision": "reject", "reason": "Missing Tuesday."})
    submitted.refresh_from_db()
    assert submitted.status == Timesheet.Status.REJECTED

    client.force_login(submitted.consultant)
    client.post(week_url(submitted.project), week_form(8, 8, submit=True))

    client.force_login(pm)
    client.post(review_url, {"decision": "approve"})
    submitted.refresh_from_db()
    assert submitted.status == Timesheet.Status.APPROVED

    client.force_login(submitted.consultant)
    response = client.get(week_url(submitted.project))
    assert response.status_code == 302, "approved timesheets redirect to the read-only page"


def test_manager_assigns_consultant_from_project_page(client, project, pm, consultant):
    client.force_login(pm)
    url = reverse("timesheets:project-assign", args=[project.pk])
    response = client.post(url, {"consultant": consultant.pk})
    assert response.url == reverse("timesheets:project-detail", args=[project.pk])
    assert ProjectAssignment.objects.filter(
        project=project, consultant=consultant, is_active=True
    ).exists()


def test_every_page_renders_for_its_users(client, submitted, pm, admin_user):
    consultant = submitted.consultant
    project_url = reverse("timesheets:project-detail", args=[submitted.project_id])
    detail_url = reverse("timesheets:timesheet-detail", args=[submitted.pk])
    pages = {
        consultant: [
            reverse("timesheets:project-list"),
            project_url,
            reverse("timesheets:timesheet-list"),
            reverse("timesheets:timesheet-log"),
            detail_url,
        ],
        pm: [
            reverse("timesheets:project-list"),
            project_url,
            reverse("timesheets:timesheet-list") + "?status=SUBMITTED",
            detail_url,
        ],
        admin_user: [reverse("timesheets:project-list"), detail_url],
    }
    for user, urls in pages.items():
        client.force_login(user)
        for url in urls:
            response = client.get(url)
            assert response.status_code == 200, (user.role, url)
    client.force_login(pm)
    assert b"Approve" in client.get(detail_url).content
