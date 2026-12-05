"""Read-only data access for the roster scheduling engine.

This module only reads and reshapes data from the existing models
(``Company``, ``Employee``, ``Client``, ``EmployeeHistory``, ``ClientHistory``,
``Pod``, ``OperatingRule``, ``Roster``). It contains **no** roster generation,
candidate ranking, constraint evaluation or optimisation logic; it produces
plain Python structures that can be handed to an independent engine.

Conventions
-----------
* UUIDs are returned as strings.
* Dates are ISO ``YYYY-MM-DD`` strings, datetimes are ISO 8601 strings and
  times are ``HH:MM`` strings.
* Choice fields keep their stored value (``"active"``, ``"senior_agent"``) plus
  a ``*_display`` label where the raw value is easy to misread.
* Weekday numbers (0 = Monday … 6 = Sunday) are returned as
  ``{"index": int, "name": str}``.
* JSON columns are returned as stored (``Client.processes``,
  ``Client.public_holidays``, ``Client.staffing_requirements``,
  ``OperatingRule.operating_weekdays``, ``Roster.assignments``); see the model
  docstrings for their shapes.
* Every company-scoped function filters by ``company_id``, so records of
  another company are never included.

Nothing here opens a second database connection: all access goes through the
Django ORM and the already configured Supabase PostgreSQL connection.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, time, timezone
from typing import Any

from django.db.models import Count, Q

from roster.models import Client, Company, Employee, OperatingRule, Pod, Roster

__all__ = [
    "get_company_data",
    "get_employees",
    "get_employee_data",
    "get_employee_assignments",
    "get_employee_availability",
    "get_clients",
    "get_client_data",
    "get_client_processes",
    "get_client_requirements",
    "get_operating_rules",
    "get_pods",
    "get_existing_roster",
    "get_schedule_input",
]

_WEEKDAY_NAMES = dict(Employee.Weekday.choices)

_SCHEDULABLE_STATUSES = (
    Employee.EmploymentStatus.ACTIVE,
    Employee.EmploymentStatus.PROBATION,
)

_ALLOWED_EMPLOYEE_FILTERS = frozenset(
    {"employment_status", "role", "pod_id", "client_id", "process", "search"}
)


# --------------------------------------------------------------------------- #
# Small conversion helpers
# --------------------------------------------------------------------------- #
def _id(value) -> str | None:
    return None if value is None else str(value)


def _iso_date(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _iso_datetime(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _hm(value: time | None) -> str | None:
    """Render a time as ``HH:MM`` (seconds are never needed for shifts)."""
    return None if value is None else value.strftime("%H:%M")


def _as_list(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _weekday(value: int) -> dict[str, Any]:
    return {"index": value, "name": _WEEKDAY_NAMES.get(value, "")}


def _coerce_date(value: date | str, label: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{label} must be an ISO date (YYYY-MM-DD).") from exc
    raise ValueError(f"{label} must be a date or an ISO date string.")


def _validate_period(month: int, year: int) -> None:
    if not isinstance(month, int) or not 1 <= month <= 12:
        raise ValueError("month must be an integer between 1 and 12.")
    if not isinstance(year, int) or not 2000 <= year <= 2100:
        raise ValueError("year must be an integer between 2000 and 2100.")


# --------------------------------------------------------------------------- #
# Serialisers
# --------------------------------------------------------------------------- #
def _pod_summary(pod: Pod | None) -> dict[str, Any] | None:
    return None if pod is None else {"id": str(pod.id), "name": pod.name}


def _client_summary(client: Client | None) -> dict[str, Any] | None:
    if client is None:
        return None
    return {"id": str(client.id), "name": client.name, "client_code": client.client_code}


def _employee_dict(employee: Employee) -> dict[str, Any]:
    # Build assignments list from the assignments JSONField
    assignments = employee.assignments if isinstance(employee.assignments, list) else []
    assignment_list = []
    for assign in assignments:
        if isinstance(assign, dict):
            client_id = assign.get("client_id")
            process = assign.get("process")
            active = assign.get("active", True)
            if client_id and process:
                assignment_list.append({
                    "client_id": str(client_id),
                    "process": process,
                    "active": active,
                })

    # Build planned leaves list from the planned_leaves JSONField
    planned_leaves = employee.planned_leaves if isinstance(employee.planned_leaves, list) else []
    leaves_list = []
    for leave in planned_leaves:
        if isinstance(leave, dict):
            leave_date = leave.get("date")
            leave_type = leave.get("type")
            leave_status = leave.get("status", "approved")
            if leave_date and leave_type:
                leaves_list.append({
                    "date": leave_date,
                    "type": leave_type,
                    "status": leave_status,
                })

    return {
        "id": str(employee.id),
        "company_id": str(employee.company_id),
        "employee_code": employee.employee_code,
        "first_name": employee.first_name,
        "last_name": employee.last_name,
        "full_name": employee.full_name,
        "email": employee.email,
        "phone": employee.phone,
        "role": employee.role,
        "role_display": employee.get_role_display(),
        "employment_status": employee.employment_status,
        "employment_status_display": employee.get_employment_status_display(),
        "date_of_joining": _iso_date(employee.date_of_joining),
        "pod": _pod_summary(employee.pod),
        "weekly_off_day": _weekday(employee.weekly_off_day),
        "availability": {
            "from": _hm(employee.available_from),
            "to": _hm(employee.available_to),
        },
        "current_assignment": {
            "client": _client_summary(employee.current_client),
            "process": employee.current_process or None,
            "started_on": _iso_date(employee.assignment_started_on),
        },
        "assignments": assignment_list,
        "planned_leaves": leaves_list,
    }


def _client_dict(client: Client) -> dict[str, Any]:
    processes = client.processes if isinstance(client.processes, list) else []
    holidays = client.public_holidays if isinstance(client.public_holidays, list) else []
    staffing = (
        client.staffing_requirements
        if isinstance(client.staffing_requirements, dict)
        else {}
    )
    return {
        "id": str(client.id),
        "company_id": str(client.company_id),
        "name": client.name,
        "client_code": client.client_code,
        "description": client.description,
        "industry": client.industry,
        "is_active": client.is_active,
        "processes": processes,
        "process_codes": [
            process.get("code")
            for process in processes
            if isinstance(process, dict) and process.get("code")
        ],
        "public_holidays": holidays,
        "staffing_requirements": staffing,
    }


def _rule_dict(rule: OperatingRule) -> dict[str, Any]:
    weekdays = rule.operating_weekdays if isinstance(rule.operating_weekdays, list) else []
    return {
        "id": str(rule.id),
        "company_id": str(rule.company_id),
        "client": _client_summary(rule.client),
        "process": rule.process or None,
        "operating_weekdays": weekdays,
        "operating_weekday_names": [_WEEKDAY_NAMES.get(day, str(day)) for day in weekdays],
        "sunday_operational": rule.sunday_operational,
        "public_holiday_operational": rule.public_holiday_operational,
        "min_staff_per_day": rule.min_staff_per_day,
        "shift": {
            "start": _hm(rule.shift_start_time),
            "end": _hm(rule.shift_end_time),
        },
        "max_consecutive_working_days": rule.max_consecutive_working_days,
        "notes": rule.notes,
        "is_active": rule.is_active,
    }


def _roster_dict(roster: Roster) -> dict[str, Any]:
    return {
        "id": str(roster.id),
        "company_id": str(roster.company_id),
        "year": roster.year,
        "month": roster.month,
        "month_name": roster.get_month_display(),
        "status": roster.status,
        "generated_at": _iso_datetime(roster.generated_at),
        "assignments": roster.assignments if isinstance(roster.assignments, dict) else {},
        "metadata": roster.metadata if isinstance(roster.metadata, dict) else {},
    }


def _assignment_days(assignments: Any, employee_key: str) -> dict[str, Any]:
    if not isinstance(assignments, dict):
        return {}
    entry = assignments.get(employee_key)
    if not isinstance(entry, dict):
        return {}
    days = entry.get("days")
    return days if isinstance(days, dict) else {}


# --------------------------------------------------------------------------- #
# Company level
# --------------------------------------------------------------------------- #
def get_company_data(company_id: str) -> dict[str, Any]:
    """Return one company with its related counts and settings.

    Raises ``Company.DoesNotExist`` for an unknown id.
    """
    company = (
        Company.objects.filter(pk=company_id)
        .annotate(
            employee_count=Count("employees", distinct=True),
            schedulable_employee_count=Count(
                "employees",
                filter=Q(employees__employment_status__in=_SCHEDULABLE_STATUSES),
                distinct=True,
            ),
            client_count=Count("clients", distinct=True),
            active_client_count=Count(
                "clients", filter=Q(clients__is_active=True), distinct=True
            ),
            pod_count=Count("pods", distinct=True),
        )
        .get()
    )
    return {
        "id": str(company.id),
        "name": company.name,
        "description": company.description,
        "contact_email": company.contact_email,
        "contact_phone": company.contact_phone,
        "address": company.address,
        "timezone": company.timezone,
        "is_active": company.is_active,
        "employee_count": company.employee_count,
        "schedulable_employee_count": company.schedulable_employee_count,
        "client_count": company.client_count,
        "active_client_count": company.active_client_count,
        "pod_count": company.pod_count,
        "created_at": _iso_datetime(company.created_at),
        "updated_at": _iso_datetime(company.updated_at),
    }


# --------------------------------------------------------------------------- #
# Employee level
# --------------------------------------------------------------------------- #
def get_employees(
    company_id: str, filters: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Return employees of one company, optionally filtered.

    Supported ``filters`` keys:

    * ``employment_status`` — value or list of values (``"active"``, …)
    * ``role`` — value or list of values (``"agent"``, ``"senior_agent"``, …)
    * ``pod_id`` — only employees in that pod
    * ``client_id`` — only employees currently assigned to that client
    * ``process`` — exact ``current_process`` match
    * ``search`` — case-insensitive match on code, first/last name or email

    Unknown keys raise ``ValueError`` so typos are not silently ignored.
    """
    filters = dict(filters or {})
    unknown = set(filters) - _ALLOWED_EMPLOYEE_FILTERS
    if unknown:
        raise ValueError(
            f"Unsupported employee filter(s): {sorted(unknown)}. "
            f"Allowed: {sorted(_ALLOWED_EMPLOYEE_FILTERS)}."
        )

    queryset = (
        Employee.objects.filter(company_id=company_id)
        .select_related("pod", "current_client")
        .order_by("employee_code")
    )

    statuses = _as_list(filters.get("employment_status"))
    if statuses:
        queryset = queryset.filter(employment_status__in=statuses)

    roles = _as_list(filters.get("role"))
    if roles:
        queryset = queryset.filter(role__in=roles)

    if filters.get("pod_id"):
        queryset = queryset.filter(pod_id=filters["pod_id"])

    if filters.get("client_id"):
        queryset = queryset.filter(current_client_id=filters["client_id"])

    if filters.get("process"):
        queryset = queryset.filter(current_process=filters["process"])

    search = (filters.get("search") or "").strip()
    if search:
        queryset = queryset.filter(
            Q(employee_code__icontains=search)
            | Q(first_name__icontains=search)
            | Q(last_name__icontains=search)
            | Q(email__icontains=search)
        )

    return [_employee_dict(employee) for employee in queryset]


