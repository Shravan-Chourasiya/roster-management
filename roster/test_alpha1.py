"""Comprehensive Alpha 1 scheduling tests.

Covers the assessment checklist: basic allocation, eligibility, availability,
double-booking, operating calendars, staffing gaps, a realistic 32-employee
dataset, input/output validation and the scheduling helpers.

Input dictionaries are hand-built in the exact shape returned by
``roster.services.data_fetcher.get_schedule_input()``; no database is required.
Run with ``uv run python -m unittest roster.test_alpha1 -v``.
"""

import calendar
import json
import unittest
from datetime import date

from roster.services.scheduling_algo import (
    find_operating_rule,
    generate_roster,
    get_period_dates,
    is_operational_day,
    process_eligibility,
    required_headcount,
    unavailability_reason,
)
from roster.test_scheduling_algo import (
    COMPANY_ID,
    WEEKDAYS,
    make_client,
    make_employee,
    make_rule,
    make_schedule_input,
    month_dates,
)

SCHEDULABLE = {"active", "probation"}


# --------------------------------------------------------------------------- #
# Fixtures and helpers
# --------------------------------------------------------------------------- #
def rule(*, max_consecutive=6, **kwargs):
    """``make_rule`` plus a configurable consecutive-day cap."""
    result = make_rule(**kwargs)
    result["max_consecutive_working_days"] = max_consecutive
    return result


def staff(code, *, weekly_off=6, **kwargs):
    """``make_employee`` that also supports employees with no weekly off."""
    person = make_employee(code, weekly_off=0 if weekly_off is None else weekly_off, **kwargs)
    if weekly_off is None:
        person["weekly_off_day"] = {"index": None, "name": None}
    return person


def days_of(roster, employee_id, status="working"):
    entry = roster["assignments"].get(employee_id) or {}
    return {
        int(day)
        for day, assignment in (entry.get("days") or {}).items()
        if assignment.get("status") == status
    }


def assignments_on(roster, iso):
    found = []
    for employee_id, entry in roster["assignments"].items():
        assignment = (entry.get("days") or {}).get(str(int(iso[-2:])))
        if assignment and assignment.get("status") == "working":
            found.append((employee_id, assignment))
    return found


def iso_for(month, year, day):
    return f"{year:04d}-{month:02d}-{day:02d}"


def conflicts_for(roster, process=None, day=None):
    return [
        conflict
        for conflict in roster["conflicts"]
        if (process is None or conflict["process"] == process)
        and (day is None or conflict["date"] == day)
    ]


def validate_hard_constraints(test, schedule_input, roster):
    """Independently re-check every hard constraint against the input."""
    employees = {employee["id"]: employee for employee in schedule_input["employees"]}
    clients = {client["id"]: client for client in schedule_input["clients"]}
    rules = schedule_input["operating_rules"]
    year = schedule_input["period"]["year"]
    month = schedule_input["period"]["month"]
    leave = {
        (item["employee_id"], item["date"])
        for item in schedule_input.get("unavailability") or []
    }
    seen: set[tuple[str, str]] = set()
    worked_per_slot: dict[tuple[str, str, str], int] = {}

    for employee_id, entry in roster["assignments"].items():
        employee = employees[employee_id]
        for day_text, assignment in entry["days"].items():
            day = date(year, month, int(day_text))
            iso = day.isoformat()
            if assignment["status"] == "weekly_off":
                test.assertEqual(employee["weekly_off_day"]["index"], day.weekday())
                continue
            test.assertEqual(assignment["status"], "working")
            key = (employee_id, iso)
            test.assertNotIn(key, seen, f"{employee_id} double-booked on {iso}")
            seen.add(key)
            test.assertIn(employee["employment_status"], SCHEDULABLE)
            test.assertNotEqual(employee["weekly_off_day"]["index"], day.weekday())
            test.assertNotIn((employee_id, iso), leave)

            client = clients[assignment["client"]]
            test.assertEqual(client["company_id"], employee["company_id"])
            codes = [process["code"] for process in client["processes"]]
            test.assertIn(assignment["process"], codes)
            current_process = (employee.get("current_assignment") or {}).get("process")
            test.assertTrue(current_process in (None, assignment["process"]))

            operating_rule = find_operating_rule(rules, client["id"], assignment["process"])
            test.assertIsNotNone(operating_rule)
            holidays = {
                holiday["date"]
                for holiday in client["public_holidays"]
                if isinstance(holiday, dict)
            }
            operational, reason = is_operational_day(operating_rule, day, holidays)
            test.assertTrue(operational, f"{client['name']} on {iso}: {reason}")

            availability = employee.get("availability") or {}
            shift = operating_rule.get("shift") or {}
            if availability.get("from") and shift.get("start"):
                test.assertGreaterEqual(shift["start"], availability["from"])
            if availability.get("to") and shift.get("end"):
                test.assertLessEqual(shift["end"], availability["to"])

            slot = (client["id"], assignment["process"], iso)
            worked_per_slot[slot] = worked_per_slot.get(slot, 0) + 1

    # Every under-staffed operational slot must appear in the conflict report.
    conflict_index = {
        (conflict["client_id"], conflict["process"], conflict["date"]): conflict
        for conflict in roster["conflicts"]
        if conflict["process"]
    }
    for day in month_dates(year, month):
        iso = day.isoformat()
        for client in schedule_input["clients"]:
            if client.get("is_active") is False:
                continue
            holidays = {
                holiday["date"]
                for holiday in client["public_holidays"]
                if isinstance(holiday, dict)
            }
            for process in client.get("processes") or []:
                operating_rule = find_operating_rule(rules, client["id"], process["code"])
                if operating_rule is None:
                    continue
                operational, _reason = is_operational_day(operating_rule, day, holidays)
                if not operational:
                    continue
                required = required_headcount(client, process["code"], operating_rule)
                allocated = worked_per_slot.get((client["id"], process["code"], iso), 0)
                test.assertLessEqual(allocated, required)
                if allocated < required:
                    conflict = conflict_index.get((client["id"], process["code"], iso))
                    test.assertIsNotNone(
                        conflict, f"missing conflict for {client['name']} {process['code']} {iso}"
                    )
                    test.assertEqual(conflict["required"], required)
                    test.assertEqual(conflict["allocated"], allocated)
                    test.assertEqual(conflict["missing"], required - allocated)

    # Consecutive-day cap per rule.
    streaks: dict[str, int] = {}
    previous: dict[str, date] = {}
    for day in month_dates(year, month):
        for employee_id in employees:
            entry = roster["assignments"].get(employee_id) or {}
            assignment = (entry.get("days") or {}).get(str(day.day))
            if assignment and assignment.get("status") == "working":
                operating_rule = find_operating_rule(
                    rules, assignment["client"], assignment["process"]
                )
                last = previous.get(employee_id)
                streaks[employee_id] = (
                    streaks.get(employee_id, 0) + 1 if last and (day - last).days == 1 else 1
                )
                previous[employee_id] = day
                limit = operating_rule.get("max_consecutive_working_days")
                if isinstance(limit, int) and limit > 0:
                    test.assertLessEqual(streaks[employee_id], limit)


