"""Alpha 2 of the Smart Roster scheduling algorithm.

Pure Python: the module consumes the dictionary produced by
``roster.services.data_fetcher.get_schedule_input()`` and never touches the
Django ORM, Supabase or the database. It follows the hard constraints in
``SCHEDULING_CONSTRAINTS.md`` (ownership, schedulable status, process
eligibility, weekly off / approved leave, availability, operating calendars,
one assignment per employee per date and ``max_consecutive_working_days``) and
reports every requirement it cannot fill instead of violating them.

Alpha 1 strategy (retained): deterministic greedy allocation, dates ascending,
clients and processes in input order, conflict per unfilled requirement.

Alpha 2 additions
-----------------
* Candidates are ranked by total period workload, weekend/holiday load,
  client/process continuity, current consecutive-day run and employee code.
  Hard constraints are evaluated first and are never overridden by the score.
* Workload balancing across the month, including weekends and public holidays.
* Structured conflicts: id, type, severity, counts, affected employees, pod
  recipient metadata, client-safe description, suggested action and status.
* A final validation pass re-checks the generated assignments and rejects any
  that would break a hard constraint, reporting them as critical conflicts.
* Recipient and validation summaries for the API and the website.

The weekly off day is still treated as mandatory unavailability (a
conservative choice; ``SCHEDULING_CONSTRAINTS.md`` SC-1 describes it as a
preference, so this implementation can report a gap where a trade-off would be
allowed).

Known gaps in the input (see ``MISSING_INPUT_FIELDS``) are reported rather than
invented; unused optional keys are ignored.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Iterable

__all__ = [
    "ALGORITHM_VERSION",
    "MISSING_INPUT_FIELDS",
    "CONFLICT_TYPES",
    "SEVERITIES",
    "generate_roster",
    "allocate_roster",
    "validate_roster",
    "get_period_dates",
    "find_operating_rule",
    "is_operational_day",
    "required_headcount",
    "process_eligibility",
    "unavailability_reason",
]

ALGORITHM_VERSION = "0.2-alpha"

#: Fields the algorithm would use if the data fetcher supplied them.
MISSING_INPUT_FIELDS = (
    "approved leave / date-specific unavailability: not part of the current "
    "schema or get_schedule_input(); accepted through the optional "
    "`unavailability` input key ([{employee_id, date, reason}]) when callers "
    "have that data",
    "employee working-day preference and contractual monthly limits are not "
    "stored, so balancing only uses workload recorded during this run",
)

SCHEDULABLE_STATUSES = {"active", "probation"}
WEEKDAY_NAMES = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
SUNDAY = 6

REQUIRED_INPUT_KEYS = ("company", "period", "employees", "clients", "operating_rules")

# Conflict taxonomy and severities used by the algorithm, the API and the UI.
CONFLICT_TYPES = {
    "staffing_shortage": "Required client/process coverage could not be filled.",
    "employee_unavailability": "Eligible employees were unavailable on the date.",
    "eligibility_issue": "No employee satisfies the client/process eligibility.",
    "assignment_conflict": "Eligible employees were already assigned that day.",
    "operating_calendar": "Process configuration conflicts with its operating rule.",
    "invalid_data": "Scheduling configuration is missing or inconsistent.",
}
SEVERITIES = ("critical", "high", "medium", "low")

_CONFLICT_NAMESPACE = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")

_SAFE_CAUSES = {
    "staffing_shortage": "team availability constraints",
    "employee_unavailability": "planned rest days and approved leave",
    "eligibility_issue": "no suitable staff were available",
    "assignment_conflict": "staff were already committed to other work",
    "operating_calendar": "a calendar configuration mismatch",
    "invalid_data": "a configuration issue",
}


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _minutes(value: str | None) -> int | None:
    """Convert ``HH:MM`` to minutes since midnight."""
    if not value:
        return None
    hours, _, minutes = value.partition(":")
    return int(hours) * 60 + int(minutes or 0)


def _date_range(start: date, end: date) -> list[date]:
    return [date.fromordinal(ordinal) for ordinal in range(start.toordinal(), end.toordinal() + 1)]


def _weekly_off_index(employee: dict[str, Any]) -> int | None:
    weekly_off = employee.get("weekly_off_day") or {}
    index = weekly_off.get("index")
    return index if isinstance(index, int) else None


def _pod_id(employee: dict[str, Any]) -> str | None:
    pod = employee.get("pod")
    return str(pod["id"]) if isinstance(pod, dict) and pod.get("id") else None


def _pod_lead_directory(schedule_input: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Map pod id -> recipient metadata, using only real pod/lead ids."""
    directory: dict[str, dict[str, Any]] = {}
    for pod in schedule_input.get("pods") or []:
        if not isinstance(pod, dict) or not pod.get("id"):
            continue
        lead = pod.get("lead")
        if not isinstance(lead, dict) or not lead.get("id"):
            continue
        directory[str(pod["id"])] = {
            "pod_id": str(pod["id"]),
            "pod_name": pod.get("name"),
            "pod_lead_id": str(lead["id"]),
            "pod_lead_name": lead.get("full_name"),
        }
    return directory


def get_period_dates(period: dict[str, Any]) -> list[date]:
    """Return every date covered by the scheduling period (inclusive)."""
    start = _parse_date(period["start_date"])
    end = _parse_date(period["end_date"])
    if end < start:
        raise ValueError("period.end_date must be on or after period.start_date.")
    return _date_range(start, end)


