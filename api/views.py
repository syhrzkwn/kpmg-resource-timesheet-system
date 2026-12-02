"""Integration API endpoints.

Every endpoint authenticates with ``Authorization: Token <key>``. Views only
validate the request shape, call ``timesheets.services`` and serialize the result;
domain errors raised by the services are turned into HTTP responses by
``api.exceptions.api_exception_handler``.
"""

from django.contrib.auth.decorators import login_not_required
from django.shortcuts import get_object_or_404
from rest_framework import exceptions, generics, status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from timesheets import services
from timesheets.models import Project, Timesheet

from .permissions import IsConsultant, IsProjectManager
from .serializers import (
    ProjectSerializer,
    ReviewSerializer,
    TimesheetSerializer,
    TimesheetSubmissionSerializer,
    TokenRequestSerializer,
)


class ApiViewMixin:
    """Exempt API views from the web pages' login redirect.

    ``LoginRequiredMiddleware`` redirects anonymous browsers to the login page.
    API clients authenticate with tokens instead, and an unauthenticated request
    must receive 401 Unauthorized rather than a redirect, so DRF's own
    authentication and permission classes handle access for these views.
    """

    @classmethod
    def as_view(cls, **initkwargs):
        """Return the view function, marked as not requiring a session login."""
        return login_not_required(super().as_view(**initkwargs))


class ObtainTokenView(ApiViewMixin, APIView):
    """Exchange an email address and password for an API token.

    ``POST /api/v1/auth/token/`` with ``{"email": ..., "password": ...}``. Returns
    the user's existing token or creates one. Rate-limited to slow down password
    guessing. Administrators can also issue tokens in the admin site.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        """Validate the credentials and return the token."""
        serializer = TokenRequestSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        token, _ = Token.objects.get_or_create(user=serializer.validated_data["user"])
        return Response({"token": token.key})


class AssignedProjectListView(ApiViewMixin, generics.ListAPIView):
    """List the active projects the calling consultant is assigned to.

    ``GET /api/v1/projects/assigned/``. Consultants only.
    """

    serializer_class = ProjectSerializer
    permission_classes = [IsConsultant]

    def get_queryset(self):
        """Return the consultant's active, assigned projects."""
        return (
            Project.objects.visible_to(self.request.user)
            .filter(is_active=True)
            .select_related("manager")
            .order_by("code")
        )


class ProjectTimesheetListView(ApiViewMixin, generics.ListAPIView):
    """List the timesheets of one project that the caller may see.

    ``GET /api/v1/projects/{id}/timesheets/?status=SUBMITTED``. A Project Manager
    sees non-draft timesheets of their projects; a Consultant sees their own.
    """

    serializer_class = TimesheetSerializer

    def get_queryset(self):
        """Return visible timesheets for the project, optionally filtered by status."""
        project = get_object_or_404(
            Project.objects.visible_to(self.request.user), pk=self.kwargs["pk"]
        )
        timesheets = (
            Timesheet.objects.visible_to(self.request.user).filter(project=project).with_details()
        )
        status_filter = self.request.query_params.get("status")
        if status_filter in Timesheet.Status.values:
            timesheets = timesheets.filter(status=status_filter)
        return timesheets


class TimesheetSubmitView(ApiViewMixin, APIView):
    """Create or replace the calling consultant's timesheet for a week.

    ``POST /api/v1/timesheets/``. By default the timesheet is also submitted for
    approval; send ``"submit": false`` to save it as a draft. Repeating the same
    request replaces the entries, so retries are safe while the timesheet is still
    editable. Returns 201 when a timesheet is created and 200 when one is updated.
    """

    permission_classes = [IsConsultant]

    def post(self, request):
        """Validate the request and save the timesheet through the service layer."""
        serializer = TimesheetSubmissionSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        existed = Timesheet.objects.filter(
            consultant=request.user, project=data["project"], week_start=data["week_start"]
        ).exists()

        timesheet = services.save_timesheet(
            consultant=request.user,
            project=data["project"],
            week_start=data["week_start"],
            entries=serializer.entry_inputs(),
            submit=data["submit"],
        )

        timesheet = Timesheet.objects.with_details().get(pk=timesheet.pk)
        return Response(
            TimesheetSerializer(timesheet).data,
            status=status.HTTP_200_OK if existed else status.HTTP_201_CREATED,
        )


class TimesheetReviewView(ApiViewMixin, APIView):
    """Approve or reject a submitted timesheet.

    ``POST /api/v1/timesheets/{id}/review/`` with ``{"decision": "approve"}`` or
    ``{"decision": "reject", "reason": "..."}``. Project Managers only, and only for
    timesheets of projects they manage.
    """

    permission_classes = [IsProjectManager]

    def post(self, request, pk):
        """Record the decision through the service layer."""
        timesheet = get_object_or_404(Timesheet.objects.visible_to(request.user), pk=pk)
        serializer = ReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if serializer.validated_data["decision"] == ReviewSerializer.APPROVE:
            services.approve_timesheet(timesheet=timesheet, reviewer=request.user)
        else:
            services.reject_timesheet(
                timesheet=timesheet,
                reviewer=request.user,
                reason=serializer.validated_data["reason"],
            )

        timesheet = Timesheet.objects.with_details().get(pk=pk)
        return Response(TimesheetSerializer(timesheet).data)


class ApiNotFoundView(ApiViewMixin, APIView):
    """Answer any request to an unknown ``/api/`` path with the JSON 404 error.

    Without this, unmatched API paths fall through to Django's HTML 404 page,
    because DRF's exception handler only runs once a request reaches an API view.
    No token is needed, so an unknown path is reported as 404 rather than 401, but
    requests still count towards the anonymous rate limit.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def initial(self, request, *args, **kwargs):
        """Apply the usual checks, including throttling, then report not found.

        Raising here instead of in a ``get()`` or ``post()`` handler covers every
        HTTP method, including ``OPTIONS``, which DRF would otherwise answer itself.
        """
        super().initial(request, *args, **kwargs)
        raise exceptions.NotFound()