# --------------------------------------------------------------------------- #
# A. Basic allocation
# --------------------------------------------------------------------------- #
class BasicAllocationTests(unittest.TestCase):
    def test_one_client_one_employee(self):
        employee = staff("EMP-001")
        client = make_client("acme")
        schedule_input = make_schedule_input([employee], [client], [rule(client="acme")])
        roster = generate_roster(schedule_input)

        self.assertEqual(len(days_of(roster, employee["id"])), 22)
        self.assertEqual(roster["summary"]["employees_scheduled"], 1)
        self.assertEqual(roster["conflicts"], [])

    def test_one_client_requires_two_employees(self):
        employees = [staff("EMP-001"), staff("EMP-002")]
        client = make_client("acme", per_process={"voice": 2})
        schedule_input = make_schedule_input(
            employees, [client], [rule(client="acme", process="voice", min_staff=2)]
        )
        roster = generate_roster(schedule_input)

        self.assertEqual(len(days_of(roster, employees[0]["id"])), 22)
        self.assertEqual(len(days_of(roster, employees[1]["id"])), 22)
        self.assertEqual(roster["conflicts"], [])

    def test_two_clients_on_the_same_date(self):
        employees = [staff("EMP-001"), staff("EMP-002")]
        clients = [make_client("acme"), make_client("globex")]
        schedule_input = make_schedule_input(
            employees,
            clients,
            [rule(client="acme"), rule(client="globex")],
        )
        roster = generate_roster(schedule_input)

        iso = "2026-01-05"
        allocated = assignments_on(roster, iso)
        self.assertEqual(len(allocated), 2)
        self.assertEqual({assignment["client"] for _, assignment in allocated}, {"acme", "globex"})

    def test_one_client_two_processes(self):
        employees = [staff("EMP-001", process="voice"), staff("EMP-002", process="email")]
        client = make_client("acme", processes=(("voice", "Voice"), ("email", "Email")))
        schedule_input = make_schedule_input(
            employees,
            [client],
            [rule(client="acme", process="voice"), rule(client="acme", process="email")],
        )
        roster = generate_roster(schedule_input)

        processes = {
            assignment["process"]
            for employee_id, assignment in assignments_on(roster, "2026-01-05")
        }
        self.assertEqual(processes, {"voice", "email"})
        self.assertEqual(roster["conflicts"], [])

    def test_different_staffing_requirements_per_process(self):
        employees = [
            staff("EMP-001", process="voice"),
            staff("EMP-002", process="voice"),
            staff("EMP-003", process="email"),
        ]
        client = make_client(
            "acme",
            processes=(("voice", "Voice"), ("email", "Email")),
            per_process={"voice": 2, "email": 1},
        )
        schedule_input = make_schedule_input(
            employees,
            [client],
            [
                rule(client="acme", process="voice", min_staff=2),
                rule(client="acme", process="email", min_staff=1),
            ],
        )
        roster = generate_roster(schedule_input)

        iso = "2026-01-05"
        voice = [item for item in assignments_on(roster, iso) if item[1]["process"] == "voice"]
        email = [item for item in assignments_on(roster, iso) if item[1]["process"] == "email"]
        self.assertEqual((len(voice), len(email)), (2, 1))
        self.assertEqual(roster["conflicts"], [])

    def test_multiple_operational_dates_across_a_month(self):
        employee = staff("EMP-001")
        client = make_client("acme")
        schedule_input = make_schedule_input(
            [employee], [client], [rule(client="acme", weekdays=(0, 1, 2, 3, 4))]
        )
        roster = generate_roster(schedule_input)

        # 22 working days plus the four weekly-off entries for closed Sundays.
        self.assertEqual(len(roster["assignments"][employee["id"]]["days"]), 26)
        self.assertEqual(len(days_of(roster, employee["id"])), 22)

    def test_same_employee_serves_different_clients_on_different_dates(self):
        employee = staff("EMP-001", process=None)
        clients = [make_client("acme"), make_client("globex")]
        schedule_input = make_schedule_input(
            [employee],
            clients,
            [
                rule(client="acme", weekdays=(0, 2), process=None),
                rule(client="globex", weekdays=(1, 3), process=None),
            ],
        )
        roster = generate_roster(schedule_input)

        acme_days = {
            int(day)
            for day, assignment in roster["assignments"][employee["id"]]["days"].items()
            if assignment.get("client") == "acme"
        }
        globex_days = {
            int(day)
            for day, assignment in roster["assignments"][employee["id"]]["days"].items()
            if assignment.get("client") == "globex"
        }
        self.assertTrue(acme_days and globex_days)
        self.assertFalse(acme_days & globex_days)
        self.assertEqual(roster["conflicts"], [])


