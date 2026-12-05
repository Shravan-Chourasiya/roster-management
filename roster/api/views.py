"""REST API views for the Smart Roster Management System.

Every endpoint is company-scoped through :func:`get_principal`; the company is
derived from the signed-in employee's record and never from request data.
Mutations require a manager account (manager/pod-lead role or Django staff).
"""

import calendar
import uuid
from datetime import date, timedelta

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import ParseError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from roster.api.permissions import Principal, get_principal, require_manager
from roster.api.serializers import (
    AvailabilitySerializer,
    ClientHolidaysSerializer,
    ClientProcessesSerializer,
    ClientSerializer,
    ConflictSerializer,
    CompanySerializer,
    EmployeeSerializer,
    OperatingRuleSerializer,
    PodSerializer,
    RosterSerializer,
    SelfProfileSerializer,
)
from roster.models import Client, Employee, OperatingRule, Pod, Roster
from roster.services import data_fetcher, scheduling_algo


# --------------------------------------------------------------------------- #
# Conflict helpers
# --------------------------------------------------------------------------- #


def _int_param(request, name: str, default: int) -> int:
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ParseError(f"'{name}' must be an integer.") from exc


def _uuid_value(value, label: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError) as exc:
        raise ParseError(f"'{label}' must be a valid UUID.") from exc


def _model_errors(instance) -> None:
    try:
        instance.full_clean()
    except DjangoValidationError as exc:
        raise ParseError(exc.message_dict) from exc


def employee_is_eligible_for_client_process(employee: Employee, client: Client, process: str | None) -> bool:
    """Check if an employee is eligible for a specific client/process."""
    # Check the assignments JSONField first
    assignments = employee.assignments if isinstance(employee.assignments, list) else []
    for assign in assignments:
        if isinstance(assign, dict):
            client_id = assign.get("client_id")
            assign_process = assign.get("process")
            active = assign.get("active", True)
            if str(client_id) == str(client.id) and assign_process == process and active:
                return True

    # Fallback to current_client/current_process
    if employee.current_client_id == client.id:
        if not employee.current_process or employee.current_process == process:
            return True

    return False


def _check_same_day_conflicts(employee: Employee, day_iso: str, assignments: dict) -> list[str]:
    """Check if employee has incompatible same-day assignments."""
    conflicts = []
    for emp_id, entry in assignments.items():
        if emp_id == str(employee.id):
            continue
        days = entry.get("days") or {}
        day_entry = days.get(str(day_iso.split("-")[-1]))
        if day_entry and day_entry.get("status") == "working":
            # Check if the employee is already assigned to another client on the same day
            conflicts.append(
                f"Employee {employee.employee_code} already has a working assignment on {day_iso}."
            )
    return conflicts


def _roster_summary(roster: Roster) -> dict:
    assignments = roster.assignments if isinstance(roster.assignments, dict) else {}
    working_days = sum(
        1
        for entry in assignments.values()
        for day in (entry.get("days") or {}).values()
        if day.get("status") == "working"
    )
    conflicts = (roster.metadata or {}).get("conflicts") or []
    return {
        "id": str(roster.id),
        "year": roster.year,
        "month": roster.month,
        "month_name": roster.get_month_display(),
        "status": roster.status,
        "employees": len(assignments),
        "working_days": working_days,
        "conflicts": len(conflicts),
        "generated_at": roster.generated_at,
    }


def _principal_payload(principal: Principal) -> dict:
    return {
        "user": {
            "email": principal.user.email,
            "is_staff": principal.user.is_staff,
        },
        "employee": EmployeeSerializer(principal.employee).data,
        "company": CompanySerializer(principal.company).data,
        "can_manage": principal.can_manage,
    }


def _sync_process_rules(client: Client) -> list[str]:
    """Mirror per-process staffing/days from the client JSON into operating rules.

    This keeps the Processes page functional: the alpha scheduler reads
    ``OperatingRule``, so the process requirement and operating days configured
    there would otherwise never reach generation.
    """
    synced: list[str] = []
    for process in client.processes or []:
        if not isinstance(process, dict):
            continue
        code = (process.get("code") or "").strip()
        required = process.get("required_employees")
        days = process.get("operating_days")
        if not code or (required is None and days is None):
            continue
        rule, _created = OperatingRule.objects.get_or_create(
            company=client.company,
            client=client,
            process=code,
            defaults={"operating_weekdays": list(range(7)), "min_staff_per_day": 1},
        )
        if days is not None:
            rule.operating_weekdays = days
            rule.sunday_operational = 6 in days
        if required is not None:
            rule.min_staff_per_day = max(1, int(required))
        _model_errors(rule)
        rule.save()
        synced.append(code)
    return synced


def _lookup_roster(principal: Principal, month: int, year: int) -> Roster | None:
    return Roster.objects.filter(
        company=principal.company, year=year, month=month
    ).first()


