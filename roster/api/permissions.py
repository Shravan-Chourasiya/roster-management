"""Authentication and authorization helpers for the roster API.

The API reuses Django's existing session authentication (``django.contrib.auth``)
rather than introducing a token/session table. A signed-in user is mapped to an
``Employee`` record through the shared email address; that employee determines
the company scope and whether the account may manage company data.

Known limitation: this project has no Supabase Auth claim/JWT handshake wired
into Django, so role mapping is derived from ``Employee.role`` (manager/pod lead)
and ``User.is_staff``. See the final report for the proposed minimal fix.
"""

from dataclasses import dataclass
from typing import Any

from django.core.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from roster.models import Company, Employee

MANAGER_ROLES = frozenset({Employee.Role.MANAGER, Employee.Role.POD_LEAD})


@dataclass(frozen=True)
class Principal:
    """The signed-in employee and the scope they act in."""

    user: Any
    employee: Employee
    company: Company
    can_manage: bool


def get_principal(request) -> Principal:
    """Resolve the request's employee, company and management capability."""
    cached: Principal | None = getattr(request, "_principal", None)
    if cached is not None:
        return cached

    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    email = (user.email or "").strip()
    employee = (
        Employee.objects.select_related("company", "pod", "current_client")
        .filter(email__iexact=email)
        .order_by("created_at")
        .first()
        if email
        else None
    )
    if employee is None:
        raise PermissionDenied(
            "This account is not linked to an employee record. "
            "Sign in with the email address stored on the employee."
        )

    can_manage = bool(user.is_staff or employee.role in MANAGER_ROLES)
    principal = Principal(user=user, employee=employee, company=employee.company, can_manage=can_manage)
    request._principal = principal
    return principal


def require_manager(request) -> Principal:
    """Return the principal, rejecting employees without management rights."""
    principal = get_principal(request)
    if not principal.can_manage:
        raise PermissionDenied("Company management permission is required for this action.")
    return principal


class IsCompanyManager(BasePermission):
    """Allow staff users and employees with a manager/pod-lead role."""

    message = "Company management permission is required for this action."

    def has_permission(self, request, view) -> bool:
        return get_principal(request).can_manage
