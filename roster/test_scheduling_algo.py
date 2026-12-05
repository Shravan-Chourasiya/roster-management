"""Unit tests for the alpha scheduling algorithm.

These tests build the input by hand in the exact shape returned by
``roster.services.data_fetcher.get_schedule_input()``; no database is used.
Run with ``uv run python -m unittest roster.test_scheduling_algo -v`` or
``uv run python manage.py test roster``.
"""

import calendar
import json
import unittest
from datetime import date

from roster.services.scheduling_algo import generate_roster

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
COMPANY_ID = "company-1"


def make_employee(
    code,
    *,
    status="active",
    weekly_off=6,
    available=("09:00", "18:00"),
    process="voice",
    client=None,
    company_id=COMPANY_ID,
):
    return {
        "id": f"emp-{code.lower()}",
        "company_id": company_id,
        "employee_code": code,
        "first_name": code,
        "last_name": "Tester",
        "full_name": f"{code} Tester",
        "email": f"{code.lower()}@example.test",
        "phone": "",
        "role": "agent",
        "role_display": "Agent",
        "employment_status": status,
        "employment_status_display": status.title(),
        "date_of_joining": "2024-01-01",
        "pod": None,
        "weekly_off_day": {"index": weekly_off, "name": WEEKDAYS[weekly_off]},
        "availability": {"from": available[0], "to": available[1]},
        "current_assignment": {
            "client": (
                None
                if client is None
                else {"id": client, "name": client.title(), "client_code": client.upper()}
            ),
            "process": process,
            "started_on": None,
        },
    }


def make_client(
    client_id,
    *,
    processes=(("voice", "Voice Support"),),
    min_staff_per_day=None,
    per_process=None,
    public_holidays=(),
):
    return {
        "id": client_id,
        "company_id": COMPANY_ID,
        "name": client_id.title(),
        "client_code": client_id.upper(),
        "description": "",
        "industry": "",
        "is_active": True,
        "processes": [{"code": code, "name": name} for code, name in processes],
        "process_codes": [code for code, _name in processes],
        "public_holidays": list(public_holidays),
        "staffing_requirements": {
            "min_staff_per_day": min_staff_per_day,
            "min_staff_per_process": per_process or {},
            "recommended_headcount": None,
            "supervisor_ratio": None,
        },
    }


def make_rule(
    *,
    client=None,
    process="voice",
    weekdays=(0, 1, 2, 3, 4),
    sunday=False,
    holiday_operational=False,
    min_staff=1,
    shift=("09:00", "18:00"),
):
    return {
        "id": f"rule-{client or 'all'}-{process or 'any'}",
        "company_id": COMPANY_ID,
        "client": (
            None
            if client is None
            else {"id": client, "name": client.title(), "client_code": client.upper()}
        ),
        "process": process,
        "operating_weekdays": list(weekdays),
        "operating_weekday_names": [WEEKDAYS[day] for day in weekdays],
        "sunday_operational": sunday,
        "public_holiday_operational": holiday_operational,
        "min_staff_per_day": min_staff,
        "shift": {"start": shift[0], "end": shift[1]},
        "max_consecutive_working_days": 6,
        "notes": "",
        "is_active": True,
    }


def make_schedule_input(
    employees, clients, rules, *, year=2026, month=1, unavailability=None, existing_roster=None
):
    last_day = calendar.monthrange(year, month)[1]
    first = date(year, month, 1)
    return {
        "company": {"id": COMPANY_ID, "name": "Test Co", "timezone": "Asia/Kolkata"},
        "period": {
            "month": month,
            "year": year,
            "month_name": calendar.month_name[month],
            "start_date": first.isoformat(),
            "end_date": date(year, month, last_day).isoformat(),
            "days_in_month": last_day,
            "first_weekday": {"index": first.weekday(), "name": WEEKDAYS[first.weekday()]},
        },
        "employees": employees,
        "employee_assignments": {},
        "clients": clients,
        "pods": [],
        "operating_rules": rules,
        "existing_roster": existing_roster,
        "fetched_at": "2026-01-01T00:00:00+00:00",
        "unavailability": unavailability or [],
    }


def month_dates(year=2026, month=1):
    return [
        date(year, month, day)
        for day in range(1, calendar.monthrange(year, month)[1] + 1)
    ]