def get_employee_data(employee_id: str) -> dict[str, Any]:
    """Return one employee with company, pod, pod lead and current assignment.

    Raises ``Employee.DoesNotExist`` for an unknown id.
    """
    employee = Employee.objects.select_related(
        "company", "pod", "pod__lead", "current_client"
    ).get(pk=employee_id)
    data = _employee_dict(employee)
    data["company"] = {
        "id": str(employee.company_id),
        "name": employee.company.name,
        "timezone": employee.company.timezone,
    }
    data["pod_lead"] = (
        None
        if employee.pod is None or employee.pod.lead is None
        else {
            "id": str(employee.pod.lead_id),
            "employee_code": employee.pod.lead.employee_code,
            "full_name": employee.pod.lead.full_name,
        }
    )
    return data


def get_employee_assignments(employee_id: str) -> list[dict[str, Any]]:
    """Return the employee's roster assignments, newest roster first.

    Only rosters of the employee's own company are considered. Each item holds
    the raw daily entries stored in ``Roster.assignments`` for that employee.
    """
    employee = Employee.objects.only(
        "id", "company_id", "employee_code", "first_name", "last_name"
    ).get(pk=employee_id)
    employee_key = str(employee.id)

    rosters = (
        Roster.objects.filter(company_id=employee.company_id, assignments__has_key=employee_key)
        .only("id", "company_id", "year", "month", "status", "generated_at", "assignments")
        .order_by("-year", "-month")
    )

    results = []
    for roster in rosters:
        entry = roster.assignments.get(employee_key, {})
        if not isinstance(entry, dict):
            continue
        days = _assignment_days(roster.assignments, employee_key)
        results.append(
            {
                "roster_id": str(roster.id),
                "year": roster.year,
                "month": roster.month,
                "month_name": roster.get_month_display(),
                "status": roster.status,
                "generated_at": _iso_datetime(roster.generated_at),
                "employee_code": entry.get("employee_code", employee.employee_code),
                "employee_name": entry.get("employee_name", employee.full_name),
                "days": days,
                "assigned_day_count": len(days),
            }
        )
    return results


