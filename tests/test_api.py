"""Tests for the REST integration API: authentication, authorization, validation and errors."""

from datetime import timedelta

import pytest
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.models import User
from tests.conftest import MONDAY, PASSWORD
from timesheets import services
from timesheets.models import ProjectAssignment, Timesheet

pytestmark = pytest.mark.django_db

TOKEN_URL = "/api/v1/auth/token/"
ASSIGNED_URL = "/api/v1/projects/assigned/"
SUBMIT_URL = "/api/v1/timesheets/"


def api_client(user=None):
    """Return an API client, authenticated with the user's token if given."""
    client = APIClient()
    if user is not None:
        token, _ = Token.objects.get_or_create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return client


def review_url(timesheet):
    return f"/api/v1/timesheets/{timesheet.pk}/review/"


def submission(project, hours=("8.00", "7.50"), **overrides):
    body = {
        "project": project.pk,
        "week_start": MONDAY.isoformat(),
        "entries": [
            {"date": (MONDAY + timedelta(days=i)).isoformat(), "hours": h}
            for i, h in enumerate(hours)
        ],
    }
    return {**body, **overrides}


def assert_error(response, status_code, code):
    assert response.status_code == status_code, response.content
    error = response.json()["error"]
    assert error["code"] == code
    assert error["message"]
    return error


@pytest.fixture
def submitted(assignment):
    response = api_client(assignment.consultant).post(
        SUBMIT_URL, submission(assignment.project), format="json"
    )
    assert response.status_code == 201
    return Timesheet.objects.get(pk=response.json()["id"])


# Authentication -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "url"),
    [("get", ASSIGNED_URL), ("post", SUBMIT_URL), ("post", "/api/v1/timesheets/1/review/")],
)
def test_requests_without_a_token_get_401_not_a_login_redirect(method, url):
    response = getattr(api_client(), method)(url)
    assert_error(response, 401, "not_authenticated")
    assert response["WWW-Authenticate"] == "Token"


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/api/v1/projects/assigned"),
        ("get", "/api/v1/projects/1/timesheets"),
        ("post", "/api/v1/timesheets"),
        ("post", "/api/v1/timesheets/1/review"),
    ],
)
def test_routes_resolve_without_trailing_slash_instead_of_redirecting(method, url):
    # Django's APPEND_SLASH would redirect these (and crash on POST, since a redirect
    # cannot carry the request body), so the view must answer directly.
    response = getattr(api_client(), method)(url)
    assert_error(response, 401, "not_authenticated")


