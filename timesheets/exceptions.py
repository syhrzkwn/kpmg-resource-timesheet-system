"""Domain errors raised by the timesheet services.

Each error carries a stable machine-readable ``code`` so that every interface can
translate it consistently: template views show the message as a form error, and
the REST API maps each class to an HTTP status code.
"""


class DomainError(Exception):
    """Base class for business errors raised by the services."""

    code = "domain_error"

    def __init__(self, message, *, field=None):
        """Initialise the error.

        Args:
            message: Human-readable explanation, safe to show to the user.
            field: Name of the input field the error relates to, if any.
        """
        super().__init__(message)
        self.message = message
        self.field = field


class NotAllowed(DomainError):
    """The user is not permitted to perform this action on this record."""

    code = "not_allowed"


class InvalidTransition(DomainError):
    """The action is not valid for the record's current status."""

    code = "invalid_transition"


class BusinessRuleViolation(DomainError):
    """The input breaks a business rule."""

    code = "business_rule_violation"
