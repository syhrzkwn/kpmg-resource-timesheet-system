"""Django admin configuration for projects and timesheets."""

from django.contrib import admin

from .models import Project, ProjectAssignment, Timesheet, TimesheetEntry


class ProjectAssignmentInline(admin.TabularInline):
    """Inline for assigning consultants on the project page."""

    model = ProjectAssignment
    fk_name = "project"
    fields = ("consultant", "is_active", "assigned_by", "assigned_at")
    readonly_fields = ("assigned_by", "assigned_at")
    extra = 0


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    """Admin through which Administrators manage projects and their assignments."""

    list_display = ("code", "name", "client", "manager", "start_date", "end_date", "is_active")
    list_filter = ("is_active", "manager")
    search_fields = ("code", "name", "client")
    list_select_related = ("manager",)
    inlines = [ProjectAssignmentInline]

    def save_formset(self, request, form, formset, change):
        """Save inline assignments, recording the current user as ``assigned_by``."""
        for obj in formset.save(commit=False):
            if isinstance(obj, ProjectAssignment) and obj.pk is None:
                obj.assigned_by = request.user
            obj.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()


class TimesheetEntryInline(admin.TabularInline):
    """Inline listing the daily entries on the timesheet page."""

    model = TimesheetEntry
    fields = ("date", "hours", "description")
    extra = 0


@admin.register(Timesheet)
class TimesheetAdmin(admin.ModelAdmin):
    """Read-only admin for timesheets.

    Submitting, approving and rejecting are governed by business rules outside the
    admin. Timesheets can be viewed here for support, but not added, changed or
    deleted, so those rules cannot be bypassed.
    """

    list_display = ("consultant", "project", "week_start", "status", "submitted_at", "reviewed_by")
    list_filter = ("status", "project")
    search_fields = ("consultant__email", "consultant__last_name", "project__code")
    date_hierarchy = "week_start"
    list_select_related = ("consultant", "project", "reviewed_by")
    inlines = [TimesheetEntryInline]

    def has_add_permission(self, request):
        """Disallow adding timesheets through the admin."""
        return False

    def has_change_permission(self, request, obj=None):
        """Disallow changing timesheets through the admin."""
        return False

    def has_delete_permission(self, request, obj=None):
        """Disallow deleting timesheets through the admin."""
        return False