def test_token_is_issued_without_trailing_slash(consultant):
    response = api_client().post(
        TOKEN_URL.rstrip("/"), {"email": consultant.email, "password": PASSWORD}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["token"] == Token.objects.get(user=consultant).key


def test_invalid_token_is_rejected():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Token not-a-real-token")
    assert_error(client.get(ASSIGNED_URL), 401, "authentication_failed")


def test_token_is_issued_for_valid_credentials_only(consultant):
    client = api_client()
    response = client.post(
        TOKEN_URL, {"email": consultant.email.upper(), "password": PASSWORD}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["token"] == Token.objects.get(user=consultant).key

    response = client.post(
        TOKEN_URL, {"email": consultant.email, "password": "wrong"}, format="json"
    )
    assert_error(response, 400, "validation_error")


def test_token_endpoint_is_rate_limited(consultant):
    client = api_client()
    for _ in range(10):
        client.post(TOKEN_URL, {"email": consultant.email, "password": "wrong"}, format="json")
    response = client.post(
        TOKEN_URL, {"email": consultant.email, "password": "wrong"}, format="json"
    )
    assert_error(response, 429, "throttled")
    assert "Retry-After" in response


# Assigned projects ----------------------------------------------------------------


def test_consultant_lists_only_active_assigned_projects(assignment, make_project):
    make_project()  # Not assigned.
    inactive = make_project(is_active=False)
    ProjectAssignment.objects.create(project=inactive, consultant=assignment.consultant)

    response = api_client(assignment.consultant).get(ASSIGNED_URL)
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    project = body["results"][0]
    assert project["code"] == assignment.project.code
    assert project["manager"] == {
        "id": assignment.project.manager_id,
        "name": assignment.project.manager.get_full_name(),
    }


def test_project_manager_cannot_use_consultant_endpoints(pm, project):
    client = api_client(pm)
    assert_error(client.get(ASSIGNED_URL), 403, "permission_denied")
    assert_error(
        client.post(SUBMIT_URL, submission(project), format="json"), 403, "permission_denied"
    )


# Submitting timesheets ------------------------------------------------------------


def test_consultant_submits_a_timesheet(assignment):
    response = api_client(assignment.consultant).post(
        SUBMIT_URL, submission(assignment.project), format="json"
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "SUBMITTED"
    assert body["total_hours"] == "15.50"
    assert [e["hours"] for e in body["entries"]] == ["8.00", "7.50"]


def test_saving_a_draft_then_resubmitting_returns_200(assignment):
    client = api_client(assignment.consultant)
    first = client.post(SUBMIT_URL, submission(assignment.project, submit=False), format="json")
    assert first.status_code == 201
    assert first.json()["status"] == "DRAFT"

    second = client.post(SUBMIT_URL, submission(assignment.project, hours=("4",)), format="json")
    assert second.status_code == 200
    assert second.json()["status"] == "SUBMITTED"
    assert second.json()["total_hours"] == "4.00"


def test_malformed_request_returns_field_level_details(assignment):
    body = submission(assignment.project)
    body["entries"][0]["hours"] = "eight"
    del body["week_start"]
    response = api_client(assignment.consultant).post(SUBMIT_URL, body, format="json")
    error = assert_error(response, 400, "validation_error")
    assert "week_start" in error["details"]
    assert "hours" in error["details"]["entries"]["0"]  # Keyed by the failing item's index.


def test_business_rule_violation_returns_400(assignment):
    response = api_client(assignment.consultant).post(
        SUBMIT_URL, submission(assignment.project, hours=("25",)), format="json"
    )
    error = assert_error(response, 400, "business_rule_violation")
    assert error["details"] == {"entries": [error["message"]]}


def test_projects_the_consultant_cannot_see_are_reported_as_missing(consultant, project):
    response = api_client(consultant).post(SUBMIT_URL, submission(project), format="json")
    error = assert_error(response, 400, "validation_error")
    assert "project" in error["details"]


def test_resubmitting_an_approved_timesheet_returns_409(submitted, pm):
    services.approve_timesheet(timesheet=submitted, reviewer=pm)
    response = api_client(submitted.consultant).post(
        SUBMIT_URL, submission(submitted.project), format="json"
    )
    assert_error(response, 409, "invalid_transition")


# Reviewing timesheets -------------------------------------------------------------


def test_project_manager_approves_through_the_api(submitted, pm):
    response = api_client(pm).post(review_url(submitted), {"decision": "approve"}, format="json")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "APPROVED"
    assert body["reviewed_by"]["id"] == pm.pk


def test_rejection_without_a_reason_returns_400(submitted, pm):
    response = api_client(pm).post(review_url(submitted), {"decision": "reject"}, format="json")
    assert_error(response, 400, "business_rule_violation")
    submitted.refresh_from_db()
    assert submitted.status == Timesheet.Status.SUBMITTED


def test_reviewing_twice_returns_409(submitted, pm):
    client = api_client(pm)
    client.post(review_url(submitted), {"decision": "approve"}, format="json")
    response = client.post(
        review_url(submitted), {"decision": "reject", "reason": "Too late"}, format="json"
    )
    assert_error(response, 409, "invalid_transition")


def test_other_project_managers_get_404(submitted, make_user):
    other_pm = make_user(User.Role.PROJECT_MANAGER)
    response = api_client(other_pm).post(
        review_url(submitted), {"decision": "approve"}, format="json"
    )
    assert_error(response, 404, "not_found")


def test_consultants_cannot_review_their_own_timesheets(submitted):
    response = api_client(submitted.consultant).post(
        review_url(submitted), {"decision": "approve"}, format="json"
    )
    assert_error(response, 403, "permission_denied")


# Project timesheets ---------------------------------------------------------------


def test_project_manager_lists_project_timesheets_filtered_by_status(submitted, pm):
    url = f"/api/v1/projects/{submitted.project_id}/timesheets/"
    client = api_client(pm)
    assert client.get(url).json()["count"] == 1
    assert client.get(url, {"status": "APPROVED"}).json()["count"] == 0
    assert client.get(url, {"status": "SUBMITTED"}).json()["results"][0]["id"] == submitted.pk


def test_project_timesheets_of_another_project_are_not_found(submitted, make_user):
    other_pm = make_user(User.Role.PROJECT_MANAGER)
    url = f"/api/v1/projects/{submitted.project_id}/timesheets/"
    assert_error(api_client(other_pm).get(url), 404, "not_found")


# Failure handling -----------------------------------------------------------------


def test_unexpected_errors_return_generic_json_500_and_are_logged(assignment, monkeypatch, caplog):
    def explode(**kwargs):
        raise RuntimeError("database password is hunter2")

    monkeypatch.setattr(services, "save_timesheet", explode)
    response = api_client(assignment.consultant).post(
        SUBMIT_URL, submission(assignment.project), format="json"
    )
    error = assert_error(response, 500, "server_error")
    assert "hunter2" not in response.content.decode(), "internal details must not leak"
    assert error["message"] == "An unexpected error occurred."
    assert "Unhandled API error" in caplog.text


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/api/v1/nope/"),
        ("post", "/api/v1/nope"),
        ("delete", "/api/v1/timesheets/abc/review/"),
        ("options", "/api/v2/projects/assigned/"),
        ("get", "/api/"),
        ("get", "/api"),
    ],
)
def test_unknown_api_paths_return_json_404_without_needing_a_token(method, url):
    response = getattr(api_client(), method)(url)
    assert_error(response, 404, "not_found")
    assert response["Content-Type"] == "application/json"


def test_unknown_api_paths_are_rate_limited():
    # Uses the default anonymous limit of 60 requests a minute.
    client = api_client()
    for _ in range(60):
        client.get("/api/v1/nope/")
    assert_error(client.get("/api/v1/nope/"), 429, "throttled")