# --------------------------------------------------------------------------- #
# B. Employee eligibility
# --------------------------------------------------------------------------- #
class EligibilityTests(unittest.TestCase):
    def test_active_employee_is_allocated(self):
        employee = staff("EMP-001", status="active")
        roster = generate_roster(
            make_schedule_input([employee], [make_client("acme")], [rule(client="acme")])
        )
        self.assertEqual(len(days_of(roster, employee["id"])), 22)

    def test_inactive_employees_are_never_allocated(self):
        for status in ("on_leave", "resigned", "terminated"):
            with self.subTest(status=status):
                employee = staff("EMP-001", status=status)
                roster = generate_roster(
                    make_schedule_input(
                        [employee], [make_client("acme")], [rule(client="acme")]
                    )
                )
                self.assertEqual(days_of(roster, employee["id"]), set())
                self.assertIn("employment status", roster["conflicts"][0]["reason"])

    def test_process_mismatch_is_excluded(self):
        employee = staff("EMP-001", process="email")
        client = make_client("acme", processes=(("voice", "Voice"),))
        roster = generate_roster(
            make_schedule_input([employee], [client], [rule(client="acme", process="voice")])
        )
        self.assertEqual(days_of(roster, employee["id"]), set())
        self.assertIn("assigned to process 'email'", roster["conflicts"][0]["reason"])

    def test_generalist_can_work_multiple_processes_on_different_dates(self):
        employee = staff("EMP-001", process=None)
        client = make_client(
            "acme", processes=(("voice", "Voice"), ("email", "Email"))
        )
        schedule_input = make_schedule_input(
            [employee],
            [client],
            [
                rule(client="acme", process="voice", weekdays=(0,)),
                rule(client="acme", process="email", weekdays=(1,)),
            ],
        )
        roster = generate_roster(schedule_input)

        self.assertTrue(assignments_on(roster, "2026-01-05"))  # Monday
        self.assertEqual(assignments_on(roster, "2026-01-05")[0][1]["process"], "voice")
        self.assertTrue(assignments_on(roster, "2026-01-06"))  # Tuesday
        self.assertEqual(assignments_on(roster, "2026-01-06")[0][1]["process"], "email")

    def test_employee_from_another_company_is_excluded(self):
        employee = staff("EMP-001", company_id="other-company")
        roster = generate_roster(
            make_schedule_input([employee], [make_client("acme")], [rule(client="acme")])
        )
        self.assertEqual(days_of(roster, employee["id"]), set())
        self.assertIn("different company", roster["conflicts"][0]["reason"])

    def test_inactive_client_is_not_staffed(self):
        client = make_client("acme")
        client["is_active"] = False
        employee = staff("EMP-001")
        roster = generate_roster(
            make_schedule_input([employee], [client], [rule(client="acme")])
        )
        self.assertEqual(days_of(roster, employee["id"]), set())
        self.assertEqual(roster["conflicts"], [])
        self.assertEqual(roster["summary"]["requirement_slots"], 0)

    def test_process_eligibility_helper(self):
        self.assertEqual(process_eligibility(staff("E1", process=None), "voice"), (True, None))
        self.assertEqual(process_eligibility(staff("E1", process="voice"), "voice"), (True, None))
        self.assertFalse(process_eligibility(staff("E1", process="email"), "voice")[0])