def _client_ids(rule: dict[str, Any]) -> str | None:
    client = rule.get("client")
    return client.get("id") if isinstance(client, dict) else None


def find_operating_rule(
    rules: Iterable[dict[str, Any]], client_id: str, process_code: str
) -> dict[str, Any] | None:
    """Return the most specific rule for a client/process pair.

    Specificity order: client + process, client only, company-wide + process,
    company-wide only. Ties keep the first rule in input order.
    """
    best: dict[str, Any] | None = None
    best_score = (-1, -1)

    for rule in rules:
        rule_client_id = _client_ids(rule)
        rule_process = rule.get("process") or None

        if rule_client_id is not None and rule_client_id != client_id:
            continue
        if rule_process is not None and rule_process != process_code:
            continue

        score = (1 if rule_client_id else 0, 1 if rule_process else 0)
        if score > best_score:
            best, best_score = rule, score

    return best


def is_operational_day(
    rule: dict[str, Any] | None, day: date, holiday_dates: set[str]
) -> tuple[bool, str | None]:
    """Return ``(operational, reason)`` for a rule on a given date."""
    if rule is None:
        return False, "no operating rule configured"

    weekday = day.weekday()
    weekdays = rule.get("operating_weekdays") or []

    if weekday not in weekdays:
        return False, f"{WEEKDAY_NAMES[weekday]} is not an operating weekday"
    if weekday == SUNDAY and not rule.get("sunday_operational"):
        return False, "Sunday operations are disabled for this rule"
    if day.isoformat() in holiday_dates and not rule.get("public_holiday_operational"):
        return False, "public holiday: operations disabled for this rule"

    return True, None


def required_headcount(
    client: dict[str, Any], process_code: str, rule: dict[str, Any]
) -> int:
    """Employees needed per operating day for one client process.

    Uses the larger of the process minimum (``staffing_requirements.
    min_staff_per_process``) and the operating rule's ``min_staff_per_day``,
    with a floor of one so a configured process is never silently ignored.
    """
    staffing = client.get("staffing_requirements") or {}
    per_process = staffing.get("min_staff_per_process") or {}
    process_minimum = per_process.get(process_code) or 0
    rule_minimum = rule.get("min_staff_per_day") or 0
    return max(rule_minimum, process_minimum, 1)


def process_eligibility(
    employee: dict[str, Any], process_code: str
) -> tuple[bool, str | None]:
    """Coarse process eligibility based on the employee's current process.

    An employee with no recorded process can work any process; one who is
    currently assigned to a process only works that process. This mirrors the
    limited eligibility data the schema actually stores.
    """
    current_process = (employee.get("current_assignment") or {}).get("process")
    if not current_process or current_process == process_code:
        return True, None
    return False, f"assigned to process '{current_process}'"


def _shift_covers_availability(
    employee: dict[str, Any], rule: dict[str, Any]
) -> tuple[bool, str | None]:
    availability = employee.get("availability") or {}
    shift = rule.get("shift") or {}
    available_from, available_to = _minutes(availability.get("from")), _minutes(availability.get("to"))
    shift_start, shift_end = _minutes(shift.get("start")), _minutes(shift.get("end"))

    if available_from is not None and shift_start is not None and shift_start < available_from:
        return False, "shift starts before availability"
    if available_to is not None and shift_end is not None and shift_end > available_to:
        return False, "shift ends after availability"
    return True, None


def _leave_index(unavailability: Iterable[dict[str, Any]]) -> dict[tuple[str, str], str]:
    index: dict[tuple[str, str], str] = {}
    for item in unavailability or []:
        employee_id = item.get("employee_id")
        day = item.get("date")
        if not employee_id or not day:
            continue
        index[(str(employee_id), str(day))] = item.get("reason") or "unavailable"
    return index


def unavailability_reason(
    employee: dict[str, Any],
    day: date,
    rule: dict[str, Any],
    assignments: dict[tuple[str, str], dict[str, Any]],
    leave: dict[tuple[str, str], str],
) -> str | None:
    """Return why the employee cannot work that date, or ``None`` if free."""
    iso = day.isoformat()
    employee_id = employee["id"]

    leave_reason = leave.get((employee_id, iso))
    if leave_reason:
        return f"approved leave ({leave_reason})"

    weekly_off = _weekly_off_index(employee)
    if weekly_off is not None and day.weekday() == weekly_off:
        return "weekly off day"

    if employee.get("employment_status") not in SCHEDULABLE_STATUSES:
        return f"employment status '{employee.get('employment_status')}'"

    fits, reason = _shift_covers_availability(employee, rule)
    if not fits:
        return reason

    existing = assignments.get((employee_id, iso))
    if existing is not None:
        return f"already assigned to {existing.get('client_name')} ({existing.get('process')})"

    return None


# --------------------------------------------------------------------------- #
# Structured conflicts
# --------------------------------------------------------------------------- #
def _conflict_id(
    conflict_type: str, day: date | None, client_id: str | None, process: str | None, key: str
) -> str:
    seed = "|".join(
        [
            conflict_type,
            day.isoformat() if day else "",
            str(client_id or ""),
            str(process or ""),
            key,
        ]
    )
    return f"CONFLICT-{uuid.uuid5(_CONFLICT_NAMESPACE, seed).hex[:12].upper()}"


