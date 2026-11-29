"""Tests for record-level authorization: which projects and timesheets each role can see."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone

from accounts.models import User
from tests.conftest import MONDAY
from timesheets.models import Project, ProjectAssignment, Timesheet

pytestmark = pytest.mark.django_db


@pytest.fixture
def world(make_user, make_project):
    """Build two projects with different managers and a consultant on each."""
    pm_a = make_user(User.Role.PROJECT_MANAGER)
    pm_b = make_user(User.Role.PROJECT_MANAGER)
    alice = make_user(User.Role.CONSULTANT)
    bob = make_user(User.Role.CONSULTANT)
    project_a = make_project(manager=pm_a)
    project_b = make_project(manager=pm_b)
    ProjectAssignment.objects.create(project=project_a, consultant=alice)
    ProjectAssignment.objects.create(project=project_b, consultant=bob)
    # Alice used to work on project B but has been unassigned.
    ProjectAssignment.objects.create(project=project_b, consultant=alice, is_active=False)

    alice_draft = Timesheet.objects.create(consultant=alice, project=project_a, week_start=MONDAY)
    alice_submitted = Timesheet.objects.create(
        consultant=alice,
        project=project_a,
        week_start=MONDAY - timedelta(days=7),
        status=Timesheet.Status.SUBMITTED,
        submitted_at=timezone.now(),
    )
    bob_submitted = Timesheet.objects.create(
        consultant=bob,
        project=project_b,
        week_start=MONDAY,
        status=Timesheet.Status.SUBMITTED,
        submitted_at=timezone.now(),
    )
    return SimpleNamespace(
        pm_a=pm_a,
        pm_b=pm_b,
        alice=alice,
        project_a=project_a,
        project_b=project_b,
        alice_draft=alice_draft,
        alice_submitted=alice_submitted,
        bob_submitted=bob_submitted,
    )


def test_project_visibility_by_role(world, admin_user):
    assert set(Project.objects.visible_to(world.alice)) == {world.project_a}
    assert set(Project.objects.visible_to(world.pm_a)) == {world.project_a}
    assert set(Project.objects.visible_to(admin_user)) == {world.project_a, world.project_b}
    assert not Project.objects.visible_to(AnonymousUser()).exists()


def test_consultant_sees_only_own_timesheets_including_drafts(world):
    assert set(Timesheet.objects.visible_to(world.alice)) == {
        world.alice_draft,
        world.alice_submitted,
    }


def test_project_manager_sees_submitted_timesheets_of_own_projects_only(world):
    assert set(Timesheet.objects.visible_to(world.pm_a)) == {world.alice_submitted}
    assert set(Timesheet.objects.visible_to(world.pm_b)) == {world.bob_submitted}


def test_inactive_user_sees_nothing(world):
    alice = world.alice
    alice.is_active = False
    alice.save()
    assert not Project.objects.visible_to(alice).exists()
    assert not Timesheet.objects.visible_to(alice).exists()