# --------------------------------------------------------------------------- #
# C. Availability
# --------------------------------------------------------------------------- #
class AvailabilityTests(unittest.TestCase):
    def test_available_employee_is_allocated(self):
        employee = staff("EMP-001", available=("09:00", "18:00"))
        roster = generate_roster(
            make_schedule_input([employee], [make_client("acme")], [rule(client="acme")])
        )
        self.assertEqual(len(days_of(roster, employee["id"])), 22)

    def test_weekly_off_day_is_never_scheduled(self):
        employee = staff("EMP-001", weekly_off=6)
        schedule_input = make_schedule_input(
            [employee],
            [make_client("acme")],
            [rule(client="acme", weekdays=(0, 1, 2, 3, 4, 5, 6), sunday=True)],
        )
        roster = generate_roster(schedule_input)

        working = days_of(roster, employee["id"])
        self.assertEqual(len(working), 27)
        self.assertNotIn(4, working)  # Sunday 4 January 2026
        self.assertEqual(days_of(roster, employee["id"], "weekly_off"), {4, 11, 18, 25})

    def test_leave_blocks_a_single_date(self):
        employee = staff("EMP-001")
        schedule_input = make_schedule_input(
            [employee],
            [make_client("acme")],
            [rule(client="acme")],
            unavailability=[
                {"employee_id": employee["id"], "date": "2026-01-05", "reason": "sick leave"}
            ],
        )
        roster = generate_roster(schedule_input)

        self.assertNotIn(5, days_of(roster, employee["id"]))
        self.assertEqual(len(days_of(roster, employee["id"])), 21)
        conflict = conflicts_for(roster, day="2026-01-05")[0]
        self.assertIn("approved leave", conflict["reason"])

    def test_leave_covers_a_date_range(self):
        employee = staff("EMP-001")
        leave = [
            {"employee_id": employee["id"], "date": iso_for(1, 2026, day), "reason": "leave"}
            for day in (5, 6, 7)
        ]
        roster = generate_roster(
            make_schedule_input(
                [employee], [make_client("acme")], [rule(client="acme")], unavailability=leave
            )
        )
        working = days_of(roster, employee["id"])
        self.assertFalse({5, 6, 7} & working)
        self.assertEqual(len(working), 19)

    def test_shift_outside_availability_is_excluded(self):
        employee = staff("EMP-001", available=("12:00", "18:00"))
        roster = generate_roster(
            make_schedule_input(
                [employee],
                [make_client("acme")],
                [rule(client="acme", shift=("09:00", "18:00"))],
            )
        )
        self.assertEqual(days_of(roster, employee["id"]), set())
        self.assertIn("availability", roster["conflicts"][0]["reason"])

    def test_missing_availability_means_no_time_restriction(self):
        employee = staff("EMP-001")
        employee["availability"] = {"from": None, "to": None}
        roster = generate_roster(
            make_schedule_input([employee], [make_client("acme")], [rule(client="acme")])
        )
        self.assertEqual(len(days_of(roster, employee["id"])), 22)

    def test_unavailability_helper_returns_reasons(self):
        employee = staff("EMP-001", weekly_off=0)
        day = date(2026, 1, 5)  # Monday
        reason = unavailability_reason(
            employee, day, rule(client="acme"), {}, {}
        )
        self.assertEqual(reason, "weekly off day")


# --------------------------------------------------------------------------- #
# D. Double-booking
# --------------------------------------------------------------------------- #
class DoubleBookingTests(unittest.TestCase):
    def test_employee_eligible_for_two_clients_is_booked_once(self):
        employee = staff("EMP-001", process=None)
        clients = [make_client("acme"), make_client("globex")]
        roster = generate_roster(
            make_schedule_input([employee], clients, [rule(client="acme"), rule(client="globex")])
        )

        for day in range(1, 32):
            entry = roster["assignments"][employee["id"]]["days"].get(str(day))
            if entry and entry.get("status") == "working":
                # Only one assignment per day can exist by the dict structure;
                # the second client must show a conflict instead.
                self.assertIn("client", entry)
        second_client = [
            conflict for conflict in roster["conflicts"] if conflict["client_id"] == "globex"
        ]
        self.assertTrue(second_client)
        self.assertIn("already assigned", second_client[0]["reason"])

    def test_already_assigned_employee_is_excluded_from_later_process(self):
        employee = staff("EMP-001", process=None)
        client = make_client("acme", processes=(("voice", "Voice"), ("email", "Email")))
        roster = generate_roster(
            make_schedule_input(
                [employee],
                [client],
                [rule(client="acme", process="voice"), rule(client="acme", process="email")],
            )
        )
        iso = "2026-01-05"
        self.assertEqual(len(assignments_on(roster, iso)), 1)
        email_conflicts = conflicts_for(roster, process="email", day=iso)
        self.assertTrue(email_conflicts)
        self.assertIn("already assigned", email_conflicts[0]["reason"])

    def test_no_cross_date_conflict_for_different_clients(self):
        employee = staff("EMP-001", process=None)
        clients = [make_client("acme"), make_client("globex")]
        roster = generate_roster(
            make_schedule_input(
                [employee],
                clients,
                [
                    rule(client="acme", weekdays=(0,)),
                    rule(client="globex", weekdays=(1,)),
                ],
            )
        )
        self.assertEqual(roster["conflicts"], [])
        self.assertEqual(len(days_of(roster, employee["id"])), 8)  # 4 Mondays + 4 Tuesdays

    def test_two_clients_with_two_employees_do_not_interfere(self):
        employees = [staff("EMP-001"), staff("EMP-002")]
        clients = [make_client("acme"), make_client("globex")]
        roster = generate_roster(
            make_schedule_input(employees, clients, [rule(client="acme"), rule(client="globex")])
        )
        self.assertEqual(roster["conflicts"], [])
        self.assertEqual(len(assignments_on(roster, "2026-01-05")), 2)


