"""User model and manager for email-based authentication with business roles."""

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Length, Lower, Trim
from django.db.models.lookups import GreaterThan


class UserManager(BaseUserManager):
    """Manager for a user model identified by email address instead of username."""

    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email):
        """Return the email address trimmed and fully lowercased.

        Django's default only lowercases the domain part. Lowercasing the whole
        address makes logins and uniqueness checks case-insensitive.
        """
        return super().normalize_email(email).strip().lower()

    def get_by_natural_key(self, email):
        """Return the user with the given email address, ignoring case.

        Emails are stored lowercased, so an exact match on the normalised input is
        case-insensitive and can still use the unique index, unlike ``iexact``.
        """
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
        """Create and save a regular user.

        Args:
            email: Login email address. Required.
            password: Raw password. If None, the user gets an unusable password.
            **extra_fields: Other model fields; ``first_name`` and ``last_name``
                are required.

        Returns:
            The saved user.

        Raises:
            ValueError: If ``email`` is empty.
            ValidationError: If any field fails model validation.
        """
        # is_staff is not set here because User.save() derives it from the role.
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        """Create and save a superuser, defaulting to the Administrator role.

        Accepts the same arguments as ``create_user``.

        Raises:
            ValueError: If ``is_staff`` or ``is_superuser`` is explicitly False.
        """
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", User.Role.ADMIN)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """An application user, identified by email address.

    Each user holds exactly one business role, which drives what they may see
    and do in the application.
    """

    class Role(models.TextChoices):
        """Business roles. A user has exactly one."""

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
            # Database-level safety net for writes that bypass model validation,
            # such as bulk_create(), QuerySet.update(), loaddata or raw SQL.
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
        """Normalise the email address and trim names, rejecting blank names.

        Raises:
            ValidationError: If ``first_name`` or ``last_name`` is blank after trimming.
        """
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
        """Return True if the user has the Administrator role."""
        return self.role == self.Role.ADMIN

    @property
    def is_project_manager(self) -> bool:
        """Return True if the user has the Project Manager role."""
        return self.role == self.Role.PROJECT_MANAGER

    @property
    def is_consultant(self) -> bool:
        """Return True if the user has the Consultant role."""
        return self.role == self.Role.CONSULTANT

    def save(self, *args, **kwargs):
        """Save the user, deriving admin-site access (``is_staff``) from the role.

        Administrators manage data through the Django admin, so only the
        Administrator role and superusers get admin-site access. Deriving the flag
        on every save means demoting an administrator also revokes that access.
        """
        self.is_staff = self.role == self.Role.ADMIN or self.is_superuser
        super().save(*args, **kwargs)