def get_employee_availability(
    employee_id: str, start_date: date | str, end_date: date | str
) -> dict[str, Any]:
    """Return availability inputs for one employee over an inclusive date range.

    The result reports the employee's configured availability window, weekly
    off preference and every day already allocated in an existing roster inside
    the range. Deciding what to do with those days is the engine's job.
    """
    start = _coerce_date(start_date, "start_date")
    end = _coerce_date(end_date, "end_date")
    if end < start:
        raise ValueError("end_date must be on or after start_date.")

    employee = Employee.objects.select_related("company").get(pk=employee_id)
    employee_key = str(employee.id)

    rosters = Roster.objects.filter(
        company_id=employee.company_id, assignments__has_key=employee_key
    ).only("id", "year", "month", "assignments")

    assigned_days = []
    for roster in rosters:
        for day_key, entry in _assignment_days(roster.assignments, employee_key).items():
            try:
                day = date(roster.year, roster.month, int(day_key))
            except (TypeError, ValueError):
                continue
            if not start <= day <= end:
                continue
            entry = entry if isinstance(entry, dict) else {}
            assigned_days.append(
                {
                    "date": day.isoformat(),
                    "roster_id": str(roster.id),
                    "status": entry.get("status"),
                    "client_id": entry.get("client"),
                    "process": entry.get("process"),
                    "is_weekly_off": bool(entry.get("is_weekly_off")),
                }
            )

    assigned_days.sort(key=lambda item: (item["date"], item["roster_id"]))

    return {
        "employee_id": employee_key,
        "company_id": str(employee.company_id),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "employment_status": employee.employment_status,
        "weekly_off_day": _weekday(employee.weekly_off_day),
        "availability": {
            "from": _hm(employee.available_from),
            "to": _hm(employee.available_to),
        },
        "assigned_days": assigned_days,
        "assigned_day_count": len(assigned_days),
    }