# --------------------------------------------------------------------------- #
# E. Operating calendar
# --------------------------------------------------------------------------- #
class OperatingCalendarTests(unittest.TestCase):
    def test_weekday_only_calendar(self):
        employee = staff("EMP-001")
        roster = generate_roster(
            make_schedule_input(
                [employee], [make_client("acme")], [rule(client="acme", weekdays=(0, 1, 2, 3, 4))]
            )
        )
        working = days_of(roster, employee["id"])
        self.assertEqual(len(working), 22)
        self.assertTrue(all(date(2026, 1, day).weekday() < 5 for day in working))

    def test_every_day_including_sunday(self):
        employee = staff("EMP-001", weekly_off=None)
        roster = generate_roster(
            make_schedule_input(
                [employee],
                [make_client("acme")],
                [
                    rule(
                        client="acme",
                        weekdays=tuple(range(7)),
                        sunday=True,
                        max_consecutive=None,
                    )
                ],
            )
        )
        self.assertEqual(len(days_of(roster, employee["id"])), 31)

    def test_sunday_requires_the_sunday_flag(self):
        employee = staff("EMP-001", weekly_off=None)
        roster = generate_roster(
            make_schedule_input(
                [employee],
                [make_client("acme")],
                [rule(client="acme", weekdays=tuple(range(7)), sunday=False)],
            )
        )
        working = days_of(roster, employee["id"])
        self.assertEqual(len(working), 27)
        self.assertTrue(all(date(2026, 1, day).weekday() != 6 for day in working))

    def test_public_holiday_is_closed_by_default(self):
        employee = staff("EMP-001", weekly_off=None)
        client = make_client("acme", public_holidays=({"date": "2026-01-26", "name": "Holiday"},))
        roster = generate_roster(
            make_schedule_input([employee], [client], [rule(client="acme")])
        )
        self.assertNotIn(26, days_of(roster, employee["id"]))
        self.assertEqual(len(days_of(roster, employee["id"])), 21)

    def test_public_holiday_operational_flag(self):
        employee = staff("EMP-001", weekly_off=None)
        client = make_client("acme", public_holidays=({"date": "2026-01-26", "name": "Holiday"},))
        roster = generate_roster(
            make_schedule_input(
                [employee],
                [client],
                [rule(client="acme", holiday_operational=True)],
            )
        )
        self.assertIn(26, days_of(roster, employee["id"]))
        entry = roster["assignments"][employee["id"]]["days"]["26"]
        self.assertTrue(entry["is_public_holiday"])

    def test_two_processes_with_different_calendars(self):
        employees = [
            staff("EMP-001", process="voice"),
            staff("EMP-002", process="email"),
        ]
        client = make_client("acme", processes=(("voice", "Voice"), ("email", "Email")))
        roster = generate_roster(
            make_schedule_input(
                employees,
                [client],
                [
                    rule(client="acme", process="voice", weekdays=(0, 1, 2, 3, 4, 5)),
                    rule(client="acme", process="email", weekdays=(0, 1, 2, 3, 4)),
                ],
            )
        )
        self.assertEqual(len(days_of(roster, employees[0]["id"])), 27)  # Mon-Sat
        self.assertEqual(len(days_of(roster, employees[1]["id"])), 22)  # Mon-Fri

    def test_closed_date_produces_no_requirement_or_conflict(self):
        employee = staff("EMP-001")
        roster = generate_roster(
            make_schedule_input(
                [employee], [make_client("acme")], [rule(client="acme", weekdays=(0, 1, 2, 3, 4))]
            )
        )
        self.assertEqual(conflicts_for(roster, day="2026-01-03"), [])
        self.assertEqual(assignments_on(roster, "2026-01-03"), [])

    def test_is_operational_day_helper(self):
        operating_rule = rule(client="acme", weekdays=(0,), sunday=True)
        self.assertTrue(is_operational_day(operating_rule, date(2026, 1, 5), set())[0])
        self.assertFalse(is_operational_day(operating_rule, date(2026, 1, 6), set())[0])
        self.assertFalse(is_operational_day(None, date(2026, 1, 5), set())[0])


# --------------------------------------------------------------------------- #
# F. Staffing gaps
# --------------------------------------------------------------------------- #
class StaffingGapTests(unittest.TestCase):
    def test_three_required_with_three_available(self):
        employees = [staff(f"EMP-{index:03d}") for index in range(1, 4)]
        roster = generate_roster(
            make_schedule_input(
                employees, [make_client("acme")], [rule(client="acme", min_staff=3)]
            )
        )
        self.assertEqual(roster["conflicts"], [])
        self.assertEqual(roster["summary"]["filled_positions"], 66)
        self.assertEqual(roster["summary"]["unfilled_positions"], 0)

    def test_three_required_with_two_available(self):
        employees = [staff("EMP-001"), staff("EMP-002")]
        roster = generate_roster(
            make_schedule_input(
                employees, [make_client("acme")], [rule(client="acme", min_staff=3)]
            )
        )
        self.assertEqual(roster["summary"]["filled_positions"], 44)
        self.assertEqual(roster["summary"]["unfilled_positions"], 22)
        self.assertEqual(len(roster["conflicts"]), 22)
        for conflict in roster["conflicts"]:
            self.assertEqual((conflict["required"], conflict["allocated"], conflict["missing"]), (3, 2, 1))

    def test_no_eligible_employees(self):
        employee = staff("EMP-001", process="email")
        client = make_client("acme", processes=(("voice", "Voice"),))
        roster = generate_roster(
            make_schedule_input([employee], [client], [rule(client="acme", process="voice")])
        )
        conflict = roster["conflicts"][0]
        self.assertEqual((conflict["required"], conflict["allocated"], conflict["missing"]), (1, 0, 1))
        self.assertIn("excluded", conflict["reason"])
        self.assertIn("process", conflict["reason"])

    def test_zero_employees_reports_no_eligible_employees(self):
        roster = generate_roster(
            make_schedule_input([], [make_client("acme")], [rule(client="acme")])
        )
        conflict = roster["conflicts"][0]
        self.assertEqual((conflict["required"], conflict["allocated"], conflict["missing"]), (1, 0, 1))
        self.assertIn("no eligible employees", conflict["reason"].lower())

    def test_one_unavailable_but_enough_remaining(self):
        employees = [
            staff("EMP-001"),
            staff("EMP-002"),
            staff("EMP-003"),
        ]
        leave = [{"employee_id": employees[0]["id"], "date": "2026-01-05", "reason": "leave"}]
        roster = generate_roster(
            make_schedule_input(
                employees,
                [make_client("acme")],
                [rule(client="acme", min_staff=2)],
                unavailability=leave,
            )
        )
        self.assertEqual(len(assignments_on(roster, "2026-01-05")), 2)
        self.assertEqual(conflicts_for(roster, day="2026-01-05"), [])

    def test_all_eligible_unavailable(self):
        employees = [staff("EMP-001"), staff("EMP-002")]
        leave = [
            {"employee_id": employee["id"], "date": "2026-01-05", "reason": "leave"}
            for employee in employees
        ]
        roster = generate_roster(
            make_schedule_input(
                employees,
                [make_client("acme")],
                [rule(client="acme", min_staff=2)],
                unavailability=leave,
            )
        )
        conflict = conflicts_for(roster, day="2026-01-05")[0]
        self.assertEqual((conflict["allocated"], conflict["missing"]), (0, 2))
        self.assertEqual(conflicts_for(roster, day="2026-01-06"), [])

    def test_gap_is_not_filled_with_ineligible_employees(self):
        eligible = staff("EMP-001", process="voice")
        ineligible = staff("EMP-002", process="email")
        client = make_client("acme", processes=(("voice", "Voice"), ("email", "Email")))
        roster = generate_roster(
            make_schedule_input(
                [eligible, ineligible],
                [client],
                [rule(client="acme", process="voice", min_staff=2)],
            )
        )
        iso = "2026-01-05"
        assigned = {employee_id for employee_id, _assignment in assignments_on(roster, iso)}
        self.assertEqual(assigned, {eligible["id"]})
        self.assertEqual(roster["summary"]["unfilled_positions"], 22)

    def test_counts_stay_consistent_when_gaps_exist(self):
        employees = [staff("EMP-001")]
        roster = generate_roster(
            make_schedule_input(
                employees, [make_client("acme")], [rule(client="acme", min_staff=3)]
            )
        )
        summary = roster["summary"]
        self.assertEqual(summary["filled_positions"] + summary["unfilled_positions"], summary["requirement_slots"])
        self.assertEqual(summary["filled_positions"], 22)
        self.assertEqual(summary["unfilled_positions"], 44)
        json.dumps(roster)