def working_days(roster, employee_id):
    entry = roster["assignments"].get(employee_id, {})
    return {
        int(day)
        for day, value in entry.get("days", {}).items()
        if value.get("status") == "working"
    }


def working_days_for_client(roster, client_id):
    result = []
    for employee_id, entry in roster["assignments"].items():
        for day, value in entry["days"].items():
            if value.get("status") == "working" and value.get("client") == client_id:
                result.append((employee_id, int(day)))
    return result


class SingleClientAllocationTests(unittest.TestCase):
    def test_one_client_one_employee(self):
        employee = make_employee("EMP-001")
        data = make_schedule_input(
            [employee],
            [make_client("northwind")],
            [make_rule(client="northwind")],
        )

        roster = generate_roster(data)

        expected = {day.day for day in month_dates() if day.weekday() < 5}
        self.assertEqual(working_days(roster, employee["id"]), expected)
        self.assertEqual(roster["conflicts"], [])
        self.assertEqual(roster["summary"]["unfilled_positions"], 0)
        self.assertEqual(roster["summary"]["employees_scheduled"], 1)

        first_day = roster["assignments"][employee["id"]]["days"]["1"]
        self.assertEqual(first_day["client"], "northwind")
        self.assertEqual(first_day["process"], "voice")
        self.assertEqual(first_day["shift_start"], "09:00")
        self.assertEqual(first_day["shift_end"], "18:00")
        self.assertFalse(first_day["is_public_holiday"])

    def test_multiple_employees_meet_requirement(self):
        employees = [make_employee("EMP-001"), make_employee("EMP-002"), make_employee("EMP-003")]
        client = make_client("northwind", per_process={"voice": 2})
        data = make_schedule_input(employees, [client], [make_rule(client="northwind")])

        roster = generate_roster(data)

        weekdays = [day for day in month_dates() if day.weekday() < 5]
        for day in weekdays:
            assigned = [
                employee["id"]
                for employee in employees
                if day.day in working_days(roster, employee["id"])
            ]
            self.assertEqual(len(assigned), 2, f"{day} should have exactly two employees")

        self.assertEqual(roster["conflicts"], [])
        self.assertEqual(
            roster["summary"]["filled_positions"], len(weekdays) * 2
        )

    def test_insufficient_employees_are_reported(self):
        employees = [make_employee("EMP-001"), make_employee("EMP-002")]
        client = make_client("northwind", per_process={"voice": 3})
        data = make_schedule_input(employees, [client], [make_rule(client="northwind")])

        roster = generate_roster(data)

        weekdays = [day for day in month_dates() if day.weekday() < 5]
        self.assertEqual(len(roster["conflicts"]), len(weekdays))
        conflict = roster["conflicts"][0]
        self.assertEqual(conflict["client_id"], "northwind")
        self.assertEqual(conflict["process"], "voice")
        self.assertEqual(conflict["required"], 3)
        self.assertEqual(conflict["allocated"], 2)
        self.assertEqual(conflict["missing"], 1)
        self.assertEqual(roster["summary"]["unfilled_positions"], len(weekdays))
        self.assertEqual(
            roster["summary"]["filled_positions"] + roster["summary"]["unfilled_positions"],
            roster["summary"]["requirement_slots"],
        )