def _client_description(conflict_type: str, required: int, allocated: int, process: str | None) -> str:
    """A client-safe explanation: no employee ids, codes, names or leave reasons."""
    label = process or "support"
    missing = max(required - allocated, 0)
    if conflict_type == "operating_calendar":
        return (
            f"The configured calendar for {label} does not fully match its operating rule; "
            "coverage may be unavailable on some dates."
        )
    if conflict_type == "invalid_data":
        return f"Coverage for {label} could not be planned because a configuration item is missing."
    return (
        f"{label}: {allocated} of {required} required positions are staffed"
        + (f" ({missing} still needed)" if missing else "")
        + "."
    )


def _suggested_action(conflict_type: str, missing: int) -> str:
    if conflict_type == "eligibility_issue":
        return "Assign at least one employee to this client process or adjust the process requirement."
    if conflict_type == "assignment_conflict":
        return "Review other client assignments for the date or add more eligible staff."
    if conflict_type == "employee_unavailability":
        return "Move a rest day, approve back-up staff, or reduce the requirement for this date."
    if conflict_type == "operating_calendar":
        return "Align the process operating days with its operating rule."
    if conflict_type == "invalid_data":
        return "Complete the missing scheduling configuration and regenerate the roster."
    if missing:
        return "Add eligible staff, adjust the headcount, or accept the documented gap."
    return "Review the client minimum staffing configuration for this date."


def _make_conflict(
    *,
    conflict_type: str,
    severity: str,
    day: date | None,
    client: dict[str, Any] | None,
    process: str | None,
    required: int,
    allocated: int,
    reason: str,
    schedule_input: dict[str, Any],
    pod_directory: dict[str, dict[str, Any]],
    affected_employees: Iterable[dict[str, Any]] = (),
    description: str | None = None,
    suggested_action: str | None = None,
    dedupe_key: str = "",
    client_visible: bool = True,
) -> dict[str, Any]:
    """Build one structured conflict with routing metadata and legacy keys."""
    company = schedule_input.get("company") or {}
    client_id = client.get("id") if client else None
    affected = list(affected_employees)
    missing = max(required - allocated, 0)

    pod_ids: list[str] = []
    seen_pods: set[str] = set()
    affected_ids: list[str] = []
    seen_employees: set[str] = set()
    for employee in affected:
        employee_id = str(employee.get("id"))
        if employee_id not in seen_employees:
            seen_employees.add(employee_id)
            affected_ids.append(employee_id)
        pod_id = _pod_id(employee)
        if pod_id and pod_id not in seen_pods:
            seen_pods.add(pod_id)
            pod_ids.append(pod_id)

    pod_leads = [pod_directory[pod_id] for pod_id in pod_ids if pod_id in pod_directory]

    recipients = {
        "company": {"company_id": str(company.get("id")), "visible": True},
        "pod_leads": pod_leads,
        "client": {
            "client_id": str(client_id) if client_id else None,
            "client_name": client.get("name") if client else None,
            "visible": bool(client_id and client_visible),
        },
    }

    return {
        "conflict_id": _conflict_id(conflict_type, day, client_id, process, dedupe_key),
        "conflict_type": conflict_type,
        "severity": severity,
        "date": day.isoformat() if day else None,
        "company_id": str(company.get("id")),
        "client_id": client_id,
        "client_name": client.get("name") if client else None,
        "process": process,
        "pod_ids": pod_ids,
        "affected_employee_ids": affected_ids,
        "required_count": required,
        "allocated_count": allocated,
        "missing_count": missing,
        "description": description
        or f"{reason} ({allocated}/{required} allocated; {missing} missing)"
        if missing
        else reason,
        "client_description": _client_description(conflict_type, required, allocated, process),
        "suggested_action": suggested_action
        or _suggested_action(conflict_type, missing),
        "status": "open",
        "recipients": recipients,
        # Alpha 1 compatibility keys used by the existing roster UI/tests.
        "required": required,
        "allocated": allocated,
        "missing": missing,
        "reason": reason,
    }


