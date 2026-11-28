from django import forms
from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm

from .models import User


class EmailUniqueMixin:
    def clean_email(self):
        email = User.objects.normalize_email(self.cleaned_data.get("email", ""))
        duplicates = User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
        if email and duplicates.exists():
            raise forms.ValidationError("A user with that email address already exists.")
        return email


class UserCreationForm(EmailUniqueMixin, AdminUserCreationForm):
    class Meta:
        model = User
        fields = ("email", "first_name", "last_name", "role")
        field_classes = {}


class UserChangeForm(EmailUniqueMixin, UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"
        field_classes = {}