# --------------------------------------------------------------------------- #
# Client level
# --------------------------------------------------------------------------- #
def get_clients(company_id: str, active_only: bool = False) -> list[dict[str, Any]]:
    """Return the company's clients with their JSON configuration."""
    queryset = Client.objects.filter(company_id=company_id)
    if active_only:
        queryset = queryset.filter(is_active=True)
    return [_client_dict(client) for client in queryset.order_by("name")]


def get_client_data(client_id: str) -> dict[str, Any]:
    """Return one client with processes, public holidays and staffing needs."""
    client = Client.objects.select_related("company").get(pk=client_id)
    data = _client_dict(client)
    data["company"] = {"id": str(client.company_id), "name": client.company.name}
    return data


def get_client_processes(client_id: str) -> list[dict[str, Any]]:
    """Return the client's ``processes`` JSON list (empty when not configured)."""
    client = Client.objects.only("id", "processes").get(pk=client_id)
    processes = client.processes if isinstance(client.processes, list) else []
    return [dict(process) for process in processes if isinstance(process, dict)]


def get_client_requirements(client_id: str) -> dict[str, Any]:
    """Return the client's staffing requirements, normalised for the engine."""
    client = Client.objects.only("id", "name", "staffing_requirements").get(pk=client_id)
    requirements = (
        client.staffing_requirements
        if isinstance(client.staffing_requirements, dict)
        else {}
    )
    return {
        "client_id": str(client.id),
        "client_name": client.name,
        "min_staff_per_day": requirements.get("min_staff_per_day"),
        "min_staff_per_process": requirements.get("min_staff_per_process") or {},
        "recommended_headcount": requirements.get("recommended_headcount"),
        "supervisor_ratio": requirements.get("supervisor_ratio"),
        "staffing_requirements": requirements,
    }


