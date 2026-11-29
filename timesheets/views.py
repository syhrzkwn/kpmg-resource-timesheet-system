"""Server-rendered pages for Project Managers and Consultants.

Views stay thin. Every query starts from ``visible_to(user)``, so records outside
the user's scope return 404, and every change goes through ``timesheets.services``,
which enforces the business rules shared with the REST API. Login is required for
all pages by ``LoginRequiredMiddleware``.
"""

from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views import View
from django.views.generic import DetailView, FormView, ListView, TemplateView

from accounts.models import User
from accounts.permissions import RoleRequiredMixin

from . import services
from .exceptions import DomainError
from .forms import AssignConsultantForm, ReviewForm, WeekEntriesForm, WeekPickerForm
from .models import Project, Timesheet

PAGE_SIZE = 20


def _annotate_project_counts(projects):
    # Grouped queries ignore Meta.ordering, so order explicitly for stable pagination.
    return (
        projects.select_related("manager")
        .order_by("code")
        .annotate(
            consultant_count=Count(
                "assignments", filter=Q(assignments__is_active=True), distinct=True
            ),
            awaiting_review_count=Count(
                "timesheets",
                filter=Q(timesheets__status=Timesheet.Status.SUBMITTED),
                distinct=True,
            ),
        )
    )


class DashboardView(TemplateView):
    """Landing page with a summary tailored to the user's role."""

    template_name = "timesheets/dashboard.html"

    def get_context_data(self, **kwargs):
        """Add the user's projects, recent timesheets and review counts."""
        context = super().get_context_data(**kwargs)
        user = self.request.user
        timesheets = Timesheet.objects.visible_to(user)
        today = timezone.localdate()
        context.update(
            projects=_annotate_project_counts(
                Project.objects.visible_to(user).filter(is_active=True)
            ),
            recent_timesheets=timesheets.with_details()[:5],
            awaiting_review_count=timesheets.awaiting_review().count(),
            this_week=today - timedelta(days=today.weekday()),
        )
        return context


class ProjectListView(ListView):
    """Projects visible to the user: managed projects for PMs, assignments for Consultants."""

    paginate_by = PAGE_SIZE

    def get_queryset(self):
        """Return the user's projects with consultant and review counts."""
        return _annotate_project_counts(Project.objects.visible_to(self.request.user))


class ProjectDetailView(DetailView):
    """Project overview with its team and timesheets visible to the user."""

    def get_queryset(self):
        """Restrict lookups to projects the user may see; others return 404."""
        return Project.objects.visible_to(self.request.user).select_related("manager")

    def get_context_data(self, **kwargs):
        """Add the team, the visible timesheets and, for the manager, the assign form."""
        context = super().get_context_data(**kwargs)
        user = self.request.user
        project = self.object
        is_manager = user.is_project_manager and project.manager_id == user.pk
        context.update(
            is_manager=is_manager,
            assignments=project.assignments.filter(is_active=True).select_related("consultant"),
            timesheets=Timesheet.objects.visible_to(user)
            .filter(project=project)
            .with_details()[:PAGE_SIZE],
            assign_form=AssignConsultantForm(project=project) if is_manager else None,
        )
        return context


class AssignConsultantView(RoleRequiredMixin, View):
    """Assign a consultant to one of the Project Manager's projects."""

    allowed_roles = (User.Role.PROJECT_MANAGER,)
    http_method_names = ["post"]

    def post(self, request, pk):
        """Validate the chosen consultant and assign them through the service layer."""
        project = get_object_or_404(Project.objects.visible_to(request.user), pk=pk)
        form = AssignConsultantForm(request.POST, project=project)
        if not form.is_valid():
            messages.error(request, "Choose a consultant to assign.")
        else:
            consultant = form.cleaned_data["consultant"]
            try:
                services.assign_consultant(
                    project=project, consultant=consultant, assigned_by=request.user
                )
            except DomainError as error:
                messages.error(request, error.message)
            else:
                messages.success(request, f"{consultant.get_full_name()} assigned.")
        return redirect("timesheets:project-detail", pk=project.pk)


class TimesheetListView(ListView):
    """Timesheets visible to the user, optionally filtered by status."""

    paginate_by = PAGE_SIZE

    def get_status_filter(self):
        """Return the requested status if it is valid, otherwise None."""
        status = self.request.GET.get("status")
        return status if status in Timesheet.Status.values else None

    def get_queryset(self):
        """Return the user's visible timesheets, newest week first."""
        timesheets = Timesheet.objects.visible_to(self.request.user).with_details()
        status = self.get_status_filter()
        return timesheets.filter(status=status) if status else timesheets

    def get_context_data(self, **kwargs):
        """Add the status choices for the filter tabs."""
        context = super().get_context_data(**kwargs)
        context.update(statuses=Timesheet.Status.choices, current_status=self.get_status_filter())
        return context


class LogTimeView(RoleRequiredMixin, FormView):
    """Let a Consultant pick a project and week, then open that week's timesheet."""

    allowed_roles = (User.Role.CONSULTANT,)
    form_class = WeekPickerForm
    template_name = "timesheets/timesheet_log.html"

    def get_form_kwargs(self):
        """Pass the current user so the form can offer only their projects."""
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        """Redirect to the weekly timesheet page for the chosen project and week."""
        return redirect(
            "timesheets:timesheet-week",
            project_id=form.cleaned_data["project"].pk,
            week_start=form.cleaned_data["week_start"],
        )


