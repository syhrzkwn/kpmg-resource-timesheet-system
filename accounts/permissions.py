"""Role-based access checks for views."""

from django.contrib.auth.mixins import UserPassesTestMixin


class RoleRequiredMixin(UserPassesTestMixin):
    """Allow access only to users whose business role is in ``allowed_roles``.

    Authentication is already enforced for every view by ``LoginRequiredMiddleware``,
    so a signed-in user with the wrong role receives 403 Forbidden.

    Example::

        class ReviewView(RoleRequiredMixin, View):
            allowed_roles = (User.Role.PROJECT_MANAGER,)
    """

    allowed_roles = ()
    raise_exception = True  # Respond with 403 instead of redirecting to the login page.

    def test_func(self):
        """Return True if the current user holds one of the allowed roles."""
        return self.request.user.role in self.allowed_roles
