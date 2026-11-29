"""Tests for the Django admin configuration of projects and timesheets."""

import pytest

from timesheets.models import ProjectAssignment

pytestmark = pytest.mark.django_db


def test_admin_pages_render(admin_client, timesheet):
    for url in [
        "/admin/timesheets/project/",
        "/admin/timesheets/project/add/",
        f"/admin/timesheets/project/{timesheet.project_id}/change/",
        "/admin/timesheets/timesheet/",
        f"/admin/timesheets/timesheet/{timesheet.pk}/change/",
    ]:
        assert admin_client.get(url).status_code == 200, url


def test_timesheets_cannot_be_modified_through_admin(admin_client, timesheet):
    """Timesheet status must not be changeable through the admin."""
    url = f"/admin/timesheets/timesheet/{timesheet.pk}/change/"
    response = admin_client.post(url, {"status": "APPROVED"})
    assert response.status_code == 403
    timesheet.refresh_from_db()
    assert timesheet.status == "DRAFT"
    assert admin_client.get("/admin/timesheets/timesheet/add/").status_code == 403


def test_admin_assignment_records_who_assigned(admin_client, admin_user, project, consultant):
    data = {
        "code": project.code,
        "name": project.name,
        "manager": project.manager_id,
        "start_date": "2026-01-01",
        "is_active": "on",
        "assignments-TOTAL_FORMS": "1",
        "assignments-INITIAL_FORMS": "0",
        "assignments-0-consultant": consultant.pk,
        "assignments-0-is_active": "on",
    }
    response = admin_client.post(f"/admin/timesheets/project/{project.pk}/change/", data)
    assert response.status_code == 302, response.context and response.context["errors"]
    assignment = ProjectAssignment.objects.get(project=project, consultant=consultant)
    assert assignment.assigned_by == admin_user