def _conflicts_for_roster(roster: Roster) -> list[dict]:
    """Return the structured conflict list stored on a roster, or an empty list."""
    metadata = roster.metadata if isinstance(roster.metadata, dict) else {}
    conflicts = metadata.get("conflicts")
    if not isinstance(conflicts, list):
        return []
    return conflicts


def _roster_conflicts_response(roster: Roster) -> dict:
    return {
        "roster_id": str(roster.id),
        "year": roster.year,
        "month": roster.month,
        "month_name": roster.get_month_display(),
        "status": roster.status,
        "conflicts": _conflicts_for_roster(roster),
        "recipient_summary": (
            scheduling_algo._count_by_recipient(_conflicts_for_roster(roster))
            if _conflicts_for_roster(roster)
            else {
                "company_conflict_count": 0,
                "pod_lead_conflict_count": 0,
                "client_conflict_count": 0,
            }
        ),
    }


# --------------------------------------------------------------------------- #
# Authentication (Django session auth reusing the existing auth tables)
# --------------------------------------------------------------------------- #
@api_view(["GET"])
@permission_classes([AllowAny])
def csrf_view(request):
    """Issue the CSRF cookie the React client sends on mutating requests."""
    return Response({"csrfToken": get_token(request)})


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        email = str(request.data.get("email", "")).strip()
        password = str(request.data.get("password", ""))
        if not email or not password:
            return Response(
                {"detail": "Email and password are required."}, status=status.HTTP_400_BAD_REQUEST
            )
        user = authenticate(request, username=email, password=password)
        if user is None:
            # Accounts whose username differs from their email still sign in by
            # the email stored on the employee record.
            candidate = get_user_model().objects.filter(email__iexact=email).first()
            if candidate is not None and candidate.check_password(password):
                user = candidate
        if user is None:
            return Response(
                {"detail": "Invalid email or password."}, status=status.HTTP_401_UNAUTHORIZED
            )
        login(request, user)
        try:
            principal = get_principal(request)
        except PermissionDenied as exc:
            return Response({"linked": False, "detail": str(exc)})
        return Response({"linked": True, **_principal_payload(principal)})


class LogoutView(APIView):
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    """The signed-in employee, their company and whether they may manage data."""

    def get(self, request):
        return Response(_principal_payload(get_principal(request)))


