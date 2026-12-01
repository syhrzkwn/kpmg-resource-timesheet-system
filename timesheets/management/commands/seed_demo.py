"""Create demonstration users, projects, assignments and timesheets.

Run ``python manage.py seed_demo`` after migrating. The data is created through
``timesheets.services``, so it obeys the same business rules as the application.
Timesheet weeks are relative to today, so the demo always shows recent activity.
"""

import os
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from timesheets import services
from timesheets.models import Project, ProjectAssignment, Timesheet
from timesheets.services import EntryInput

DEFAULT_PASSWORD = "demo-pass-2026"

# (email, first name, last name, role, is_superuser)
USERS = [
    ("superuser@example.com", "Super", "User", User.Role.ADMIN, True),
    ("admin@example.com", "Nadia", "Admin", User.Role.ADMIN, False),
    ("aisha.rahman@example.com", "Aisha", "Rahman", User.Role.PROJECT_MANAGER, False),
    ("daniel.tan@example.com", "Daniel", "Tan", User.Role.PROJECT_MANAGER, False),
    ("farah.lim@example.com", "Farah", "Lim", User.Role.CONSULTANT, False),
    ("ravi.kumar@example.com", "Ravi", "Kumar", User.Role.CONSULTANT, False),
    ("mei.wong@example.com", "Mei", "Wong", User.Role.CONSULTANT, False),
    ("adam.hassan@example.com", "Adam", "Hassan", User.Role.CONSULTANT, False),
]

# (code, name, client, manager email, consultant emails)
PROJECTS = [
    (
        "ACME-ERP",
        "ERP Rollout",
        "Acme Retail",
        "aisha.rahman@example.com",
        ["farah.lim@example.com", "ravi.kumar@example.com"],
    ),
    (
        "NOVA-AUDIT",
        "Audit Analytics",
        "Nova Bank",
        "aisha.rahman@example.com",
        ["farah.lim@example.com"],
    ),
    (
        "ORBIT-CLOUD",
        "Cloud Migration",
        "Orbit Logistics",
        "daniel.tan@example.com",
        ["mei.wong@example.com", "adam.hassan@example.com"],
    ),
]

# (consultant, project, weeks ago, daily hours Mon-Fri, outcome, rejection reason)
TIMESHEETS = [
    ("farah.lim@example.com", "ACME-ERP", 3, [8, 8, 7.5, 8, 6], "approved", ""),
    ("farah.lim@example.com", "ACME-ERP", 2, [8, 7, 8, 8, 8], "approved", ""),
    ("farah.lim@example.com", "ACME-ERP", 1, [6, 6, 6, 6, 4], "submitted", ""),
    (
        "farah.lim@example.com",
        "NOVA-AUDIT",
        1,
        [2, 2, 2, 2, 3],
        "rejected",
        "Please split Wednesday between the data workshop and reporting.",
    ),
    ("farah.lim@example.com", "ACME-ERP", 0, [8, 8, 8, 8, 8], "draft", ""),
    ("ravi.kumar@example.com", "ACME-ERP", 2, [8, 8, 8, 8, 7], "approved", ""),
    ("ravi.kumar@example.com", "ACME-ERP", 1, [8, 8, 8, 7.5, 8], "submitted", ""),
    (
        "mei.wong@example.com",
        "ORBIT-CLOUD",
        2,
        [9, 9, 9, 9, 9],
        "rejected",
        "Overtime needs prior approval. Please confirm with me before resubmitting.",
    ),
    ("mei.wong@example.com", "ORBIT-CLOUD", 1, [8, 8, 8, 8, 8], "submitted", ""),
    ("adam.hassan@example.com", "ORBIT-CLOUD", 1, [4, 6, 8], "draft", ""),
]


class Command(BaseCommand):
    """Seed the database with demonstration data."""

    help = "Create demo users, projects, assignments and timesheets in every status."

    def add_arguments(self, parser):
        """Register the command-line options."""
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete existing demo data first, then recreate it.",
        )
        parser.add_argument(
            "--password",
            default=os.environ.get("DEMO_PASSWORD", DEFAULT_PASSWORD),
            help="Password for every demo account (default: DEMO_PASSWORD or a fixed demo value).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Allow seeding when DEBUG is False.",
        )

    def handle(self, *args, reset, password, force, **options):
        """Create the demo data, refusing to run against a non-debug deployment by default."""
        if not settings.DEBUG and not force:
            raise CommandError("Refusing to seed demo data while DEBUG is False. Use --force.")

        demo_emails = [email for email, *_ in USERS]
        if User.objects.filter(email__in=demo_emails).exists():
            if not reset:
                self.stdout.write("Demo data already exists. Use --reset to recreate it.")
                return
            self._delete_demo_data(demo_emails)

        with transaction.atomic():
            users = self._create_users(password)
            projects = self._create_projects(users)
            self._create_timesheets(users, projects)

        self._print_summary(password)

    def _delete_demo_data(self, demo_emails):
        codes = [code for code, *_ in PROJECTS]
        with transaction.atomic():
            # Delete in dependency order: rows protected by PROTECT foreign keys go first.
            Timesheet.objects.filter(project__code__in=codes).delete()
            ProjectAssignment.objects.filter(project__code__in=codes).delete()
            Project.objects.filter(code__in=codes).delete()
            User.objects.filter(email__in=demo_emails).delete()
        self.stdout.write("Deleted existing demo data.")

    def _create_users(self, password):
        users = {}
        for email, first_name, last_name, role, is_superuser in USERS:
            create = User.objects.create_superuser if is_superuser else User.objects.create_user
            users[email] = create(
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                role=role,
            )
        return users

    def _create_projects(self, users):
        start_date = timezone.localdate() - timedelta(days=90)
        projects = {}
        for code, name, client, manager_email, consultant_emails in PROJECTS:
            manager = users[manager_email]
            project = Project.objects.create(
                code=code, name=name, client=client, manager=manager, start_date=start_date
            )
            for email in consultant_emails:
                services.assign_consultant(
                    project=project, consultant=users[email], assigned_by=manager
                )
            projects[code] = project
        return projects

    def _create_timesheets(self, users, projects):
        today = timezone.localdate()
        this_monday = today - timedelta(days=today.weekday())

        for email, code, weeks_ago, hours, outcome, reason in TIMESHEETS:
            consultant, project = users[email], projects[code]
            week_start = this_monday - timedelta(weeks=weeks_ago)
            entries = [
                EntryInput(date=week_start + timedelta(days=i), hours=Decimal(str(h)))
                for i, h in enumerate(hours)
                if week_start + timedelta(days=i) <= today  # Never log future days.
            ]
            if not entries:
                continue

            timesheet = services.save_timesheet(
                consultant=consultant,
                project=project,
                week_start=week_start,
                entries=entries,
                submit=outcome != "draft",
            )
            if outcome == "approved":
                services.approve_timesheet(timesheet=timesheet, reviewer=project.manager)
            elif outcome == "rejected":
                services.reject_timesheet(
                    timesheet=timesheet, reviewer=project.manager, reason=reason
                )

    def _print_summary(self, password):
        self.stdout.write(self.style.SUCCESS("Demo data created."))
        self.stdout.write(f"All demo accounts use the password: {password}")
        for email, first_name, last_name, role, is_superuser in USERS:
            label = "Superuser" if is_superuser else role.label
            self.stdout.write(f"  {label:<16} {email:<28} {first_name} {last_name}")