# --------------------------------------------------------------------------- #
# Scheduling level
# --------------------------------------------------------------------------- #
def get_operating_rules(
    company_id: str, client_id: str | None = None
) -> list[dict[str, Any]]:
    """Return the company's active operating rules.

    With ``client_id`` the result is narrowed to that client's rules plus the
    company-wide rules (``client`` is null), which are the ones that apply to
    the client. Inactive rules are never returned.
    """
    queryset = OperatingRule.objects.filter(
        company_id=company_id, is_active=True
    ).select_related("client")

    if client_id:
        queryset = queryset.filter(Q(client_id=client_id) | Q(client__isnull=True))

    return [_rule_dict(rule) for rule in queryset.order_by("process", "id")]


def get_pods(company_id: str) -> list[dict[str, Any]]:
    """Return the company's pods with lead and member counts."""
    pods = (
        Pod.objects.filter(company_id=company_id)
        .select_related("lead")
        .annotate(member_count=Count("members"))
        .order_by("name")
    )
    return [
        {
            "id": str(pod.id),
            "company_id": str(pod.company_id),
            "name": pod.name,
            "description": pod.description,
            "lead": (
                None
                if pod.lead is None
                else {
                    "id": str(pod.lead_id),
                    "employee_code": pod.lead.employee_code,
                    "full_name": pod.lead.full_name,
                }
            ),
            "member_count": pod.member_count,
        }
        for pod in pods
    ]


def get_existing_roster(
    company_id: str, month: int, year: int
) -> dict[str, Any] | None:
    """Return the roster already stored for the company/month, or ``None``."""
    _validate_period(month, year)
    roster = Roster.objects.filter(
        company_id=company_id, month=month, year=year
    ).first()
    return None if roster is None else _roster_dict(roster)


# --------------------------------------------------------------------------- #
# Combined scheduling input
# --------------------------------------------------------------------------- #
def get_schedule_input(company_id: str, month: int, year: int) -> dict[str, Any]:
    """Collect everything the engine needs for one company and month.

    The dictionary contains the company, its active employees (with weekly off,
    availability and current assignment), active clients (processes, public
    holidays, staffing requirements), pods, active operating rules, the roster
    already stored for that month (if any) and period metadata.

    It uses a fixed, small number of queries (one per collection) regardless of
    how many employees, clients or pods the company has.

    Raises ``Company.DoesNotExist`` for an unknown company and ``ValueError``
    for an out-of-range month/year.
    """
    _validate_period(month, year)

    company = get_company_data(company_id)
    employees = get_employees(
        company_id, {"employment_status": list(_SCHEDULABLE_STATUSES)}
    )
    clients = get_clients(company_id, active_only=True)
    operating_rules = get_operating_rules(company_id)
    pods = get_pods(company_id)
    existing_roster = get_existing_roster(company_id, month, year)

    days_in_month = calendar.monthrange(year, month)[1]
    first_day = date(year, month, 1)

    return {
        "company": company,
        "period": {
            "month": month,
            "year": year,
            "month_name": calendar.month_name[month],
            "start_date": first_day.isoformat(),
            "end_date": date(year, month, days_in_month).isoformat(),
            "days_in_month": days_in_month,
            "first_weekday": _weekday(first_day.weekday()),
        },
        "employees": employees,
        "employee_assignments": {
            employee["id"]: {
                "current_assignment": employee["current_assignment"],
                "assignments": employee.get("assignments", []),
            } for employee in employees
        },
        "clients": clients,
        "pods": pods,
        "operating_rules": operating_rules,
        "existing_roster": existing_roster,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }
