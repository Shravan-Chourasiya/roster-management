"""Alpha version of the Smart Roster scheduling algorithm.

Pure Python: the module consumes the dictionary produced by
``roster.services.data_fetcher.get_schedule_input()`` and never touches the
Django ORM, Supabase or the database. It follows the hard constraints in
``SCHEDULING_CONSTRAINTS.md`` (eligibility, availability, operating days,
minimum staffing, one assignment per employee per day) and reports every
requirement it cannot fill instead of violating them.

Strategy: deterministic greedy allocation. For each date, client and process
the algorithm computes the required headcount, collects eligible and available
employees, orders them by current workload then employee code, and assigns the
first *n*. Remaining gaps become conflict records.

Hard constraints enforced here: same-company ownership, schedulable
employment status, process eligibility, weekly off / approved leave,
availability window covering the shift, one assignment per employee per date,
client/process operating calendars and ``max_consecutive_working_days``.
The weekly off day is treated as mandatory unavailability (a conservative
choice; ``SCHEDULING_CONSTRAINTS.md`` SC-1 describes it as a preference, so
this implementation can report a gap where a trade-off would be allowed).

Known gaps in the input (see ``MISSING_INPUT_FIELDS``) are reported rather than
invented; unused optional keys are ignored.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Iterable

__all__ = [
    "ALGORITHM_VERSION",
    "MISSING_INPUT_FIELDS",
    "generate_roster",
    "get_period_dates",
    "find_operating_rule",
    "is_operational_day",
    "required_headcount",
    "process_eligibility",
    "unavailability_reason",
]

ALGORITHM_VERSION = "0.1-alpha"

#: Fields the algorithm would use if the data fetcher supplied them.
MISSING_INPUT_FIELDS = (
    "approved leave / date-specific unavailability: not part of the current "
    "schema or get_schedule_input(); accepted through the optional "
    "`unavailability` input key ([{employee_id, date, reason}]) when callers "
    "have that data",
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
# Candidate selection
# --------------------------------------------------------------------------- #
def _collect_candidates(
    employees: Iterable[dict[str, Any]],
    client: dict[str, Any],
    process_code: str,
    rule: dict[str, Any],
    day: date,
    assignments: dict[tuple[str, str], dict[str, Any]],
    leave: dict[tuple[str, str], str],
    workload: dict[str, int],
    streaks: dict[str, tuple[date, int]],
) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """Split employees into eligible candidates and ``(code, reason)`` exclusions."""
    available: list[dict[str, Any]] = []
    excluded: list[tuple[str, str]] = []

    for employee in employees:
        if employee.get("company_id") != client.get("company_id"):
            excluded.append((employee["employee_code"], "different company"))
            continue

        eligible, reason = process_eligibility(employee, process_code)
        if not eligible:
            excluded.append((employee["employee_code"], reason))
            continue

        unavailable = unavailability_reason(employee, day, rule, assignments, leave)
        if unavailable:
            excluded.append((employee["employee_code"], unavailable))
            continue

        # HC-5: never exceed the rule's maximum consecutive working days. The
        # streak only tracks days assigned in this run; a gap resets it.
        limit = rule.get("max_consecutive_working_days")
        if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0:
            last_day, run = streaks.get(employee["id"], (None, 0))
            continuing = last_day is not None and (day - last_day).days == 1
            if continuing and run >= limit:
                excluded.append(
                    (
                        employee["employee_code"],
                        f"would exceed {limit} consecutive working days",
                    )
                )
                continue

        available.append(employee)

    # Deterministic ordering: least loaded first, then employee code.
    available.sort(
        key=lambda item: (workload.get(item["id"], 0), item["employee_code"], item["id"])
    )
    excluded.sort()
    return available, excluded


def _explain(excluded: list[tuple[str, str]], limit: int = 4) -> str:
    if not excluded:
        return "no eligible employees for this process"
    parts = [f"{code} ({reason})" for code, reason in excluded[:limit]]
    if len(excluded) > limit:
        parts.append(f"and {len(excluded) - limit} more")
    return "excluded: " + "; ".join(parts)


def _conflict(
    day: date,
    client: dict[str, Any],
    process_code: str | None,
    required: int,
    allocated: int,
    reason: str,
) -> dict[str, Any]:
    return {
        "date": day.isoformat(),
        "client_id": client.get("id"),
        "client_name": client.get("name"),
        "process": process_code,
        "required": required,
        "allocated": allocated,
        "missing": max(required - allocated, 0),
        "reason": reason,
    }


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


def allocate_roster(
    schedule_input: dict[str, Any]
) -> tuple[dict[tuple[str, str], dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Allocate employees and return ``(assignments, conflicts, counters)``.

    ``assignments`` is keyed by ``(employee_id, ISO date)``. Allocation is
    greedy and deterministic: dates ascending, clients in input order,
    processes in input order, candidates by workload then employee code.
    """
    period_dates = get_period_dates(schedule_input["period"])
    employees = schedule_input["employees"]
    clients = schedule_input["clients"]
    rules = schedule_input["operating_rules"]
    leave = _leave_index(schedule_input.get("unavailability") or [])

    assignments: dict[tuple[str, str], dict[str, Any]] = {}
    workload: dict[str, int] = {employee["id"]: 0 for employee in employees}
    streaks: dict[str, tuple[date, int]] = {}
    conflicts: list[dict[str, Any]] = []
    counters = {"requirements": 0, "filled": 0, "unfilled": 0}

    for day in period_dates:
        iso = day.isoformat()

        for client in clients:
            # HC-2: inactive clients are never staffed (the fetcher already
            # filters them; this keeps hand-built input honest too).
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
                        _conflict(
                            day,
                            client,
                            process_code,
                            0,
                            0,
                            "no operating rule configured for this process; skipped",
                        )
                    )
                    continue

                operational, _reason = is_operational_day(rule, day, holiday_dates)
                if not operational:
                    continue

                required = required_headcount(client, process_code, rule)
                requirements_today += required
                counters["requirements"] += required

                candidates, excluded = _collect_candidates(
                    employees,
                    client,
                    process_code,
                    rule,
                    day,
                    assignments,
                    leave,
                    workload,
                    streaks,
                )
                chosen = candidates[:required]

                for employee in chosen:
                    assignments[(employee["id"], iso)] = _allocation_entry(
                        client, process_code, rule, is_holiday
                    )
                    workload[employee["id"]] += 1
                    scheduled_today.add(employee["id"])
                    last_day, run = streaks.get(employee["id"], (None, 0))
                    streaks[employee["id"]] = (
                        day,
                        run + 1 if last_day is not None and (day - last_day).days == 1 else 1,
                    )

                counters["filled"] += len(chosen)
                if len(chosen) < required:
                    counters["unfilled"] += required - len(chosen)
                    conflicts.append(
                        _conflict(
                            day,
                            client,
                            process_code,
                            required,
                            len(chosen),
                            _explain(excluded),
                        )
                    )

            # Client-wide minimum staffing across all processes for the day.
            minimum = (client.get("staffing_requirements") or {}).get("min_staff_per_day") or 0
            if requirements_today and minimum and len(scheduled_today) < minimum:
                conflicts.append(
                    _conflict(
                        day,
                        client,
                        None,
                        minimum,
                        len(scheduled_today),
                        "client daily minimum staffing not met",
                    )
                )
                # Not added to ``unfilled``: the per-process gaps above already
                # account for every missing position, and counting here too
                # would make filled + unfilled exceed the requirement slots.

    return assignments, conflicts, counters


# --------------------------------------------------------------------------- #
# Roster formatting
# --------------------------------------------------------------------------- #
def format_roster(
    schedule_input: dict[str, Any],
    assignments: dict[tuple[str, str], dict[str, Any]],
    conflicts: list[dict[str, Any]],
    counters: dict[str, int],
) -> dict[str, Any]:
    """Build the JSON-serialisable roster document.

    ``assignments`` mirrors the shape documented on ``roster.Roster.assignments``
    (employee UUID -> {employee_code, employee_name, days}), so it can be stored
    directly in that JSONField. Weekly off days are included as
    ``{"status": "weekly_off", "is_weekly_off": true}``.
    """
    period_dates = get_period_dates(schedule_input["period"])
    period = schedule_input["period"]
    company = schedule_input["company"]

    employees_by_id = {
        employee["id"]: employee for employee in schedule_input["employees"]
    }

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
        if any(
            key for key in days if days[key].get("status") == "working"
        ):
            scheduled += 1
        else:
            idle.append(employee["employee_code"])

    existing = schedule_input.get("existing_roster") or {}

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
        "summary": {
            "employees_considered": len(employees_by_id),
            "employees_scheduled": scheduled,
            "employees_idle": idle,
            "requirement_slots": counters["requirements"],
            "filled_positions": counters["filled"],
            "unfilled_positions": counters["unfilled"],
            "conflicts": len(conflicts),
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

    # Reject malformed configuration instead of silently dropping requirements:
    # a process without a code would otherwise be skipped without a conflict.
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
    ``Roster.assignments`` layout), the conflict report and a short summary.
    The function is deterministic for a given input.

    Optional input key: ``unavailability`` — ``[{"employee_id": str,
    "date": "YYYY-MM-DD", "reason": str}]``. The data fetcher does not supply
    leave data yet (see ``MISSING_INPUT_FIELDS``); when absent no leave is
    assumed and nothing is invented.

    ``existing_roster`` from the input is reported as ``replaced_roster_id``;
    its days are not treated as blocking because the algorithm regenerates the
    same period.
    """
    _validate_input(schedule_input)

    assignments, conflicts, counters = allocate_roster(schedule_input)
    return format_roster(schedule_input, assignments, conflicts, counters)