class AvailabilityTests(unittest.TestCase):
    def test_weekly_off_day_is_never_scheduled(self):
        monday_off = make_employee("EMP-001", weekly_off=0)
        saturday_off = make_employee("EMP-002", weekly_off=5)
        data = make_schedule_input(
            [monday_off, saturday_off],
            [make_client("northwind")],
            [make_rule(client="northwind")],
        )

        roster = generate_roster(data)

        monday_days = {day.day for day in month_dates() if day.weekday() == 0}
        self.assertFalse(monday_days & working_days(roster, monday_off["id"]))
        self.assertEqual(monday_days & working_days(roster, saturday_off["id"]), monday_days)

    def test_availability_window_must_cover_the_shift(self):
        employee = make_employee("EMP-001", available=("12:00", "16:00"))
        data = make_schedule_input(
            [employee], [make_client("northwind")], [make_rule(client="northwind")]
        )

        roster = generate_roster(data)

        self.assertEqual(working_days(roster, employee["id"]), set())
        self.assertTrue(roster["conflicts"])
        self.assertIn(
            "shift starts before availability", roster["conflicts"][0]["reason"]
        )

    def test_approved_leave_blocks_the_date(self):
        employee = make_employee("EMP-001")
        data = make_schedule_input(
            [employee],
            [make_client("northwind")],
            [make_rule(client="northwind")],
            unavailability=[
                {"employee_id": employee["id"], "date": "2026-01-05", "reason": "sick leave"}
            ],
        )

        roster = generate_roster(data)

        self.assertNotIn(5, working_days(roster, employee["id"]))
        leave_conflict = next(c for c in roster["conflicts"] if c["date"] == "2026-01-05")
        self.assertEqual(leave_conflict["missing"], 1)
        self.assertIn("approved leave", leave_conflict["reason"])

    def test_process_eligibility_is_enforced(self):
        email_employee = make_employee("EMP-001", process="email")
        data = make_schedule_input(
            [email_employee],
            [make_client("northwind")],
            [make_rule(client="northwind", process="voice")],
        )

        roster = generate_roster(data)

        self.assertEqual(working_days(roster, email_employee["id"]), set())
        self.assertIn("assigned to process 'email'", roster["conflicts"][0]["reason"])


class OperationalDayTests(unittest.TestCase):
    def test_sunday_operations_are_scheduled_when_enabled(self):
        employee = make_employee("EMP-001", weekly_off=2)
        rule = make_rule(
            client="northwind", weekdays=tuple(range(7)), sunday=True
        )
        data = make_schedule_input([employee], [make_client("northwind")], [rule])

        roster = generate_roster(data)

        sundays = {day.day for day in month_dates() if day.weekday() == 6}
        self.assertEqual(sundays & working_days(roster, employee["id"]), sundays)

    def test_sunday_requires_the_sunday_flag(self):
        employee = make_employee("EMP-001", weekly_off=2)
        rule = make_rule(client="northwind", weekdays=tuple(range(7)), sunday=False)
        data = make_schedule_input([employee], [make_client("northwind")], [rule])

        roster = generate_roster(data)

        sundays = {day.day for day in month_dates() if day.weekday() == 6}
        self.assertEqual(sundays & working_days(roster, employee["id"]), set())

    def test_process_operates_only_on_selected_weekdays(self):
        employee = make_employee("EMP-001")
        rule = make_rule(client="northwind", weekdays=(2, 3, 4))
        data = make_schedule_input([employee], [make_client("northwind")], [rule])

        roster = generate_roster(data)

        expected = {day.day for day in month_dates() if day.weekday() in (2, 3, 4)}
        self.assertEqual(working_days(roster, employee["id"]), expected)
        self.assertTrue(all(date(2026, 1, day).weekday() in (2, 3, 4) for day in expected))

    def test_public_holiday_is_skipped_unless_flag_allows_it(self):
        employee = make_employee("EMP-001", weekly_off=2)
        holiday = {"date": "2026-01-26", "name": "Republic Day"}
        client = make_client("northwind", public_holidays=[holiday])

        closed_rule = make_rule(
            client="northwind", weekdays=tuple(range(7)), sunday=True
        )
        closed = generate_roster(make_schedule_input([employee], [client], [closed_rule]))
        self.assertNotIn(26, working_days(closed, employee["id"]))

        open_rule = make_rule(
            client="northwind", weekdays=tuple(range(7)), sunday=True, holiday_operational=True
        )
        opened = generate_roster(make_schedule_input([employee], [client], [open_rule]))
        self.assertIn(26, working_days(opened, employee["id"]))
        self.assertTrue(opened["assignments"][employee["id"]]["days"]["26"]["is_public_holiday"])


