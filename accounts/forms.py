"""Forms for creating and editing users in the Django admin."""

from django import forms
from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm

from .models import User


class EmailUniqueMixin:
    """Reject an email address that another user already has, ignoring case."""

    def clean_email(self):
        """Return the normalised email address if no other user has it.

        Raises:
            ValidationError: If another user already has this address.
        """
        email = User.objects.normalize_email(self.cleaned_data.get("email", ""))
        duplicates = User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
        if email and duplicates.exists():
            raise forms.ValidationError("A user with that email address already exists.")
        return email


class UserCreationForm(EmailUniqueMixin, AdminUserCreationForm):
    """Admin form for adding a user by email, name, role and password."""

    class Meta:
        model = User
        fields = ("email", "first_name", "last_name", "role")
        field_classes = {}


class UserChangeForm(EmailUniqueMixin, UserChangeForm):
    """Admin form for editing an existing user."""

    class Meta:
        model = User
        fields = "__all__"
        field_classes = {}
