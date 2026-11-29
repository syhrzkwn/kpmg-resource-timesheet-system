"""Authorization backend that grants model permissions from the business role."""

from django.contrib.auth.backends import BaseBackend

# What the Administrator role may do in the Django admin: manage consultant and
# project manager accounts, projects and assignments; view timesheets; and issue
# API tokens. Approving timesheets is deliberately excluded (Project Managers only).
ADMINISTRATOR_PERMISSIONS = frozenset(
    {
        "accounts.view_user",
        "accounts.add_user",
        "accounts.change_user",
        "timesheets.view_project",
        "timesheets.add_project",
        "timesheets.change_project",
        "timesheets.delete_project",
        "timesheets.view_projectassignment",
        "timesheets.add_projectassignment",
        "timesheets.change_projectassignment",
        "timesheets.delete_projectassignment",
        "timesheets.view_timesheet",
        "timesheets.view_timesheetentry",
        "authtoken.view_tokenproxy",
        "authtoken.add_tokenproxy",
        "authtoken.delete_tokenproxy",
    }
)


class RolePermissionBackend(BaseBackend):
    """Grant ``ADMINISTRATOR_PERMISSIONS`` to active users with the Administrator role.

    The role is the single source of truth, so there are no groups or per-user
    permissions to keep in sync. Superusers are unaffected: Django grants them every
    permission before consulting any backend. This backend does not authenticate;
    ``ModelBackend`` still handles sign-in.
    """

    def get_user_permissions(self, user_obj, obj=None):
        """Return the permission names the user holds through their role."""
        if user_obj.is_active and getattr(user_obj, "is_admin_role", False):
            return set(ADMINISTRATOR_PERMISSIONS)
        return set()

    def has_module_perms(self, user_obj, app_label):
        """Return True if the role grants any permission in the given app."""
        return any(perm.startswith(f"{app_label}.") for perm in self.get_all_permissions(user_obj))