class TimesheetWeekView(RoleRequiredMixin, FormView):
    """Create or edit a Consultant's timesheet for one project and week."""

    allowed_roles = (User.Role.CONSULTANT,)
    form_class = WeekEntriesForm
    template_name = "timesheets/timesheet_week.html"

    def setup(self, request, *args, **kwargs):
        """Load the project, the week and any existing timesheet for this page.

        Projects outside the user's scope, and weeks that do not start on a
        Monday, return 404.
        """
        super().setup(request, *args, **kwargs)
        self.week_start = kwargs["week_start"]
        if self.week_start.weekday() != 0:
            raise Http404("A timesheet week starts on a Monday.")
        self.project = get_object_or_404(
            Project.objects.visible_to(request.user), pk=kwargs["project_id"]
        )
        self.timesheet = (
            Timesheet.objects.filter(
                consultant=request.user, project=self.project, week_start=self.week_start
            )
            .prefetch_related("entries")
            .first()
        )

    def dispatch(self, request, *args, **kwargs):
        """Send non-editable timesheets to their read-only page."""
        if self.timesheet and not self.timesheet.is_editable:
            messages.info(request, "This timesheet can no longer be edited.")
            return redirect("timesheets:timesheet-detail", pk=self.timesheet.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        """Pass the week so the form can build one row per day."""
        return {**super().get_form_kwargs(), "week_start": self.week_start}

    def get_initial(self):
        """Pre-fill the form from the existing timesheet, if there is one."""
        return WeekEntriesForm.initial_from(self.timesheet) if self.timesheet else {}

    def get_context_data(self, **kwargs):
        """Add the project, the week and the existing timesheet for the template."""
        context = super().get_context_data(**kwargs)
        context.update(project=self.project, timesheet=self.timesheet, week_start=self.week_start)
        return context

    def form_valid(self, form):
        """Save, and optionally submit, the timesheet through the service layer."""
        submit = "submit" in self.request.POST
        try:
            timesheet = services.save_timesheet(
                consultant=self.request.user,
                project=self.project,
                week_start=self.week_start,
                entries=form.entries(),
                submit=submit,
            )
        except DomainError as error:
            form.add_error(None, error.message)
            return self.form_invalid(form)
        messages.success(self.request, "Timesheet submitted." if submit else "Draft saved.")
        return redirect("timesheets:timesheet-detail", pk=timesheet.pk)


class TimesheetDetailView(DetailView):
    """A single timesheet with the actions available to the current user."""

    def get_queryset(self):
        """Restrict lookups to timesheets the user may see; others return 404."""
        return Timesheet.objects.visible_to(self.request.user).with_details()

    def get_context_data(self, **kwargs):
        """Add flags for the edit, submit and review actions, and the review form."""
        context = super().get_context_data(**kwargs)
        user = self.request.user
        timesheet = self.object
        is_owner = timesheet.consultant_id == user.pk
        can_review = (
            user.is_project_manager
            and timesheet.project.manager_id == user.pk
            and timesheet.status == Timesheet.Status.SUBMITTED
        )
        context.update(
            can_edit=is_owner and timesheet.is_editable,
            can_review=can_review,
            review_form=ReviewForm() if can_review else None,
        )
        return context


class SubmitTimesheetView(RoleRequiredMixin, View):
    """Submit a Consultant's draft or rejected timesheet for approval."""

    allowed_roles = (User.Role.CONSULTANT,)
    http_method_names = ["post"]

    def post(self, request, pk):
        """Submit the timesheet through the service layer."""
        timesheet = get_object_or_404(Timesheet.objects.visible_to(request.user), pk=pk)
        try:
            services.submit_timesheet(timesheet=timesheet, submitted_by=request.user)
        except DomainError as error:
            messages.error(request, error.message)
        else:
            messages.success(request, "Timesheet submitted for approval.")
        return redirect("timesheets:timesheet-detail", pk=pk)


class ReviewTimesheetView(RoleRequiredMixin, View):
    """Approve or reject a submitted timesheet."""

    allowed_roles = (User.Role.PROJECT_MANAGER,)
    http_method_names = ["post"]

    def post(self, request, pk):
        """Record the Project Manager's decision through the service layer."""
        timesheet = get_object_or_404(Timesheet.objects.visible_to(request.user), pk=pk)
        form = ReviewForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Choose whether to approve or reject.")
            return redirect("timesheets:timesheet-detail", pk=pk)
        try:
            if form.cleaned_data["decision"] == ReviewForm.APPROVE:
                services.approve_timesheet(timesheet=timesheet, reviewer=request.user)
                messages.success(request, "Timesheet approved.")
            else:
                services.reject_timesheet(
                    timesheet=timesheet, reviewer=request.user, reason=form.cleaned_data["reason"]
                )
                messages.success(request, "Timesheet rejected and returned to the consultant.")
        except DomainError as error:
            messages.error(request, error.message)
        return redirect("timesheets:timesheet-detail", pk=pk)