class MultiClientAndMultiProcessTests(unittest.TestCase):
    def test_employee_is_not_double_booked_across_clients(self):
        employee = make_employee("EMP-001")
        data = make_schedule_input(
            [employee],
            [make_client("alpha"), make_client("zeta")],
            [make_rule(client="alpha"), make_rule(client="zeta")],
        )

        roster = generate_roster(data)

        for day in month_dates():
            assignments = [
                entry
                for entry in working_days_for_client(roster, "alpha") + working_days_for_client(roster, "zeta")
                if entry[0] == employee["id"] and entry[1] == day.day
            ]
            self.assertLessEqual(len(assignments), 1)

        self.assertTrue(roster["conflicts"])
        self.assertEqual(roster["conflicts"][0]["client_id"], "zeta")
        self.assertIn("already assigned to Alpha", roster["conflicts"][0]["reason"])

    def test_multiple_processes_of_one_client_are_staffed_separately(self):
        voice_employee = make_employee("EMP-001", process="voice")
        email_employee = make_employee("EMP-002", process="email")
        client = make_client(
            "northwind",
            processes=(("voice", "Voice Support"), ("email", "Email Support")),
            per_process={"voice": 1, "email": 1},
        )
        rules = [
            make_rule(client="northwind", process="voice"),
            make_rule(client="northwind", process="email"),
        ]
        data = make_schedule_input(
            [voice_employee, email_employee], [client], rules
        )

        roster = generate_roster(data)

        self.assertEqual(roster["conflicts"], [])
        voice_days = working_days(roster, voice_employee["id"])
        email_days = working_days(roster, email_employee["id"])
        self.assertEqual(voice_days, email_days)

        for day in voice_days:
            self.assertEqual(
                roster["assignments"][voice_employee["id"]]["days"][str(day)]["process"],
                "voice",
            )
            self.assertEqual(
                roster["assignments"][email_employee["id"]]["days"][str(day)]["process"],
                "email",
            )

    def test_missing_operating_rule_is_reported(self):
        employee = make_employee("EMP-001")
        data = make_schedule_input(
            [employee],
            [make_client("northwind", processes=(("chat", "Chat Support"),))],
            [make_rule(client="northwind", process="voice")],
        )

        roster = generate_roster(data)

        self.assertEqual(working_days(roster, employee["id"]), set())
        self.assertEqual(len(roster["conflicts"]), len(month_dates()))
        self.assertIn("no operating rule", roster["conflicts"][0]["reason"])
        self.assertEqual(roster["conflicts"][0]["process"], "chat")


class OutputContractTests(unittest.TestCase):
    def setUp(self):
        self.employee = make_employee("EMP-001")
        self.data = make_schedule_input(
            [self.employee], [make_client("northwind")], [make_rule(client="northwind")]
        )
        self.roster = generate_roster(self.data)

    def test_roster_is_json_serialisable_with_expected_keys(self):
        payload = json.dumps(self.roster)

        self.assertIsInstance(payload, str)
        core_keys = {"company_id", "company_name", "period", "status", "algorithm_version",
                      "generated_at", "replaced_roster_id", "assignments", "conflicts", "summary"}
        self.assertTrue(set(self.roster).issuperset(core_keys))
        self.assertIn("recipient_summary", self.roster)
        self.assertIn("validation", self.roster)
        summary_keys = self.roster["summary"]
        self.assertIn("total_requirements", summary_keys)
        self.assertIn("fulfilled_requirements", summary_keys)
        self.assertIn("unfulfilled_requirements", summary_keys)
        self.assertIn("total_required_assignments", summary_keys)
        self.assertIn("total_allocated_assignments", summary_keys)
        self.assertIn("total_conflicts", summary_keys)
        self.assertEqual(self.roster["status"], "draft")
        self.assertEqual(self.roster["company_id"], COMPANY_ID)

    def test_assignments_use_roster_json_layout(self):
        entry = self.roster["assignments"][self.employee["id"]]

        self.assertEqual(entry["employee_code"], "EMP-001")
        self.assertEqual(entry["employee_name"], "EMP-001 Tester")
        self.assertIn("1", entry["days"])
        self.assertEqual(entry["days"]["1"]["status"], "working")
        self.assertTrue(entry["days"]["4"]["is_weekly_off"])  # Sunday

    def test_generation_is_deterministic(self):
        again = generate_roster(self.data)

        self.assertEqual(again["assignments"], self.roster["assignments"])
        self.assertEqual(again["conflicts"], self.roster["conflicts"])

    def test_invalid_input_is_rejected(self):
        broken = dict(self.data)
        del broken["clients"]
        with self.assertRaises(ValueError):
            generate_roster(broken)

        bad_period = dict(self.data)
        bad_period["period"] = {**self.data["period"], "start_date": "2026-01-31", "end_date": "2026-01-01"}
        with self.assertRaises(ValueError):
            generate_roster(bad_period)


if __name__ == "__main__":
    unittest.main()