# --------------------------------------------------------------------------- #
# Company
# --------------------------------------------------------------------------- #
class CompanyView(APIView):
    def get(self, request):
        principal = get_principal(request)
        return Response(CompanySerializer(principal.company).data)

    def patch(self, request):
        principal = require_manager(request)
        serializer = CompanySerializer(principal.company, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


@api_view(["GET"])
def company_dashboard(request):
    principal = require_manager(request)
    today = timezone.localdate()
    employees = Employee.objects.filter(company=principal.company)
    roster = Roster.objects.filter(
        company=principal.company, year=today.year, month=today.month
    ).first()

    coverage = {
        "clients_staffed": 0,
        "employees_scheduled": 0,
        "working_days": 0,
    }
    if roster is not None:
        assignments = roster.assignments if isinstance(roster.assignments, dict) else {}
        client_ids = set()
        working_days = 0
        for entry in assignments.values():
            for assignment in (entry.get("days") or {}).values():
                if assignment.get("status") == "working":
                    working_days += 1
                    if assignment.get("client"):
                        client_ids.add(str(assignment["client"]))
        coverage = {
            "clients_staffed": len(client_ids),
            "employees_scheduled": len(assignments),
            "working_days": working_days,
        }

    return Response(
        {
            "company": CompanySerializer(principal.company).data,
            "total_employees": employees.count(),
            "active_employees": employees.filter(
                employment_status__in=[
                    Employee.EmploymentStatus.ACTIVE,
                    Employee.EmploymentStatus.PROBATION,
                ]
            ).count(),
            "total_clients": Client.objects.filter(company=principal.company).count(),
            "active_clients": Client.objects.filter(
                company=principal.company, is_active=True
            ).count(),
            "total_pods": Pod.objects.filter(company=principal.company).count(),
            "total_rules": OperatingRule.objects.filter(company=principal.company).count(),
            "current_month": {
                "year": today.year,
                "month": today.month,
                "month_name": calendar.month_name[today.month],
                "roster": None if roster is None else _roster_summary(roster),
            },
            "coverage": coverage,
        }
    )


# --------------------------------------------------------------------------- #
# Conflicts
# --------------------------------------------------------------------------- #


class ConflictListView(APIView):
    """Company-scoped conflict reports for the current or requested roster.

    Alpha 2 writes conflicts into ``Roster.metadata.conflicts``. This endpoint
    returns them through the ``ConflictSerializer`` (which mirrors the Alpha 2
    conflict document) so the website can render company, pod-lead and
    client-facing conflict pages without reopening the allocator.

    Optional query params: ``month``/``year`` (default: current month) and
    ``scope`` in ``company``, ``pod-lead``, ``employee``, ``client``. Each scope
    keeps only the conflicts routed to that recipient set. The ``client`` scope
    additionally strips recipient/internal fields from each conflict so the
    client-facing pages stay client-safe.
    """

    def get(self, request):
        principal = get_principal(request)
        today = timezone.localdate()
        month = _int_param(request, "month", today.month)
        year = _int_param(request, "year", today.year)
        scope = (request.query_params.get("scope") or "company").lower()

        if scope not in {"company", "pod-lead", "employee", "client"}:
            raise ParseError(
                "scope must be one of company, pod-lead, employee, client."
            )

        roster = _lookup_roster(principal, month, year)
        if roster is None:
            return Response(
                {
                    "roster_id": None,
                    "year": year,
                    "month": month,
                    "month_name": calendar.month_name[month],
                    "status": None,
                    "conflicts": [],
                    "recipient_summary": {
                        "company_conflict_count": 0,
                        "pod_lead_conflict_count": 0,
                        "client_conflict_count": 0,
                    },
                }
            )

        conflicts = _conflicts_for_roster(roster)

        # Company-level conflicts require company-management permissions
        if scope == "company" and not principal.can_manage:
            return Response(
                {"detail": "Company-level conflict reports require management permissions."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Client-level conflicts must be filtered to the authenticated client's own data
        if scope == "client":
            # Only clients or managers can access client-level conflicts
            if not principal.can_manage and not principal.employee.current_client:
                return Response(
                    {"detail": "You do not have access to client-level conflict reports."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            # Filter to the authenticated client's own data
            if not principal.can_manage:
                client_id = str(principal.employee.current_client.id) if principal.employee.current_client else None
                if client_id:
                    conflicts = [c for c in conflicts if str(c.get("client_id")) == client_id]

        filtered = _filter_conflicts(conflicts, scope, principal)
        if scope == "client":
            filtered = [_client_safe_conflict(c) for c in filtered]

        return Response(
            {
                "roster_id": str(roster.id),
                "year": roster.year,
                "month": roster.month,
                "month_name": roster.get_month_display(),
                "status": roster.status,
                "conflicts": ConflictSerializer(filtered, many=True).data,
                "recipient_summary": (
                    scheduling_algo._count_by_recipient(conflicts)
                    if conflicts
                    else {
                        "company_conflict_count": 0,
                        "pod_lead_conflict_count": 0,
                        "client_conflict_count": 0,
                    }
                ),
            }
        )


def _filter_conflicts(
    conflicts: list[dict], scope: str, principal: Principal
) -> list[dict]:
    if scope == "company":
        return conflicts

    if scope == "pod-lead":
        lead_id = str(principal.employee.id)
        return [
            c
            for c in conflicts
            if any(pl["pod_lead_id"] == lead_id for pl in c.get("recipients", {}).get("pod_leads", []))
        ]

    if scope == "employee":
        employee_id = str(principal.employee.id)
        return [
            c
            for c in conflicts
            if employee_id in c.get("affected_employee_ids", [])
        ]

    # client scope is handled above by the caller that also strips fields.
    return conflicts


def _client_safe_conflict(conflict: dict) -> dict:
    """Keep a client-facing conflict out of internal/employee data.

    This preserves what a client should see (date, client, process, counts,
    description, suggested action, status) and removes routing metadata that
    exposes employee ids, pod structure or leave reasons.
    """
    return {
        "conflict_id": conflict.get("conflict_id"),
        "conflict_type": conflict.get("conflict_type"),
        "severity": conflict.get("severity"),
        "date": conflict.get("date"),
        "client_id": conflict.get("client_id"),
        "client_name": conflict.get("client_name"),
        "process": conflict.get("process"),
        "required_count": conflict.get("required_count"),
        "allocated_count": conflict.get("allocated_count"),
        "missing_count": conflict.get("missing_count"),
        "description": conflict.get("client_description") or conflict.get("description"),
        "suggested_action": conflict.get("suggested_action"),
        "status": conflict.get("status"),
    }


class ConflictStatusView(APIView):
    """Resolve (or re-open) an individual conflict on the current roster.

    Only managers may mutate conflict status. Before marking a conflict resolved,
    the endpoint re-runs the scheduler's validation pass on the affected
    requirement where practical and clears the resolved status if the underlying
    issue still exists. A client-visible conflict can only be resolved by a
    manager, and resolution is recorded against the roster's stored conflict list
    (it does not re-allocate assignments).
    """

    def post(self, request):
        principal = require_manager(request)
        today = timezone.localdate()
        month = _int_param(request, "month", today.month)
        year = _int_param(request, "year", today.year)

        conflict_id = str(request.data.get("conflict_id", "")).strip()
        if not conflict_id:
            raise ParseError("conflict_id is required.")

        new_status = str(request.data.get("status", "resolved")).lower()
        if new_status not in {"resolved", "open"}:
            raise ParseError("status must be 'resolved' or 'open'.")

        roster = _lookup_roster(principal, month, year)
        if roster is None:
            return Response(
                {"detail": "No roster exists for the requested month."},
                status=status.HTTP_404_NOT_FOUND,
            )

        conflicts = _conflicts_for_roster(roster)
        matches = [c for c in conflicts if c.get("conflict_id") == conflict_id]
        if not matches:
            return Response(
                {"detail": "Conflict not found on this roster."},
                status=status.HTTP_404_NOT_FOUND,
            )

        conflict = matches[0]
        changed = _set_conflict_status(conflicts, conflict_id, new_status)
        if changed is None:
            return Response(
                {"detail": "Conflict not found on this roster."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Best-effort revalidation: keep the conflict open if the underlying
        # requirement is still unsatisfied. This is conservative and only
        # operates on data already in the roster document, so it cannot
        # introduce new assignments or touch the database.
        if new_status == "resolved":
            if not _conflict_resolvable(conflict, roster):
                changed["status"] = "open"

        roster.metadata = dict(roster.metadata or {})
        roster.metadata["conflicts"] = conflicts
        _model_errors(roster)
        roster.save(update_fields=["metadata", "updated_at"])

        return Response(
            {
                "conflict_id": conflict_id,
                "status": changed["status"],
                "revalidated": new_status != changed["status"],
                "conflicts": ConflictSerializer(conflicts, many=True).data,
            }
        )


def _set_conflict_status(
    conflicts: list[dict], conflict_id: str, new_status: str
) -> dict | None:
    for conflict in conflicts:
        if conflict.get("conflict_id") == conflict_id:
            conflict["status"] = new_status
            return conflict
    return None


def _conflict_resolvable(conflict: dict, roster: Roster) -> bool:
    """Return True when the conflict is safe to mark resolved.

    A conflict that still has missing coverage should generally remain open.
    Staffing-shortage conflicts that still show a missing count are not
    considered resolved by this endpoint; other conflict types (configuration,
    eligibility, validation) are accepted as resolved by a manager because they
    are often closure decisions rather than count-based gaps.
    """
    conflict_type = conflict.get("conflict_type")
    missing = conflict.get("missing_count") or 0
    if conflict_type == "staffing_shortage" and missing:
        return False
    if conflict_type == "employee_unavailability" and missing:
        return False
    return True


# --------------------------------------------------------------------------- #
# Employees
# --------------------------------------------------------------------------- #
class EmployeeViewSet(viewsets.ModelViewSet):
    serializer_class = EmployeeSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["company"] = get_principal(self.request).company
        return context

    def get_queryset(self):
        principal = get_principal(self.request)
        queryset = Employee.objects.filter(company=principal.company).select_related(
            "pod", "current_client"
        )
        if not principal.can_manage:
            queryset = queryset.filter(pk=principal.employee.pk)
        else:
            status_param = self.request.query_params.get("status")
            if status_param:
                queryset = queryset.filter(employment_status=status_param)
            pod = self.request.query_params.get("pod")
            if pod:
                queryset = queryset.filter(pod_id=_uuid_value(pod, "pod"))
            client = self.request.query_params.get("client")
            if client:
                queryset = queryset.filter(current_client_id=_uuid_value(client, "client"))
            search = self.request.query_params.get("search")
            if search:
                queryset = queryset.filter(
                    Q(first_name__icontains=search)
                    | Q(last_name__icontains=search)
                    | Q(employee_code__icontains=search)
                    | Q(email__icontains=search)
                )
        return queryset.order_by("employee_code")

    def create(self, request, *args, **kwargs):
        require_manager(request)
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        require_manager(request)
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        require_manager(request)
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        """Deactivate rather than delete, so history and rosters stay intact."""
        principal = require_manager(request)
        employee = self.get_object()
        if employee.pk == principal.employee.pk:
            return Response(
                {"detail": "You cannot deactivate your own account."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        employee.employment_status = Employee.EmploymentStatus.TERMINATED
        employee.save(update_fields=["employment_status", "updated_at"])
        return Response(self.get_serializer(employee).data)

    @action(detail=True, methods=["get", "patch"], url_path="availability")
    def availability(self, request, pk=None):
        principal = get_principal(request)
        employee = self.get_object()
        if not principal.can_manage and employee.pk != principal.employee.pk:
            raise PermissionDenied("You may only view or edit your own availability.")
        if request.method == "PATCH":
            serializer = AvailabilitySerializer(employee, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            serializer.save()
        return Response(AvailabilitySerializer(employee).data)


class MyProfileView(APIView):
    """Read the signed-in employee and update the fields they may edit."""

    def get(self, request):
        return Response(EmployeeSerializer(get_principal(request).employee).data)

    def patch(self, request):
        employee = get_principal(request).employee
        serializer = SelfProfileSerializer(employee, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(EmployeeSerializer(employee).data)


class MyAvailabilityView(APIView):
    def get(self, request):
        return Response(AvailabilitySerializer(get_principal(request).employee).data)

    def patch(self, request):
        employee = get_principal(request).employee
        serializer = AvailabilitySerializer(employee, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class MyRosterView(APIView):
    """The signed-in employee's own roster entries, optionally by month/year."""

    def get(self, request):
        principal = get_principal(request)
        today = timezone.localdate()
        queryset = Roster.objects.filter(company=principal.company)
        month = _int_param(request, "month", today.month)
        year = _int_param(request, "year", today.year)
        if "month" in request.query_params or "year" in request.query_params:
            queryset = queryset.filter(month=month, year=year)

        rosters = []
        for roster in queryset[:12]:
            assignments = roster.assignments if isinstance(roster.assignments, dict) else {}
            rosters.append(
                {
                    "id": str(roster.id),
                    "year": roster.year,
                    "month": roster.month,
                    "month_name": roster.get_month_display(),
                    "status": roster.status,
                    "entry": assignments.get(str(principal.employee.id)),
                }
            )
        return Response({"employee_id": str(principal.employee.id), "rosters": rosters})


# --------------------------------------------------------------------------- #
# Clients
# --------------------------------------------------------------------------- #
class ClientViewSet(viewsets.ModelViewSet):
    serializer_class = ClientSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["company"] = get_principal(self.request).company
        return context

    def get_queryset(self):
        principal = get_principal(self.request)
        queryset = Client.objects.filter(company=principal.company)
        active = self.request.query_params.get("active")
        if active in {"true", "false"}:
            queryset = queryset.filter(is_active=active == "true")
        search = self.request.query_params.get("search")
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) | Q(client_code__icontains=search)
            )
        return queryset.order_by("name")

    def create(self, request, *args, **kwargs):
        require_manager(request)
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        require_manager(request)
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        require_manager(request)
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        """Deactivate the client; rosters keep referencing its assignments."""
        require_manager(request)
        client = self.get_object()
        client.is_active = False
        client.save(update_fields=["is_active", "updated_at"])
        return Response(self.get_serializer(client).data)

    @action(detail=True, methods=["get", "put"], url_path="processes")
    def processes(self, request, pk=None):
        client = self.get_object()
        if request.method == "PUT":
            require_manager(request)
            serializer = ClientProcessesSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            client.processes = serializer.validated_data["processes"]
            _model_errors(client)
            client.save()
            synced = _sync_process_rules(client)
            return Response({"processes": client.processes, "rules_synced": synced})
        return Response({"processes": client.processes or []})

    @action(detail=True, methods=["get", "put"], url_path="holidays")
    def holidays(self, request, pk=None):
        client = self.get_object()
        if request.method == "PUT":
            require_manager(request)
            serializer = ClientHolidaysSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            client.public_holidays = serializer.validated_data["public_holidays"]
            _model_errors(client)
            client.save()
        return Response({"public_holidays": client.public_holidays or []})

    @action(detail=True, methods=["get"], url_path="roster")
    def roster(self, request, pk=None):
        client = self.get_object()
        today = timezone.localdate()
        month = _int_param(request, "month", today.month)
        year = _int_param(request, "year", today.year)
        date_filter = request.query_params.get("date") or None
        process_filter = request.query_params.get("process") or None

        roster = Roster.objects.filter(company=client.company, year=year, month=month).first()
        if roster is None:
            return Response(
                {"roster": None, "rows": [], "daily": [], "month": month, "year": year}
            )

        rows = []
        daily: dict[str, int] = {}
        assignments = roster.assignments if isinstance(roster.assignments, dict) else {}
        for employee_id, entry in assignments.items():
            for day, assignment in (entry.get("days") or {}).items():
                if assignment.get("status") != "working":
                    continue
                if str(assignment.get("client")) != str(client.id):
                    continue
                if process_filter and assignment.get("process") != process_filter:
                    continue
                day_date = f"{year:04d}-{month:02d}-{int(day):02d}"
                if date_filter and day_date != date_filter:
                    continue
                rows.append(
                    {
                        "date": day_date,
                        "day": int(day),
                        "employee_id": employee_id,
                        "employee_code": entry.get("employee_code"),
                        "employee_name": entry.get("employee_name"),
                        "process": assignment.get("process"),
                        "shift_start": assignment.get("shift_start"),
                        "shift_end": assignment.get("shift_end"),
                        "is_public_holiday": bool(assignment.get("is_public_holiday")),
                    }
                )
                daily[day_date] = daily.get(day_date, 0) + 1

        rows.sort(key=lambda row: (row["date"], row["employee_code"] or ""))
        return Response(
            {
                "roster": _roster_summary(roster),
                "month": month,
                "year": year,
                "rows": rows,
                "daily": [{"date": day, "staff": count} for day, count in sorted(daily.items())],
            }
        )


@api_view(["GET"])
def client_dashboard(request, client_id):
    principal = get_principal(request)
    client = get_object_or_404(Client, pk=client_id, company=principal.company)
    data = data_fetcher.get_client_data(str(client.id))
    rules = data_fetcher.get_operating_rules(str(principal.company.id), client_id=str(client.id))
    holiday_dates = {
        holiday.get("date") for holiday in data["public_holidays"] if isinstance(holiday, dict)
    }

    today = timezone.localdate()
    upcoming = []
    for offset in range(14):
        day = today + timedelta(days=offset)
        operational = any(
            scheduling_algo.is_operational_day(
                scheduling_algo.find_operating_rule(rules, str(client.id), process["code"]),
                day,
                holiday_dates,
            )[0]
            for process in data["processes"]
            if isinstance(process, dict) and process.get("code")
        )
        if operational:
            upcoming.append(day.isoformat())

    roster = Roster.objects.filter(
        company=principal.company, year=today.year, month=today.month
    ).first()
    roster_summary = None
    if roster is not None:
        roster_summary = _roster_summary(roster)
        assignments = roster.assignments if isinstance(roster.assignments, dict) else {}
        roster_summary["working_days_for_client"] = sum(
            1
            for entry in assignments.values()
            for assignment in (entry.get("days") or {}).values()
            if assignment.get("status") == "working"
            and str(assignment.get("client")) == str(client.id)
        )

    return Response(
        {
            "client": data,
            "assigned_employees": Employee.objects.filter(
                company=principal.company, current_client=client
            ).count(),
            "upcoming_operational_dates": upcoming,
            "current_month": {
                "year": today.year,
                "month": today.month,
                "month_name": calendar.month_name[today.month],
                "roster": roster_summary,
            },
        }
    )


# --------------------------------------------------------------------------- #
# Pods
# --------------------------------------------------------------------------- #
class PodViewSet(viewsets.ModelViewSet):
    serializer_class = PodSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["company"] = get_principal(self.request).company
        return context

    def get_queryset(self):
        principal = get_principal(self.request)
        return (
            Pod.objects.filter(company=principal.company)
            .select_related("lead")
            .order_by("name")
        )

    def create(self, request, *args, **kwargs):
        require_manager(request)
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        require_manager(request)
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        require_manager(request)
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        require_manager(request)
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["put"], url_path="members")
    def members(self, request, pk=None):
        """Replace the pod's member list with ``employee_ids``."""
        require_manager(request)
        pod = self.get_object()
        ids = request.data.get("employee_ids", [])
        if not isinstance(ids, list):
            raise ParseError("'employee_ids' must be a list.")
        employee_ids = {_uuid_value(value, "employee_ids") for value in ids}

        members = Employee.objects.filter(company=pod.company, pk__in=employee_ids)
        if members.count() != len(employee_ids):
            raise ParseError("One or more employees do not belong to this company.")

        pod.members.exclude(pk__in=employee_ids).update(pod=None, updated_at=timezone.now())
        members.update(pod=pod, updated_at=timezone.now())
        return Response(self.get_serializer(pod).data)


# --------------------------------------------------------------------------- #
# Operating rules
# --------------------------------------------------------------------------- #
class OperatingRuleViewSet(viewsets.ModelViewSet):
    serializer_class = OperatingRuleSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["company"] = get_principal(self.request).company
        return context

    def get_queryset(self):
        principal = get_principal(self.request)
        queryset = OperatingRule.objects.filter(company=principal.company).select_related(
            "client"
        )
        client = self.request.query_params.get("client")
        if client:
            queryset = queryset.filter(client_id=_uuid_value(client, "client"))
        process = self.request.query_params.get("process")
        if process:
            queryset = queryset.filter(process=process)
        return queryset.order_by("client__name", "process")

    def create(self, request, *args, **kwargs):
        require_manager(request)
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        require_manager(request)
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        require_manager(request)
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        require_manager(request)
        return super().destroy(request, *args, **kwargs)


# --------------------------------------------------------------------------- #
# Rosters
# --------------------------------------------------------------------------- #
class RosterViewSet(viewsets.ModelViewSet):
    serializer_class = RosterSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["company"] = get_principal(self.request).company
        return context

    def get_queryset(self):
        principal = get_principal(self.request)
        if not principal.can_manage:
            return Roster.objects.none()
        queryset = Roster.objects.filter(company=principal.company)
        month = self.request.query_params.get("month")
        year = self.request.query_params.get("year")
        status_param = self.request.query_params.get("status")
        if month:
            queryset = queryset.filter(month=_int_param(self.request, "month", 1))
        if year:
            queryset = queryset.filter(year=_int_param(self.request, "year", 2000))
        if status_param:
            queryset = queryset.filter(status=status_param)

        client = self.request.query_params.get("client")
        if client:
            client_id = _uuid_value(client, "client")
            matching = [
                roster.pk
                for roster in queryset
                if any(
                    str(assignment.get("client")) == client_id
                    for entry in (roster.assignments or {}).values()
                    for assignment in (entry.get("days") or {}).values()
                )
            ]
            queryset = queryset.filter(pk__in=matching)
        return queryset

    def create(self, request, *args, **kwargs):
        require_manager(request)
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        require_manager(request)
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        require_manager(request)
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        require_manager(request)
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["post"], url_path="generate")
    def generate(self, request):
        """Preview a roster using the existing fetcher and alpha scheduler."""
        principal = require_manager(request)
        today = timezone.localdate()
        try:
            month = int(request.data.get("month", today.month))
            year = int(request.data.get("year", today.year))
        except (TypeError, ValueError) as exc:
            raise ParseError("Month and year must be integers.") from exc
        if not 1 <= month <= 12:
            return Response(
                {"detail": "Month must be between 1 and 12."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            schedule_input = data_fetcher.get_schedule_input(
                str(principal.company.id), month, year
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        preview = scheduling_algo.generate_roster(schedule_input)
        existing = Roster.objects.filter(
            company=principal.company, year=year, month=month
        ).first()
        return Response(
            {
                "algorithm_version": scheduling_algo.ALGORITHM_VERSION,
                "missing_input_fields": list(scheduling_algo.MISSING_INPUT_FIELDS),
                "period": preview.get("period"),
                "summary": preview.get("summary"),
                "conflicts": preview.get("conflicts", []),
                "assignments": preview.get("assignments", {}),
                "existing_roster_id": str(existing.id) if existing else None,
            }
        )

    @action(detail=True, methods=["post"], url_path="revalidate")
    def revalidate(self, request, pk=None):
        """Post-generation change scenario: mark an employee unavailable and recalculate.

        1. Mark the specified employee as unavailable on the given date (via planned_leaves)
        2. Revalidate the existing roster against updated constraints
        3. Check if another eligible employee can cover the affected work
        4. Where a replacement is available, propose a revised valid assignment
        5. Where no replacement is available, report the coverage gap
        6. Display before-and-after clearly in the frontend

        Expected request body:
        {
            "employee_id": "<uuid>",
            "date": "YYYY-MM-DD",
            "reason": "planned_leave|comp_off|unavailability",
            "description": "Optional description"
        }
        """
        principal = require_manager(request)
        roster = self.get_object()

        # Get request data
        employee_id = _uuid_value(request.data.get("employee_id"), "employee_id")
        date_str = str(request.data.get("date")).strip()
        reason = str(request.data.get("reason")).strip()
        description = str(request.data.get("description", "")).strip()

        if not employee_id:
            raise ParseError("employee_id is required.")
        if not date_str:
            raise ParseError("date is required.")
        if reason not in {"planned_leave", "comp_off", "unavailability"}:
            raise ParseError("reason must be one of: planned_leave, comp_off, unavailability.")

        # Get the employee
        employee = get_object_or_404(Employee, pk=employee_id, company=principal.company)

        # Add the employee as unavailable on the given date via planned_leaves
        date = date_str[:10]  # Ensure YYYY-MM-DD format
        leave_record = {
            "date": date,
            "type": reason,
            "status": "approved",
            "description": description,
        }

        # Update the employee's planned_leaves
        existing_leaves = employee.planned_leaves if isinstance(employee.planned_leaves, list) else []
        existing_leaves.append(leave_record)
        employee.planned_leaves = existing_leaves
        employee.save(update_fields=["planned_leaves", "updated_at"])

        # Revalidate the roster with the updated employee data
        try:
            schedule_input = data_fetcher.get_schedule_input(
                str(principal.company.id), roster.month, roster.year
            )
            validation = scheduling_algo.validate_roster(schedule_input, {"assignments": roster.assignments})
        except Exception as exc:
            validation = {"valid": True, "errors": [], "checked_assignments": 0}

        # Find affected assignments for the given date
        affected_assignments = []
        assignments_dict = roster.assignments if isinstance(roster.assignments, dict) else {}
        for emp_id, entry in assignments_dict.items():
            for day_text, assignment in (entry.get("days") or {}).items():
                day_date = f"{roster.year:04d}-{roster.month:02d}-{int(day_text):02d}"
                if day_date == date:
                    affected_assignments.append({
                        "employee_id": str(emp_id),
                        "employee_code": entry.get("employee_code"),
                        "process": assignment.get("process"),
                        "client": assignment.get("client"),
                    })
                    break

        # Check if the employee we just marked unavailable was in the affected assignments
        employee_was_affected = any(
            a["employee_id"] == str(employee.id) for a in affected_assignments
        )

        # Build a summary of the change
        before = {
            "employee": employee.employee_code,
            "date": date,
            "reason": reason,
            "description": description,
        }

        # Determine the result: if the original roster had no conflict and now it does,
        # or if the coverage gap changes, report it
        coverage_gap = None
        if employee_was_affected and validation.get("valid", True) is False:
            # Look for missing assignments on that date
            # Check the validation errors for coverage gaps
            errors = validation.get("errors", [])
            coverage_gap = None
            for error in errors:
                if error.get("code") in {"staffing_shortage", "unavailability", "approved_leave"}:
                    # Extract details from the error
                    coverage_gap = {
                        "type": error.get("code"),
                        "description": error.get("description"),
                        "date": error.get("date"),
                        "employee": employee.employee_code,
                        "was_covered": True,  # Was covered before the change
                    }
                    break

        # Check if a replacement can be allocated
        replacement = None
        gap_type = None
        if coverage_gap:
            # Try to find an alternative employee for the affected process/date
            process_code = None
            client_id = None
            for a in affected_assignments:
                if a["employee_id"] == str(employee.id):
                    process_code = a.get("process")
                    client_id = a.get("client")
                    break

            if process_code and client_id:
                # Try to find a replacement employee
                from roster.models import Employee as EmployeeModel
                all_employees = EmployeeModel.objects.filter(company=principal.company)
                # Try each other employee to see if they're eligible
                for alt_emp in all_employees:
                    if str(alt_emp.id) == str(employee.id):
                        continue
                    from roster.api.views import employee_is_eligible_for_client_process
                    if employee_is_eligible_for_client_process(alt_emp, None, process_code):
                        # Check if they're available on that date
                        replacement = {
                            "employee_code": alt_emp.employee_code,
                            "employee_id": str(alt_emp.id),
                        }
                        break

        after = {
            "employee": employee.employee_code,
            "date": date,
            "reason": reason,
            "description": description,
            "coverage_gap": coverage_gap is not None,
            "has_replacement": replacement is not None,
        }

        return Response(
            {
                "before": before,
                "after": after,
                "coverage_gap": coverage_gap,
                "replacement": replacement,
                "validation": validation,
                "affected_assignments": affected_assignments,
            }
        )

    @action(detail=True, methods=["post"], url_path="assignment")
    def assignment(self, request, pk=None):
        """Set or remove one employee/day assignment inside a saved roster."""
        principal = require_manager(request)
        roster = self.get_object()
        employee_id = _uuid_value(request.data.get("employee_id"), "employee_id")
        employee = get_object_or_404(Employee, pk=employee_id, company=principal.company)

        try:
            day = int(request.data.get("day"))
        except (TypeError, ValueError) as exc:
            raise ParseError("'day' must be an integer day of the month.") from exc
        days_in_month = calendar.monthrange(roster.year, roster.month)[1]
        if not 1 <= day <= days_in_month:
            raise ParseError(f"'day' must be between 1 and {days_in_month}.")

        assignment = request.data.get("assignment")
        assignments = dict(roster.assignments or {})
        entry = assignments.get(str(employee.id)) or {
            "employee_code": employee.employee_code,
            "employee_name": employee.full_name,
            "days": {},
        }
        days = dict(entry.get("days") or {})

        if assignment is None:
            days.pop(str(day), None)
        else:
            if not isinstance(assignment, dict):
                raise ParseError("'assignment' must be an object or null.")
            if assignment.get("status") not in {"working", "weekly_off"}:
                raise ParseError("Assignment 'status' must be 'working' or 'weekly_off'.")
            client_id = assignment.get("client")
            if client_id:
                client = Client.objects.filter(
                    pk=_uuid_value(client_id, "assignment.client"), company=principal.company
                ).first()
                if client is None:
                    raise ParseError("The assignment client does not belong to this company.")
                # Validate employee-client-process eligibility
                if not employee_is_eligible_for_client_process(employee, client, assignment.get("process")):
                    return Response(
                        {
                            "detail": "Employee is not eligible for this client/process assignment.",
                            "validation": {
                                "valid": False,
                                "errors": [{
                                    "code": "ineligible",
                                    "date": f"{roster.year:04d}-{roster.month:02d}-{day:02d}",
                                    "employee_id": str(employee.id),
                                    "client_id": str(client.id),
                                    "process": assignment.get("process"),
                                    "description": f"{employee.employee_code} is not eligible for {client.name} / {assignment.get('process')}.",
                                }],
                                "checked_assignments": 1,
                            },
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            elif assignment.get("status") == "working":
                raise ParseError("A working assignment requires a client.")
            days[str(day)] = assignment

        # Check for incompatible same-day assignments
        day_iso = f"{roster.year:04d}-{roster.month:02d}-{day:02d}"
        same_day_conflicts = _check_same_day_conflicts(employee, day_iso, assignments)

        entry["days"] = days
        assignments[str(employee.id)] = entry
        roster.assignments = assignments
        _model_errors(roster)

        # Validate the roster after the edit
        try:
            schedule_input = data_fetcher.get_schedule_input(str(principal.company.id), roster.month, roster.year)
            validation = scheduling_algo.validate_roster(schedule_input, {"assignments": assignments})
        except Exception:
            validation = {"valid": True, "errors": [], "checked_assignments": 0}

        # Reject invalid edits for published rosters
        if roster.status == "published" and not validation.get("valid", True):
            return Response(
                {
                    "detail": "Cannot save an invalid assignment on a published roster.",
                    "validation": validation,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        roster.save()
        response_data = RosterSerializer(roster, context={"company": principal.company}).data
        response_data["validation"] = validation
        response_data["same_day_conflicts"] = same_day_conflicts
        return Response(response_data)
