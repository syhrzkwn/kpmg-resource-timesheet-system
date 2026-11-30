"""Translate every API error into one consistent JSON response.

All error responses share this shape::

    {"error": {"code": "invalid_transition", "message": "...", "details": {...}}}

``code`` is stable and machine-readable, ``message`` is safe to show to a person,
and ``details`` (field-level validation errors) is present only when relevant.
"""

import logging

from django.core.exceptions import PermissionDenied
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from timesheets.exceptions import (
    BusinessRuleViolation,
    DomainError,
    InvalidTransition,
    NotAllowed,
)

logger = logging.getLogger(__name__)

# Headers from DRF's response worth keeping: auth challenge (401) and back-off (429).
FORWARDED_HEADERS = ("WWW-Authenticate", "Retry-After")

DOMAIN_ERROR_STATUS = {
    NotAllowed: status.HTTP_403_FORBIDDEN,
    InvalidTransition: status.HTTP_409_CONFLICT,
    BusinessRuleViolation: status.HTTP_400_BAD_REQUEST,
}


def _error(code, message, http_status, details=None, headers=None):
    body = {"code": code, "message": message}
    if details:
        body["details"] = details
    return Response({"error": body}, status=http_status, headers=headers)


def api_exception_handler(exc, context):
    """Return a JSON error response for any exception raised by an API view.

    Domain errors from the service layer map to 403, 409 or 400. Errors raised by
    Django REST Framework keep their status code. Anything unexpected is logged
    with its traceback and returned as a generic 500 without internal details.
    """
    if isinstance(exc, DomainError):
        http_status = DOMAIN_ERROR_STATUS.get(type(exc), status.HTTP_400_BAD_REQUEST)
        details = {exc.field: [exc.message]} if exc.field else None
        return _error(exc.code, exc.message, http_status, details)

    # Convert Django's own errors to DRF's so they get a proper code. The generic
    # messages also avoid echoing internal details such as model names.
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, PermissionDenied):
        exc = exceptions.PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        logger.exception("Unhandled API error in %s", context["view"].__class__.__name__)
        return _error(
            "server_error",
            "An unexpected error occurred.",
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    headers = {name: response[name] for name in FORWARDED_HEADERS if name in response}
    if isinstance(exc, exceptions.ValidationError):
        return _error(
            "validation_error",
            "The request contains invalid data.",
            response.status_code,
            details=response.data,
            headers=headers,
        )
    code = getattr(exc.detail, "code", None) or exc.default_code
    return _error(code, str(exc.detail), response.status_code, headers=headers)
