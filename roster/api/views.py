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
# Helpers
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
            return Response({"roster": None, "rows": [], "daily": [], "month": month, "year": year})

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
            elif assignment.get("status") == "working":
                raise ParseError("A working assignment requires a client.")
            days[str(day)] = assignment

        entry["days"] = days
        assignments[str(employee.id)] = entry
        roster.assignments = assignments
        _model_errors(roster)
        roster.save()
        return Response(RosterSerializer(roster, context={"company": principal.company}).data)