def _dedupe_conflicts(conflicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for conflict in conflicts:
        key = conflict["conflict_id"]
        if key in seen:
            continue
        seen.add(key)
        unique.append(conflict)
    return unique


# --------------------------------------------------------------------------- #
# Candidate selection and ranking
# --------------------------------------------------------------------------- #
def _exclusion_category(
    employee: dict[str, Any],
    day: date,
    rule: dict[str, Any],
    assignments: dict[tuple[str, str], dict[str, Any]],
    leave: dict[tuple[str, str], str],
) -> str | None:
    """Classify why an employee is unavailable (used for conflict typing)."""
    reason = unavailability_reason(employee, day, rule, assignments, leave)
    if reason is None:
        return None
    if reason.startswith("already assigned"):
        return "assignment_conflict"
    if reason.startswith("approved leave"):
        return "leave"
    if reason == "weekly off day":
        return "weekly_off"
    if "availability" in reason:
        return "availability"
    if "employment status" in reason:
        return "status"
    return "other"


def _candidate_key(
    employee: dict[str, Any],
    client: dict[str, Any],
    process_code: str,
    day: date,
    workload: dict[str, int],
    weekend_workload: dict[str, int],
    streaks: dict[str, tuple[date, int]],
) -> tuple:
    """Ordered soft ranking; deterministic and explainable.

    1. total working days in the period (workload balance)
    2. weekends/public holidays already worked (fair share of unsocial days)
    3. continuity with the employee's current client and process
    4. current consecutive-day run (prefer giving the shorter run more work)
    5. employee code, then id (stable tie-break)
    """
    employee_id = employee["id"]
    assignment = employee.get("current_assignment") or {}
    current_client = (assignment.get("client") or {}).get("id")
    continuity = int(current_client == client.get("id")) + int(
        assignment.get("process") == process_code
    )

    last_day, run = streaks.get(employee_id, (None, 0))
    continuing = last_day is not None and (day - last_day).days == 1
    current_run = run if continuing else 0

    return (
        workload.get(employee_id, 0),
        weekend_workload.get(employee_id, 0),
        -continuity,
        current_run,
        employee["employee_code"],
        employee_id,
    )


def _collect_candidates(
    employees: Iterable[dict[str, Any]],
    client: dict[str, Any],
    process_code: str,
    rule: dict[str, Any],
    day: date,
    assignments: dict[tuple[str, str], dict[str, Any]],
    leave: dict[tuple[str, str], str],
    workload: dict[str, int],
    weekend_workload: dict[str, int],
    streaks: dict[str, tuple[date, int]],
    consecutive_limit: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split employees into ranked candidates and structured exclusions."""
    available: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    for employee in employees:
        if employee.get("company_id") != client.get("company_id"):
            excluded.append(
                {
                    "employee_id": employee["id"],
                    "employee_code": employee["employee_code"],
                    "reason": "different company",
                    "category": "company",
                }
            )
            continue

        eligible, reason = process_eligibility(employee, process_code)
        if not eligible:
            excluded.append(
                {
                    "employee_id": employee["id"],
                    "employee_code": employee["employee_code"],
                    "reason": reason,
                    "category": "eligibility",
                }
            )
            continue

        unavailable = unavailability_reason(employee, day, rule, assignments, leave)
        if unavailable:
            category = _exclusion_category(employee, day, rule, assignments, leave) or "other"
            excluded.append(
                {
                    "employee_id": employee["id"],
                    "employee_code": employee["employee_code"],
                    "reason": unavailable,
                    "category": category,
                    "_employee": employee,
                }
            )
            continue

        # HC-5: never exceed the rule's maximum consecutive working days.
        limit = consecutive_limit
        if limit is None:
            rule_limit = rule.get("max_consecutive_working_days")
            limit = rule_limit if isinstance(rule_limit, int) and not isinstance(rule_limit, bool) else None
        if limit and limit > 0:
            last_day, run = streaks.get(employee["id"], (None, 0))
            continuing = last_day is not None and (day - last_day).days == 1
            if continuing and run >= limit:
                excluded.append(
                    {
                        "employee_id": employee["id"],
                        "employee_code": employee["employee_code"],
                        "reason": f"would exceed {limit} consecutive working days",
                        "category": "consecutive",
                        "_employee": employee,
                    }
                )
                continue

        available.append(employee)

    available.sort(
        key=lambda item: _candidate_key(
            item, client, process_code, day, workload, weekend_workload, streaks
        )
    )
    excluded.sort(key=lambda item: (item["employee_code"], item["reason"]))
    return available, excluded


def _explain(excluded: list[dict[str, Any]], limit: int = 4) -> str:
    if not excluded:
        return "no eligible employees for this process"
    parts = [f"{item['employee_code']} ({item['reason']})" for item in excluded[:limit]]
    if len(excluded) > limit:
        parts.append(f"and {len(excluded) - limit} more")
    return "excluded: " + "; ".join(parts)


def _gap_conflict_type(excluded: list[dict[str, Any]], pool_size: int) -> str:
    """Name the underlying cause of a gap without duplicating conflicts."""
    if pool_size == 0:
        return "eligibility_issue"
    categories = {item["category"] for item in excluded}
    if categories and categories <= {"assignment_conflict"}:
        return "assignment_conflict"
    if categories and categories <= {"leave", "weekly_off", "availability", "consecutive"}:
        return "employee_unavailability"
    return "staffing_shortage"


# --------------------------------------------------------------------------- #
# Allocation
# --------------------------------------------------------------------------- #
def _operator_dates(client: dict[str, Any]) -> set[str]:
    return {
        holiday["date"]
        for holiday in client.get("public_holidays") or []
        if isinstance(holiday, dict) and holiday.get("date")
    }


def _allocation_entry(
    client: dict[str, Any], process_code: str, rule: dict[str, Any], is_holiday: bool
) -> dict[str, Any]:
    shift = rule.get("shift") or {}
    return {
        "client": client.get("id"),
        "client_name": client.get("name"),
        "process": process_code,
        "shift_start": shift.get("start"),
        "shift_end": shift.get("end"),
        "status": "working",
        "is_weekly_off": False,
        "is_public_holiday": is_holiday,
    }


def _calendar_conflicts(
    client: dict[str, Any],
    rule: dict[str, Any],
    process: dict[str, Any],
    schedule_input: dict[str, Any],
    pod_directory: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Report process/rule calendar mismatches once per client process."""
    configured_days = process.get("operating_days")
    if not isinstance(configured_days, list) or not configured_days:
        return []
    rule_days = set(rule.get("operating_weekdays") or [])
    if client.get("public_holidays") and not rule.get("public_holiday_operational"):
        # Holidays closed by policy are not a mismatch; just note the rule days.
        pass
    unexpected = sorted(set(configured_days) - rule_days)
    if not unexpected:
        return []
    names = ", ".join(WEEKDAY_NAMES[day] for day in unexpected if 0 <= day <= 6)
    handicap = f"process is configured to operate on {names} but the operating rule excludes those days"
    return [
        _make_conflict(
            conflict_type="operating_calendar",
            severity="medium",
            day=_parse_date(schedule_input["period"]["start_date"]),
            client=client,
            process=process.get("code"),
            required=0,
            allocated=0,
            reason=handicap,
            schedule_input=schedule_input,
            pod_directory=pod_directory,
            description=f"{client.get('name')} process '{process.get('code')}': {handicap}.",
            dedupe_key="calendar",
        )
    ]


def allocate_roster(
    schedule_input: dict[str, Any]
) -> tuple[dict[tuple[str, str], dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Allocate employees and return ``(assignments, conflicts, counters)``.

    ``assignments`` is keyed by ``(employee_id, ISO date)``. Allocation is
    deterministic: dates ascending, clients in input order, processes in input
    order, then candidates by the Alpha 2 ranking (workload, weekend load,
    continuity, current run, employee code).
    """
    period_dates = get_period_dates(schedule_input["period"])
    employees = schedule_input["employees"]
    clients = schedule_input["clients"]
    rules = schedule_input["operating_rules"]
    leave = _leave_index(schedule_input.get("unavailability") or [])
    pod_directory = _pod_lead_directory(schedule_input)

    assignments: dict[tuple[str, str], dict[str, Any]] = {}
    workload: dict[str, int] = {employee["id"]: 0 for employee in employees}
    weekend_workload: dict[str, int] = {employee["id"]: 0 for employee in employees}
    streaks: dict[str, tuple[date, int]] = {}
    conflicts: list[dict[str, Any]] = []
    counters = {
        "requirements": 0,
        "requirement_rows": 0,
        "fulfilled_rows": 0,
        "filled": 0,
        "unfilled": 0,
    }

    for day in period_dates:
        iso = day.isoformat()
        is_weekend = day.weekday() >= 5

        for client in clients:
            # HC-2: inactive clients are never staffed.
            if client.get("is_active") is False:
                continue

            holiday_dates = _operator_dates(client)
            is_holiday = iso in holiday_dates
            scheduled_today: set[str] = set()
            requirements_today = 0

            for process in client.get("processes") or []:
                process_code = process.get("code") if isinstance(process, dict) else None
                if not process_code:
                    continue

                rule = find_operating_rule(rules, client["id"], process_code)
                if rule is None:
                    conflicts.append(
                        _make_conflict(
                            conflict_type="invalid_data",
                            severity="high",
                            day=day,
                            client=client,
                            process=process_code,
                            required=0,
                            allocated=0,
                            reason="no operating rule configured for this process; skipped",
                            schedule_input=schedule_input,
                            pod_directory=pod_directory,
                            description=(
                                f"No operating rule is configured for {client.get('name')} "
                                f"process '{process_code}', so its requirement cannot be scheduled."
                            ),
                            dedupe_key="missing-rule",
                        )
                    )
                    continue

                conflicts.extend(
                    _calendar_conflicts(
                        client, rule, process, schedule_input, pod_directory
                    )
                )

                operational, _reason = is_operational_day(rule, day, holiday_dates)
                if not operational:
                    continue

                required = required_headcount(client, process_code, rule)
                requirements_today += required
                counters["requirements"] += required
                counters["requirement_rows"] += 1

                candidates, excluded = _collect_candidates(
                    employees,
                    client,
                    process_code,
                    rule,
                    day,
                    assignments,
                    leave,
                    workload,
                    weekend_workload,
                    streaks,
                )
                chosen = candidates[:required]

                for employee in chosen:
                    assignments[(employee["id"], iso)] = _allocation_entry(
                        client, process_code, rule, is_holiday
                    )
                    workload[employee["id"]] += 1
                    if is_weekend or is_holiday:
                        weekend_workload[employee["id"]] += 1
                    scheduled_today.add(employee["id"])
                    last_day, run = streaks.get(employee["id"], (None, 0))
                    streaks[employee["id"]] = (
                        day,
                        run + 1 if last_day is not None and (day - last_day).days == 1 else 1,
                    )

                counters["filled"] += len(chosen)
                if len(chosen) == required:
                    counters["fulfilled_rows"] += 1
                else:
                    counters["unfilled"] += required - len(chosen)
                    gap_type = _gap_conflict_type(excluded, len(candidates) + len(excluded))
                    affected = [item["_employee"] for item in excluded if "_employee" in item]
                    conflicts.append(
                        _make_conflict(
                            conflict_type=gap_type,
                            severity="high",
                            day=day,
                            client=client,
                            process=process_code,
                            required=required,
                            allocated=len(chosen),
                            reason=_explain(excluded),
                            schedule_input=schedule_input,
                            pod_directory=pod_directory,
                            affected_employees=affected,
                            description=(
                                f"{client.get('name')} '{process_code}' on {iso}: "
                                f"{required} required, {len(chosen)} allocated, "
                                f"{required - len(chosen)} missing. "
                                f"Underlying cause: {CONFLICT_TYPES[gap_type]} "
                                f"{_explain(excluded)}"
                            ),
                            dedupe_key=f"{iso}",
                        )
                    )

            # Client-wide minimum staffing across all processes for the day.
            minimum = (client.get("staffing_requirements") or {}).get("min_staff_per_day") or 0
            if requirements_today and minimum and len(scheduled_today) < minimum:
                conflicts.append(
                    _make_conflict(
                        conflict_type="staffing_shortage",
                        severity="medium",
                        day=day,
                        client=client,
                        process=None,
                        required=minimum,
                        allocated=len(scheduled_today),
                        reason="client daily minimum staffing not met",
                        schedule_input=schedule_input,
                        pod_directory=pod_directory,
                        description=(
                            f"{client.get('name')} day minimum is {minimum} but only "
                            f"{len(scheduled_today)} employees were staffed on {iso}."
                        ),
                        dedupe_key=f"client-min-{iso}",
                    )
                )

    return assignments, _dedupe_conflicts(conflicts), counters


# --------------------------------------------------------------------------- #
# Final validation
# --------------------------------------------------------------------------- #
    # HC-5 consecutive-day check over the final assignment set.
    by_employee: dict[str, list[date]] = {}
    for employee_id, iso in assignments:
        by_employee.setdefault(employee_id, []).append(_parse_date(iso))

    for employee_id, days in by_employee.items():
        days.sort()
        run = 1
        for index in range(1, len(days)):
            if (days[index] - days[index - 1]).days == 1:
                run += 1
            else:
                run = 1
            if run > 7:  # absolute safety net; per-rule caps are checked below
                break
        employee = employees.get(employee_id)
        if employee is None:
            continue
        # Use the most restrictive configured cap for this employee.
        caps = [
            rule.get("max_consecutive_working_days")
            for rule in rules
            if isinstance(rule.get("max_consecutive_working_days"), int)
        ]
        cap = min(caps) if caps else None
        run = 1
        for index in range(1, len(days)):
            run = run + 1 if (days[index] - days[index - 1]).days == 1 else 1
            if cap and run > cap:
                invalid.append((employee_id, days[index].isoformat()))
                errors.append(
                    {
                        "code": "consecutive_days",
                        "date": days[index].isoformat(),
                        "employee_id": employee_id,
                        "client_id": None,
                        "process": None,
                        "description": (
                            f"{employee['employee_code']} would work more than "
                            f"{cap} consecutive days."
                        ),
                    }
                )
                break

    return errors, invalid, len(assignments)


def _validate_assignments(
    schedule_input: dict[str, Any],
    assignments: dict[tuple[str, str], dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[tuple[str, str]], int]:
    """Re-check every generated assignment against the hard constraints.

    Returns ``(errors, invalid_keys, checked)``. Invalid assignments must be
    removed by the caller; they are never silently kept.
    """
    employees = {employee["id"]: employee for employee in schedule_input["employees"]}
    clients = {client["id"]: client for client in schedule_input["clients"]}
    rules = schedule_input["operating_rules"]
    leave = _leave_index(schedule_input.get("unavailability") or [])
    period_dates = {day.isoformat() for day in get_period_dates(schedule_input["period"])}
    company_id = str((schedule_input.get("company") or {}).get("id"))

    errors: list[dict[str, Any]] = []
    invalid: list[tuple[str, str]] = []

    for (employee_id, iso), entry in list(assignments.items()):
        def fail(code: str, message: str) -> None:
            errors.append(
                {
                    "code": code,
                    "date": iso,
                    "employee_id": employee_id,
                    "client_id": entry.get("client"),
                    "process": entry.get("process"),
                    "description": message,
                }
            )
            invalid.append((employee_id, iso))

        employee = employees.get(employee_id)
        if employee is None:
            fail("unknown_employee", f"Employee {employee_id} is not part of this company.")
            continue
        if iso not in period_dates:
            fail("outside_period", f"{iso} is outside the roster period.")
            continue
        if str(employee.get("company_id")) != company_id:
            fail("cross_company", f"{employee['employee_code']} belongs to another company.")
            continue
        if employee.get("employment_status") not in SCHEDULABLE_STATUSES:
            fail(
                "not_schedulable",
                f"{employee['employee_code']} has status '{employee.get('employment_status')}'.",
            )
            continue

        client = clients.get(entry.get("client"))
        if client is None:
            fail("unknown_client", f"Assignment client {entry.get('client')} is not in this roster.")
            continue
        if str(client.get("company_id")) != company_id:
            fail("cross_company_client", f"{client.get('name')} belongs to another company.")
            continue
        if client.get("is_active") is False:
            fail("inactive_client", f"{client.get('name')} is inactive.")
            continue

        process_code = entry.get("process")
        configured = {
            item.get("code")
            for item in client.get("processes") or []
            if isinstance(item, dict)
        }
        if process_code not in configured:
            fail(
                "unknown_process",
                f"Process '{process_code}' is not configured for {client.get('name')}.",
            )
            continue

        rule = find_operating_rule(rules, client["id"], process_code)
        if rule is None:
            fail("missing_rule", f"No operating rule exists for {client.get('name')} / {process_code}.")
            continue

        day = _parse_date(iso)
        operational, reason = is_operational_day(rule, day, _operator_dates(client))
        if not operational:
            fail("closed_day", f"{client.get('name')} is closed on {iso}: {reason}.")
            continue

        if (employee_id, iso) in leave:
            fail("approved_leave", f"{employee['employee_code']} is on approved leave on {iso}.")
            continue
        weekly_off = _weekly_off_index(employee)
        if weekly_off is not None and day.weekday() == weekly_off:
            fail("weekly_off", f"{employee['employee_code']} is on weekly off on {iso}.")
            continue
        fits, availability_reason = _shift_covers_availability(employee, rule)
        if not fits:
            fail("unavailable", f"{employee['employee_code']}: {availability_reason}.")
            continue

    # HC-5 consecutive-day check over the final assignment set.
    by_employee: dict[str, list[date]] = {}
    for employee_id, iso in assignments:
        by_employee.setdefault(employee_id, []).append(_parse_date(iso))

    for employee_id, days in by_employee.items():
        days.sort()
        run = 1
        for index in range(1, len(days)):
            if (days[index] - days[index - 1]).days == 1:
                run += 1
            else:
                run = 1
            if run > 7:  # absolute safety net; per-rule caps are checked below
                break
        employee = employees.get(employee_id)
        if employee is None:
            continue
        # Use the most restrictive configured cap for this employee.
        caps = [
            rule.get("max_consecutive_working_days")
            for rule in rules
            if isinstance(rule.get("max_consecutive_working_days"), int)
        ]
        cap = min(caps) if caps else None
        run = 1
        for index in range(1, len(days)):
            run = run + 1 if (days[index] - days[index - 1]).days == 1 else 1
            if cap and run > cap:
                invalid.append((employee_id, days[index].isoformat()))
                errors.append(
                    {
                        "code": "consecutive_days",
                        "date": days[index].isoformat(),
                        "employee_id": employee_id,
                        "client_id": None,
                        "process": None,
                        "description": (
                            f"{employee['employee_code']} would work more than "
                            f"{cap} consecutive days."
                        ),
                    }
                )
                break

    return errors, invalid, len(assignments)


def validate_roster(
    schedule_input: dict[str, Any], roster: dict[str, Any]
) -> dict[str, Any]:
    """Validate a formatted roster document (see ``validate_roster`` output).

    This is the public validation API for callers that already hold a roster
    (for example a saved ``Roster.assignments`` document). It accepts the
    formatted roster produced by ``generate_roster`` or a dict with an
    ``assignments`` key.
    """
    year = schedule_input["period"]["year"]
    month = schedule_input["period"]["month"]
    assignments: dict[tuple[str, str], dict[str, Any]] = {}
    for employee_id, entry in (roster.get("assignments") or {}).items():
        for day_text, assignment in (entry.get("days") or {}).items():
            if assignment.get("status") != "working":
                continue
            assignments[(employee_id, f"{year:04d}-{month:02d}-{int(day_text):02d}")] = assignment

    errors, invalid, _checked = _validate_assignments(schedule_input, assignments)
    return {
        "valid": not errors,
        "errors": errors,
        "invalid_assignments": [
            {"employee_id": employee_id, "date": iso} for employee_id, iso in invalid
        ],
        "checked_assignments": len(assignments),
        "checked_conflicts": len(roster.get("conflicts") or []),
    }


# --------------------------------------------------------------------------- #
# Roster formatting
# --------------------------------------------------------------------------- #
def _count_by_recipient(conflicts: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "company_conflict_count": len(conflicts),
        "pod_lead_conflict_count": sum(
            1 for conflict in conflicts if conflict["recipients"]["pod_leads"]
        ),
        "client_conflict_count": sum(
            1 for conflict in conflicts if conflict["recipients"]["client"]["visible"]
        ),
    }


def format_roster(
    schedule_input: dict[str, Any],
    assignments: dict[tuple[str, str], dict[str, Any]],
    conflicts: list[dict[str, Any]],
    counters: dict[str, int],
    validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the JSON-serialisable roster document (Alpha 1 shape retained)."""
    period_dates = get_period_dates(schedule_input["period"])
    period = schedule_input["period"]
    company = schedule_input["company"]

    employees_by_id = {employee["id"]: employee for employee in schedule_input["employees"]}

    roster: dict[str, Any] = {}
    idle: list[str] = []
    scheduled = 0

    for employee_id, employee in sorted(
        employees_by_id.items(), key=lambda item: item[1]["employee_code"]
    ):
        weekly_off = _weekly_off_index(employee)
        days: dict[str, Any] = {}

        for day in period_dates:
            entry = assignments.get((employee_id, day.isoformat()))
            if entry is not None:
                days[str(day.day)] = entry
            elif weekly_off is not None and day.weekday() == weekly_off:
                days[str(day.day)] = {"status": "weekly_off", "is_weekly_off": True}

        if days:
            roster[employee_id] = {
                "employee_code": employee["employee_code"],
                "employee_name": employee.get("full_name"),
                "days": days,
            }
        if any(days[key].get("status") == "working" for key in days):
            scheduled += 1
        else:
            idle.append(employee["employee_code"])

    existing = schedule_input.get("existing_roster") or {}
    validation = validation or {"valid": True, "errors": []}
    requirement_rows = counters.get("requirement_rows", 0)
    fulfilled_rows = counters.get("fulfilled_rows", 0)
    allocated = sum(
        1
        for entry in roster.values()
        for day in entry["days"].values()
        if day.get("status") == "working"
    )

    return {
        "company_id": company.get("id"),
        "company_name": company.get("name"),
        "period": {
            "year": period["year"],
            "month": period["month"],
            "month_name": period.get("month_name"),
            "start_date": period["start_date"],
            "end_date": period["end_date"],
            "days_in_period": len(period_dates),
        },
        "status": "draft",
        "algorithm_version": ALGORITHM_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "replaced_roster_id": existing.get("id"),
        "assignments": roster,
        "conflicts": conflicts,
        "validation": {
            "valid": bool(validation.get("valid")),
            "errors": validation.get("errors", []),
            "checked_assignments": validation.get("checked_assignments", allocated),
        },
        "recipient_summary": _count_by_recipient(conflicts),
        "summary": {
            # Alpha 1 keys, preserved for the existing website and tests.
            "employees_considered": len(employees_by_id),
            "employees_scheduled": scheduled,
            "employees_idle": idle,
            "requirement_slots": counters["requirements"],
            "filled_positions": counters["filled"],
            "unfilled_positions": counters["unfilled"],
            "conflicts": len(conflicts),
            # Alpha 2 requirement-level counters.
            "total_requirements": requirement_rows,
            "fulfilled_requirements": fulfilled_rows,
            "unfulfilled_requirements": requirement_rows - fulfilled_rows,
            "total_required_assignments": counters["requirements"],
            "total_allocated_assignments": allocated,
            "total_conflicts": len(conflicts),
        },
    }


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
def _validate_input(schedule_input: dict[str, Any]) -> None:
    if not isinstance(schedule_input, dict):
        raise ValueError("schedule_input must be the dict returned by get_schedule_input().")

    missing = [key for key in REQUIRED_INPUT_KEYS if key not in schedule_input]
    if missing:
        raise ValueError(
            "schedule_input is missing required key(s): " + ", ".join(missing)
        )

    for key in ("employees", "clients", "operating_rules"):
        if not isinstance(schedule_input[key], list):
            raise ValueError(f"schedule_input['{key}'] must be a list.")

    period = schedule_input["period"]
    for key in ("start_date", "end_date", "year", "month"):
        if key not in period:
            raise ValueError(f"schedule_input['period'] is missing '{key}'.")

    try:
        start = _parse_date(period["start_date"])
        end = _parse_date(period["end_date"])
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "schedule_input['period'].start_date/end_date must be ISO dates (YYYY-MM-DD)."
        ) from exc
    if end < start:
        raise ValueError("period.end_date must be on or after period.start_date.")

    # Reject malformed configuration instead of silently dropping requirements.
    for client in schedule_input["clients"]:
        if not isinstance(client, dict) or not client.get("id"):
            raise ValueError("Every client in schedule_input must be an object with an 'id'.")
        processes = client.get("processes")
        if processes is not None and not isinstance(processes, list):
            raise ValueError(
                f"Client {client.get('name') or client['id']} 'processes' must be a list."
            )
        for index, process in enumerate(processes or []):
            if not isinstance(process, dict) or not process.get("code"):
                raise ValueError(
                    f"Client {client.get('name') or client['id']} processes[{index}] "
                    "must be an object with a non-empty 'code'."
                )

    for employee in schedule_input["employees"]:
        if not isinstance(employee, dict) or not employee.get("id"):
            raise ValueError("Every employee in schedule_input must be an object with an 'id'.")

    for rule in schedule_input["operating_rules"]:
        weekdays = rule.get("operating_weekdays") if isinstance(rule, dict) else None
        if weekdays is None:
            continue
        invalid = (
            not isinstance(weekdays, list)
            or any(
                isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6
                for day in weekdays
            )
        )
        if invalid:
            raise ValueError(
                "operating_weekdays must be a list of integers 0 (Monday) to 6 (Sunday)."
            )


def generate_roster(schedule_input: dict[str, Any]) -> dict[str, Any]:
    """Generate a monthly roster from ``get_schedule_input()`` data.

    Returns a JSON-serialisable dictionary containing the assignments (in the
    ``Roster.assignments`` layout), structured conflicts, recipient and
    validation summaries. The function is deterministic for a given input.

    Optional input key: ``unavailability`` — ``[{"employee_id": str,
    "date": "YYYY-MM-DD", "reason": str}]``. The data fetcher does not supply
    leave data yet (see ``MISSING_INPUT_FIELDS``); when absent no leave is
    assumed and nothing is invented.
    """
    _validate_input(schedule_input)

    assignments, conflicts, counters = allocate_roster(schedule_input)
    pod_directory = _pod_lead_directory(schedule_input)

    errors, invalid_keys, checked = _validate_assignments(schedule_input, assignments)

    # Never keep an assignment that breaks a hard constraint: remove it and
    # report a critical conflict so the roster cannot be silently invalid.
    employees_by_id = {employee["id"]: employee for employee in schedule_input["employees"]}
    clients_by_id = {client["id"]: client for client in schedule_input["clients"]}
    for employee_id, iso in invalid_keys:
        entry = assignments.pop((employee_id, iso), None) or {}
        client = clients_by_id.get(entry.get("client"))
        employee = employees_by_id.get(employee_id)
        conflicts.append(
            _make_conflict(
                conflict_type="invalid_data",
                severity="critical",
                day=_parse_date(iso),
                client=client,
                process=entry.get("process"),
                required=0,
                allocated=0,
                reason=f"invalid assignment rejected for employee {employee_id}",
                schedule_input=schedule_input,
                pod_directory=pod_directory,
                affected_employees=[employee] if employee else [],
                description=(
                    f"Roster validation rejected an assignment for "
                    f"{employee['employee_code'] if employee else employee_id} on {iso}: "
                    f"{next((item['description'] for item in errors if item['date'] == iso and item['employee_id'] == employee_id), 'hard constraint violation')}"
                ),
                dedupe_key=f"{employee_id}-{iso}",
            )
        )

    conflicts = _dedupe_conflicts(conflicts)
    counters["filled"] = len(assignments)
    counters["unfilled"] = max(counters["requirements"] - counters["filled"], 0)

    validation = {
        "valid": not errors,
        "errors": errors,
        "checked_assignments": checked,
    }
    return format_roster(schedule_input, assignments, conflicts, counters, validation)
