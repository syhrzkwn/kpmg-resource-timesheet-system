from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Length, Lower, Trim
from django.db.models.lookups import GreaterThan


class UserManager(BaseUserManager):
    """Manager for an email-identified user model (no username)."""

    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email):
        # Treat the whole address case-insensitively so logins and uniqueness are predictable.
        return super().normalize_email(email).strip().lower()

    def get_by_natural_key(self, email):
        # Emails are stored lowercased, so an exact match on the normalised input is
        # case-insensitive *and* can use the unique index (iexact cannot).
        return self.get(email=self.normalize_email(email))

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.full_clean(exclude=["password"])
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        # is_staff is not set here: User.save() derives it from role / is_superuser.
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", User.Role.ADMIN)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """Application user, identified by email. One business role per user (documented assumption)."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Administrator"
        PROJECT_MANAGER = "PM", "Project Manager"
        CONSULTANT = "CONSULTANT", "Consultant"

    username = None
    email = models.EmailField("email address", unique=True)
    first_name = models.CharField("first name", max_length=150)
    last_name = models.CharField("last name", max_length=150)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CONSULTANT)

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    objects = UserManager()

    class Meta:
        ordering = ["email"]
        constraints = [
            # Database-level safety net for writes that bypass validation
            # (bulk_create, queryset.update, loaddata, raw SQL).
            models.UniqueConstraint(
                Lower("email"),
                name="user_email_ci_unique",
                violation_error_message="A user with that email address already exists.",
            ),
            models.CheckConstraint(
                condition=GreaterThan(Length(Trim("first_name")), 0),
                name="user_first_name_not_blank",
            ),
            models.CheckConstraint(
                condition=GreaterThan(Length(Trim("last_name")), 0),
                name="user_last_name_not_blank",
            ),
        ]

    def __str__(self):
        return self.email

    def clean(self):
        super().clean()
        self.email = self.__class__.objects.normalize_email(self.email)
        errors = {}
        for field in ("first_name", "last_name"):
            value = (getattr(self, field) or "").strip()
            setattr(self, field, value)
            if not value:
                errors[field] = "This field is required."
        if errors:
            raise ValidationError(errors)

    @property
    def is_admin_role(self) -> bool:
        return self.role == self.Role.ADMIN

    @property
    def is_project_manager(self) -> bool:
        return self.role == self.Role.PROJECT_MANAGER

    @property
    def is_consultant(self) -> bool:
        return self.role == self.Role.CONSULTANT

    def save(self, *args, **kwargs):
        # Administrators manage data through Django admin, so admin-site access (is_staff)
        # is derived from the business role. Deriving it both ways means demoting an
        # administrator also revokes their admin-site access. Superusers always keep it.
        self.is_staff = self.role == self.Role.ADMIN or self.is_superuser
        super().save(*args, **kwargs)
