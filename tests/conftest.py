"""Shared pytest fixtures and factories for users, projects and timesheets."""

from datetime import date
from itertools import count

import pytest
from django.core.cache import cache

from accounts.models import User
from timesheets.models import Project, ProjectAssignment, Timesheet

PASSWORD = "s3cure-Passw0rd!"
MONDAY = date(2026, 11, 23)  # A fixed Monday keeps tests deterministic.

_seq = count(1)


@pytest.fixture(autouse=True)
def _clear_cache():
    """Reset the cache between tests so API rate limits never carry over."""
    cache.clear()


@pytest.fixture
def admin_user(db, django_user_model):
    """Return a superuser.

    Overrides pytest-django's fixture of the same name, which does not set the
    first and last names that this User model requires.
    """
    return django_user_model.objects.create_superuser(
        email="admin@example.com", password="password", first_name="Admin", last_name="User"
    )


@pytest.fixture
def make_user(db):
    """Return a factory that creates a user with the given role.

    Example: ``make_user(User.Role.PROJECT_MANAGER, email="pm@example.com")``.
    """

    def _make(role=User.Role.CONSULTANT, **fields):
        n = next(_seq)
        fields.setdefault("email", f"{role.lower()}{n}@example.com")
        fields.setdefault("first_name", role.title())
        fields.setdefault("last_name", f"User{n}")
        return User.objects.create_user(password=PASSWORD, role=role, **fields)

    return _make


@pytest.fixture
def pm(make_user):
    """Return a Project Manager."""
    return make_user(User.Role.PROJECT_MANAGER)


@pytest.fixture
def consultant(make_user):
    """Return a Consultant."""
    return make_user(User.Role.CONSULTANT)


@pytest.fixture
def make_project(db, pm):
    """Return a factory that creates a project, managed by ``pm`` by default.

    Example: ``make_project(code="ACME-01", manager=other_pm)``.
    """

    def _make(**fields):
        n = next(_seq)
        fields.setdefault("code", f"PRJ-{n:03d}")
        fields.setdefault("name", f"Project {n}")
        fields.setdefault("manager", pm)
        fields.setdefault("start_date", date(2026, 1, 1))
        return Project.objects.create(**fields)

    return _make


@pytest.fixture
def project(make_project):
    """Return a project managed by ``pm``."""
    return make_project()


@pytest.fixture
def assignment(project, consultant, pm):
    """Return an active assignment of ``consultant`` to ``project``."""
    return ProjectAssignment.objects.create(project=project, consultant=consultant, assigned_by=pm)


@pytest.fixture
def timesheet(assignment):
    """Return a draft timesheet for the assigned consultant, for the week of ``MONDAY``."""
    return Timesheet.objects.create(
        consultant=assignment.consultant, project=assignment.project, week_start=MONDAY
    )
