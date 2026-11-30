"""Role-based permission classes for API views."""

from rest_framework.permissions import BasePermission


class IsConsultant(BasePermission):
    """Allow only users with the Consultant role."""

    message = "This endpoint is available to consultants only."

    def has_permission(self, request, view):
        """Return True if the authenticated user is a Consultant."""
        return bool(request.user and request.user.is_authenticated and request.user.is_consultant)


class IsProjectManager(BasePermission):
    """Allow only users with the Project Manager role."""

    message = "This endpoint is available to project managers only."

    def has_permission(self, request, view):
        """Return True if the authenticated user is a Project Manager."""
        return bool(
            request.user and request.user.is_authenticated and request.user.is_project_manager
        )