# --------------------------------------------------------------------------- #
# G. Consecutive working days (HC-5)
# --------------------------------------------------------------------------- #
class ConsecutiveDaysTests(unittest.TestCase):
    def test_max_consecutive_days_is_enforced(self):
        employee = staff("EMP-001", weekly_off=None)
        roster = generate_roster(
            make_schedule_input(
                [employee],
                [make_client("acme")],
                [
                    rule(
                        client="acme",
                        weekdays=tuple(range(7)),
                        sunday=True,
                        max_consecutive=2,
                    )
                ],
            )
        )
        working = sorted(days_of(roster, employee["id"]))
        longest = 0
        run = 0
        previous = None
        for day in working:
            run = run + 1 if previous is not None and day == previous + 1 else 1
            longest = max(longest, run)
            previous = day
        self.assertLessEqual(longest, 2)
        blocked = [
            conflict
            for conflict in roster["conflicts"]
            if "consecutive" in conflict["reason"]
        ]
        self.assertTrue(blocked)
        self.assertEqual(len(working) + len(blocked), 31)

    def test_weekly_off_limits_runs_to_six_days(self):
        employee = staff("EMP-001", weekly_off=6)
        roster = generate_roster(
            make_schedule_input(
                [employee],
                [make_client("acme")],
                [rule(client="acme", weekdays=tuple(range(7)), sunday=True)],
            )
        )
        working = sorted(days_of(roster, employee["id"]))
        longest = 0
        run = 0
        previous = None
        for day in working:
            run = run + 1 if previous is not None and day == previous + 1 else 1
            longest = max(longest, run)
            previous = day
        self.assertLessEqual(longest, 6)

    def test_missing_consecutive_cap_is_not_invented(self):
        employee = staff("EMP-001", weekly_off=None)
        operating_rule = rule(client="acme", weekdays=tuple(range(7)), sunday=True)
        operating_rule.pop("max_consecutive_working_days")
        roster = generate_roster(
            make_schedule_input([employee], [make_client("acme")], [operating_rule])
        )
        self.assertEqual(len(days_of(roster, employee["id"])), 31)


