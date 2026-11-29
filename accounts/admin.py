"""Django admin configuration for users and API tokens."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from rest_framework.authtoken.admin import TokenAdmin as BaseTokenAdmin
from rest_framework.authtoken.models import TokenProxy

from .forms import UserChangeForm, UserCreationForm
from .models import User

# Roles whose accounts an Administrator (who is not a superuser) may manage.
MANAGEABLE_ROLES = (User.Role.CONSULTANT, User.Role.PROJECT_MANAGER)


def manageable_users():
    """Return the accounts an Administrator may manage: consultants and project managers."""
    return User.objects.filter(role__in=MANAGEABLE_ROLES, is_superuser=False)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin for the email-based user model, with no username field.

    Superusers manage every account. Administrators manage only consultant and
    project manager accounts: other accounts are hidden from them, the role can
    only be set to Consultant or Project Manager, and privilege fields are not shown.
    """

    form = UserChangeForm
    add_form = UserCreationForm

    list_display = ("email", "first_name", "last_name", "role", "is_active")
    list_filter = ("role", "is_active", "is_staff", "is_superuser")
    search_fields = ("email", "first_name", "last_name")
    ordering = ("email",)
    # is_staff is derived from the role in User.save(), so it is shown but not editable.
    readonly_fields = ("is_staff", "last_login", "date_joined")

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name")}),
        ("Business role", {"fields": ("role",)}),
        (
            "Permissions",
            {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")},
        ),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "first_name",
                    "last_name",
                    "role",
                    "usable_password",
                    "password1",
                    "password2",
                ),
            },
        ),
    )

    def get_queryset(self, request):
        """Limit non-superusers to the accounts they may manage."""
        queryset = super().get_queryset(request)
        if request.user.is_superuser:
            return queryset
        return queryset.filter(role__in=MANAGEABLE_ROLES, is_superuser=False)

    def get_fieldsets(self, request, obj=None):
        """Hide superuser, group and permission fields from non-superusers."""
        fieldsets = super().get_fieldsets(request, obj)
        if request.user.is_superuser or obj is None:
            return fieldsets
        return tuple(
            (name, {**options, "fields": ("is_active", "is_staff")})
            if name == "Permissions"
            else (name, options)
            for name, options in fieldsets
        )

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        """Offer only the Consultant and Project Manager roles to non-superusers."""
        if db_field.name == "role" and not request.user.is_superuser:
            kwargs["choices"] = [(role.value, role.label) for role in MANAGEABLE_ROLES]
        return super().formfield_for_choice_field(db_field, request, **kwargs)


admin.site.unregister(TokenProxy)


@admin.register(TokenProxy)
class TokenAdmin(BaseTokenAdmin):
    """API token admin. Administrators issue tokens for consultants and PMs only."""

    search_help_text = "Email address"

    def get_queryset(self, request):
        """Limit non-superusers to tokens belonging to accounts they may manage."""
        queryset = super().get_queryset(request)
        if request.user.is_superuser:
            return queryset
        return queryset.filter(user__in=manageable_users())

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Offer only manageable, active accounts when a non-superuser issues a token."""
        if db_field.name == "user" and not request.user.is_superuser:
            kwargs["queryset"] = manageable_users().filter(is_active=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)