# --------------------------------------------------------------------------- #
# H. Realistic dataset (32 employees)
# --------------------------------------------------------------------------- #
def realistic_dataset():
    """Six clients, eight processes, three pods and 32 employees."""
    clients = [
        make_client(
            "acme",
            processes=(("cs", "Customer Support"), ("acc", "Abandoned Cart")),
            per_process={"cs": 2, "acc": 1},
            min_staff_per_day=2,
            public_holidays=({"date": "2026-01-26", "name": "Republic Day"},),
        ),
        make_client("nova", processes=(("retention", "Retention"),), per_process={"retention": 1}),
        make_client("zen", processes=(("ndr", "NDR Support"),), per_process={"ndr": 1}),
        make_client("orbit", processes=(("cs", "Customer Support"),), per_process={"cs": 1}),
        make_client("pulse", processes=(("cs", "Customer Support"),), per_process={"cs": 1}),
        make_client("vertex", processes=(("email", "Email Support"),), per_process={"email": 1}),
    ]

    employees = []

    def add(code, process, client, weekly_off, pod, status="active"):
        employee = staff(
            code, process=process, client=client, weekly_off=weekly_off, status=status
        )
        employee["pod"] = {"id": pod, "name": pod.title()}
        employees.append(employee)

    # Dedicated agents: acme CS (2/day), ACC (1/day).
    for index in range(8):
        add(f"EMP-CS{index:02d}", "cs", "acme", index % 7, f"pod-{index % 3}")
    for index in range(4):
        add(f"EMP-ACC{index:02d}", "acc", "acme", (index + 2) % 7, f"pod-{index % 3}")
    # nova / zen / orbit / pulse dedicated agents.
    for index in range(4):
        add(f"EMP-NOVA{index:02d}", "retention", "nova", index % 7, f"pod-{index % 3}")
    for index in range(4):
        add(f"EMP-ZEN{index:02d}", "ndr", "zen", (index + 1) % 7, f"pod-{index % 3}")
    for index in range(2):
        add(f"EMP-ORBIT{index:02d}", "cs", "orbit", (index + 3) % 7, f"pod-{index % 3}")
    for index in range(2):
        add(f"EMP-PULSE{index:02d}", "cs", "pulse", (index + 4) % 7, f"pod-{index % 3}")
    for index in range(4):
        add(f"EMP-EMAIL{index:02d}", "email", "vertex", (index + 5) % 7, f"pod-{index % 3}")
    # Four generalists who can cover any process on different dates.
    for index in range(4):
        add(f"EMP-GEN{index:02d}", None, None, (index + 6) % 7, f"pod-{index % 3}")

    rules = [
        rule(client="acme", process="cs", weekdays=tuple(range(7)), sunday=True, min_staff=2, holiday_operational=True),
        rule(client="acme", process="acc", weekdays=(0, 1, 2, 3, 4), min_staff=1),
        rule(client="nova", process="retention", weekdays=(0, 1, 2, 3, 4), min_staff=1),
        rule(client="zen", process="ndr", weekdays=(0, 1, 2, 3, 4, 5), min_staff=1),
        rule(client="orbit", process="cs", weekdays=(0, 1, 2, 3, 4), min_staff=1),
        rule(client="pulse", process="cs", weekdays=tuple(range(7)), sunday=True, min_staff=1),
        rule(client="vertex", process="email", weekdays=(0, 1, 2, 3, 4, 5), min_staff=1),
    ]

    leave = [
        {"employee_id": "emp-emp-cs00", "date": "2026-01-07", "reason": "planned leave"},
        {"employee_id": "emp-emp-gen01", "date": "2026-01-12", "reason": "sick leave"},
        {"employee_id": "emp-emp-nova02", "date": "2026-01-19", "reason": "planned leave"},
    ]

    schedule_input = make_schedule_input(employees, clients, rules, unavailability=leave)
    return schedule_input, employees, clients


class RealisticDatasetTests(unittest.TestCase):
    def setUp(self):
        self.schedule_input, self.employees, self.clients = realistic_dataset()
        self.roster = generate_roster(self.schedule_input)

    def test_dataset_has_at_least_thirty_employees(self):
        self.assertGreaterEqual(len(self.employees), 30)

    def test_all_hard_constraints_hold(self):
        validate_hard_constraints(self, self.schedule_input, self.roster)

    def test_no_employee_is_double_booked(self):
        seen = set()
        for employee_id, entry in self.roster["assignments"].items():
            for day, assignment in entry["days"].items():
                if assignment["status"] != "working":
                    continue
                key = (employee_id, day)
                self.assertNotIn(key, seen)
                seen.add(key)

    def test_staffing_gaps_are_reported_and_consistent(self):
        summary = self.roster["summary"]
        self.assertEqual(
            summary["filled_positions"] + summary["unfilled_positions"],
            summary["requirement_slots"],
        )
        for conflict in self.roster["conflicts"]:
            self.assertGreaterEqual(conflict["missing"], 0)
            self.assertEqual(conflict["missing"], max(conflict["required"] - conflict["allocated"], 0))
        self.assertGreater(summary["filled_positions"], 0)

    def test_output_structure_and_json_serialisation(self):
        json.dumps(self.roster)
        self.assertEqual(self.roster["status"], "draft")
        self.assertEqual(self.roster["period"]["days_in_period"], 31)
        self.assertEqual(self.roster["algorithm_version"], "0.2-alpha")
        for entry in self.roster["assignments"].values():
            self.assertIn("employee_code", entry)
            self.assertIn("employee_name", entry)
            self.assertIsInstance(entry["days"], dict)
        self.assertIsInstance(self.roster["recipient_summary"], dict)
        self.assertIsInstance(self.roster["validation"], dict)

    def test_generation_is_deterministic(self):
        again = generate_roster(self.schedule_input)
        self.assertEqual(again["assignments"], self.roster["assignments"])
        self.assertEqual(again["conflicts"], self.roster["conflicts"])
        self.assertEqual(again["summary"], self.roster["summary"])

    def test_every_client_is_staffed_at_least_once(self):
        client_ids = {
            assignment["client"]
            for entry in self.roster["assignments"].values()
            for assignment in entry["days"].values()
            if assignment["status"] == "working"
        }
        self.assertEqual(client_ids, {client["id"] for client in self.clients})

    def test_weekly_off_entries_have_no_work(self):
        for employee_id, entry in self.roster["assignments"].items():
            for assignment in entry["days"].values():
                if assignment["status"] == "weekly_off":
                    self.assertTrue(assignment["is_weekly_off"])


# --------------------------------------------------------------------------- #
# I. Input validation
# --------------------------------------------------------------------------- #
class InputValidationTests(unittest.TestCase):
    def setUp(self):
        self.employee = staff("EMP-001")
        self.client = make_client("acme")
        self.operating_rule = rule(client="acme")

    def schedule(self, employees=None, clients=None, rules=None, **kwargs):
        return make_schedule_input(
            [self.employee] if employees is None else employees,
            [self.client] if clients is None else clients,
            [self.operating_rule] if rules is None else rules,
            **kwargs,
        )

    def test_non_dict_input_is_rejected(self):
        with self.assertRaises(ValueError):
            generate_roster([])  # type: ignore[arg-type]

    def test_missing_required_key_is_rejected(self):
        schedule_input = self.schedule()
        del schedule_input["employees"]
        with self.assertRaises(ValueError) as context:
            generate_roster(schedule_input)
        self.assertIn("employees", str(context.exception))

    def test_missing_period_key_is_rejected(self):
        schedule_input = self.schedule()
        del schedule_input["period"]["start_date"]
        with self.assertRaises(ValueError):
            generate_roster(schedule_input)

    def test_invalid_date_is_rejected(self):
        schedule_input = self.schedule()
        schedule_input["period"]["start_date"] = "2026-13-01"
        with self.assertRaises(ValueError):
            generate_roster(schedule_input)

    def test_inverted_period_is_rejected(self):
        schedule_input = self.schedule()
        schedule_input["period"]["start_date"] = "2026-01-31"
        schedule_input["period"]["end_date"] = "2026-01-01"
        with self.assertRaises(ValueError):
            generate_roster(schedule_input)

    def test_empty_company_input_returns_empty_roster(self):
        roster = generate_roster(self.schedule(employees=[], clients=[]))
        self.assertEqual(roster["assignments"], {})
        self.assertEqual(roster["conflicts"], [])
        self.assertEqual(roster["summary"]["requirement_slots"], 0)

    def test_client_without_processes_creates_no_requirements(self):
        client = make_client("acme", processes=())
        roster = generate_roster(self.schedule(clients=[client]))
        self.assertEqual(roster["conflicts"], [])
        self.assertEqual(roster["summary"]["requirement_slots"], 0)

    def test_missing_optional_keys_are_tolerated(self):
        schedule_input = self.schedule()
        for key in ("unavailability", "existing_roster", "pods", "employee_assignments", "fetched_at"):
            schedule_input.pop(key, None)
        roster = generate_roster(schedule_input)
        self.assertEqual(len(days_of(roster, self.employee["id"])), 22)

    def test_empty_staffing_requirements_fall_back_to_the_rule_minimum(self):
        client = make_client("acme")
        client["staffing_requirements"] = {}
        operating_rule = rule(client="acme", min_staff=2)
        roster = generate_roster(self.schedule(clients=[client], rules=[operating_rule]))
        self.assertEqual(roster["summary"]["requirement_slots"], 44)

    def test_malformed_process_json_is_rejected(self):
        client = make_client("acme")
        client["processes"] = [{"name": "Missing code"}]
        with self.assertRaises(ValueError) as context:
            generate_roster(self.schedule(clients=[client]))
        self.assertIn("non-empty 'code'", str(context.exception))

    def test_invalid_operating_weekdays_are_rejected(self):
        operating_rule = rule(client="acme")
        operating_rule["operating_weekdays"] = [0, 9]
        with self.assertRaises(ValueError) as context:
            generate_roster(self.schedule(rules=[operating_rule]))
        self.assertIn("operating_weekdays", str(context.exception))

    def test_non_list_collections_are_rejected(self):
        schedule_input = self.schedule()
        schedule_input["employees"] = {"EMP-001": self.employee}
        with self.assertRaises(ValueError):
            generate_roster(schedule_input)

    def test_existing_roster_is_reported_as_replaced(self):
        roster = generate_roster(
            self.schedule(existing_roster={"id": "roster-1", "assignments": {}})
        )
        self.assertEqual(roster["replaced_roster_id"], "roster-1")


# --------------------------------------------------------------------------- #
# J. Helpers
# --------------------------------------------------------------------------- #
class HelperTests(unittest.TestCase):
    def test_find_operating_rule_prefers_the_most_specific_rule(self):
        rules = [
            rule(client=None, process=None, min_staff=1),
            rule(client="acme", process=None, min_staff=2),
            rule(client="acme", process="voice", min_staff=3),
            rule(client="other", process="voice", min_staff=9),
        ]
        found = find_operating_rule(rules, "acme", "voice")
        self.assertEqual(found["min_staff_per_day"], 3)

    def test_find_operating_rule_returns_none_without_a_match(self):
        self.assertIsNone(find_operating_rule([rule(client="other")], "acme", "voice"))

    def test_required_headcount_takes_the_largest_minimum(self):
        client = make_client("acme", per_process={"voice": 3})
        self.assertEqual(required_headcount(client, "voice", {"min_staff_per_day": 5}), 5)
        self.assertEqual(required_headcount(client, "voice", {"min_staff_per_day": 1}), 3)
        self.assertEqual(required_headcount(client, "email", {"min_staff_per_day": 1}), 1)

    def test_get_period_dates_rejects_inverted_ranges(self):
        with self.assertRaises(ValueError):
            get_period_dates({"start_date": "2026-02-01", "end_date": "2026-01-01"})

    def test_get_period_dates_is_inclusive(self):
        dates = get_period_dates({"start_date": "2026-01-01", "end_date": "2026-01-03"})
        self.assertEqual([day.isoformat() for day in dates], ["2026-01-01", "2026-01-02", "2026-01-03"])


if __name__ == "__main__":
    unittest.main()
