"""Seed an edge-case demo dataset and generate its monthly roster.

Extends the demo company from ``seed_demo`` with a second pod, more employees,
five additional clients and a roster for January 2026. Safe to run repeatedly.

Edge cases covered
------------------
* Two pods with two distinct pod leads.
* Weekly offs spread over Monday, Tuesday, Thursday, Friday, Saturday, Sunday.
* Two clients (Acme Retail, Orbit Electronics) sharing the ``cs`` process code,
  plus Pulse Fitness operating ``cs`` on Sundays and public holidays.
* One employee with a restricted availability window (14:00-18:00) that does
  not cover the client shift, so they must be excluded.
* One understaffed process (Vertex needs 3 email agents; only one agent has
  that process).
* One inactive client (Dormant Logistics) that must never be staffed.
* Two public holidays per client with different operating policies.
* A generalist (no current process) who can serve any process.
* Consecutive-day caps of 5 and 6 days on different rules.

Run::

    uv run python manage.py seed_edge_cases            # January 2026
    uv run python manage.py seed_edge_cases --month 2 --year 2026
"""

from collections import Counter
from datetime import date, time

from django.core.management.base import BaseCommand
from django.db import transaction

from roster.models import Client, Company, Employee, OperatingRule, Pod, Roster
from roster.services.scheduling_algo import generate_roster
from roster.services.data_fetcher import get_schedule_input

from roster.management.commands.seed_demo import COMPANY_NAME

EXTRA_CLIENTS = [
    {
        "client_code": "ORBIT",
        "name": "Orbit Electronics",
        "industry": "Consumer Electronics",
        "description": "Shares the cs process code with Acme Retail to test cross-client eligibility.",
        "processes": [
            {"code": "cs", "name": "Customer Support", "required_employees": 1,
             "operating_days": [0, 1, 2, 3, 4]},
        ],
        "public_holidays": [{"date": "2026-01-26", "name": "Republic Day"}],
        "staffing_requirements": {"min_staff_per_day": 1, "min_staff_per_process": {"cs": 1}},
        "is_active": True,
        "rules": [
            {"process": "cs", "weekdays": [0, 1, 2, 3, 4], "sunday": False,
             "holiday": False, "min_staff": 1, "max_consecutive": 5},
        ],
    },
    {
        "client_code": "PULSE",
        "name": "Pulse Fitness",
        "industry": "Fitness",
        "description": "Round-the-clock support: Sundays and public holidays are operational.",
        "processes": [
            {"code": "cs", "name": "Customer Support", "required_employees": 1,
             "operating_days": [0, 1, 2, 3, 4, 5, 6]},
        ],
        "public_holidays": [{"date": "2026-01-26", "name": "Republic Day"}],
        "staffing_requirements": {"min_staff_per_day": 1, "min_staff_per_process": {"cs": 1}},
        "is_active": True,
        "rules": [
            {"process": "cs", "weekdays": [0, 1, 2, 3, 4, 5, 6], "sunday": True,
             "holiday": True, "min_staff": 1, "max_consecutive": 5},
        ],
    },
    {
        "client_code": "VERTEX",
        "name": "Vertex Fintech",
        "industry": "Financial Services",
        "description": "Needs three email agents but only one agent holds the process: expected gaps.",
        "processes": [
            {"code": "email", "name": "Email Support", "required_employees": 3,
             "operating_days": [0, 1, 2, 3, 4]},
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
            {"date": "2026-01-14", "name": "Makar Sankranti"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 3, "min_staff_per_process": {"email": 3},
            "recommended_headcount": 4,
        },
        "is_active": True,
        "rules": [
            {"process": "email", "weekdays": [0, 1, 2, 3, 4], "sunday": False,
             "holiday": False, "min_staff": 3, "max_consecutive": 6},
        ],
    },
    {
        "client_code": "EVEREST",
        "name": "Everest Travel",
        "industry": "Travel",
        "description": "Six-day voice operation with two closed public holidays.",
        "processes": [
            {"code": "voice", "name": "Voice Support", "required_employees": 1,
             "operating_days": [0, 1, 2, 3, 4, 5]},
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
            {"date": "2026-01-14", "name": "Makar Sankranti"},
        ],
        "staffing_requirements": {"min_staff_per_day": 1, "min_staff_per_process": {"voice": 1}},
        "is_active": True,
        "rules": [
            {"process": "voice", "weekdays": [0, 1, 2, 3, 4, 5], "sunday": False,
             "holiday": False, "min_staff": 1, "max_consecutive": 6},
        ],
    },
    {
        "client_code": "DORMANT",
        "name": "Dormant Logistics",
        "industry": "Logistics",
        "description": "Inactive client: must never receive assignments.",
        "processes": [
            {"code": "chat", "name": "Chat Support", "required_employees": 1,
             "operating_days": [0, 1, 2, 3, 4]},
        ],
        "public_holidays": [],
        "staffing_requirements": {"min_staff_per_day": 1},
        "is_active": False,
        "rules": [
            {"process": "chat", "weekdays": [0, 1, 2, 3, 4], "sunday": False,
             "holiday": False, "min_staff": 1, "max_consecutive": 6},
        ],
    },
]

EXTRA_EMPLOYEES = [
    # code, first, last, email, role, weekly off, client code, process, available_from, available_to
    ("EMP-007", "Neha", "Kapoor", "neha@demo.test", "pod_lead", 1, "ACME", "cs", time(9), time(18)),
    ("EMP-008", "Vikram", "Singh", "vikram@demo.test", "agent", 3, "ACME", "cs", time(9), time(18)),
    ("EMP-009", "Ananya", "Iyer", "ananya@demo.test", "agent", 5, "VERTEX", "email", time(14), time(18)),
    ("EMP-010", "Rohit", "Das", "rohit@demo.test", "agent", 0, "EVEREST", "voice", time(9), time(18)),
    ("EMP-011", "Sara", "Khan", "sara@demo.test", "senior_agent", 6, None, "", time(9), time(18)),
]


class Command(BaseCommand):
    help = "Add edge-case pods, employees, clients and generate a roster."

    def add_arguments(self, parser):
        parser.add_argument("--month", type=int, default=1)
        parser.add_argument("--year", type=int, default=2026)

    @transaction.atomic
    def handle(self, *args, **options):
        month, year = options["month"], options["year"]
        company = Company.objects.get(name=COMPANY_NAME)
        client_by_code = {client.client_code: client for client in company.clients.all()}

        # --- Clients, processes, holidays and operating rules -----------------
        for spec in EXTRA_CLIENTS:
            client, _ = Client.objects.update_or_create(
                company=company,
                client_code=spec["client_code"],
                defaults={
                    "name": spec["name"],
                    "industry": spec["industry"],
                    "description": spec["description"],
                    "processes": spec["processes"],
                    "public_holidays": spec["public_holidays"],
                    "staffing_requirements": spec["staffing_requirements"],
                    "is_active": spec["is_active"],
                },
            )
            client_by_code[spec["client_code"]] = client
            for rule in spec["rules"]:
                OperatingRule.objects.update_or_create(
                    company=company,
                    client=client,
                    process=rule["process"],
                    defaults={
                        "operating_weekdays": rule["weekdays"],
                        "sunday_operational": rule["sunday"],
                        "public_holiday_operational": rule["holiday"],
                        "min_staff_per_day": rule["min_staff"],
                        "shift_start_time": time(9),
                        "shift_end_time": time(18),
                        "max_consecutive_working_days": rule["max_consecutive"],
                        "is_active": True,
                    },
                )

        # --- Pods and employees ------------------------------------------------
        Pod.objects.get(company=company, name="Pod Alpha")
        beta, _ = Pod.objects.get_or_create(company=company, name="Pod Beta")

        created_employees = []
        for code, first, last, email, role, off_day, client_code, process, start, end in EXTRA_EMPLOYEES:
            employee, _ = Employee.objects.update_or_create(
                company=company,
                employee_code=code,
                defaults={
                    "first_name": first,
                    "last_name": last,
                    "email": email,
                    "role": role,
                    "employment_status": Employee.EmploymentStatus.ACTIVE,
                    "date_of_joining": date(2025, 3, 1),
                    "weekly_off_day": off_day,
                    "available_from": start,
                    "available_to": end,
                    "pod": beta if code in {"EMP-007", "EMP-008", "EMP-009", "EMP-010", "EMP-011"}
                    else alpha,
                    "current_client": client_by_code.get(client_code),
                    "current_process": process,
                    "assignment_started_on": date(2025, 3, 1),
                },
            )
            created_employees.append(employee)

        beta.lead = Employee.objects.get(company=company, employee_code="EMP-007")
        beta.full_clean()
        beta.save()

        # --- Roster ------------------------------------------------------------
        schedule_input = get_schedule_input(str(company.id), month, year)
        preview = generate_roster(schedule_input)

        roster, created = Roster.objects.update_or_create(
            company=company,
            year=year,
            month=month,
            defaults={
                "status": Roster.Status.DRAFT,
                "assignments": preview["assignments"],
                "metadata": {
                    "algorithm_version": preview["algorithm_version"],
                    "generated_at": preview["generated_at"],
                    "generated_by": "seed_edge_cases",
                    "summary": preview["summary"],
                    "conflicts": preview["conflicts"],
                },
            },
        )

        reasons = Counter(conflict.get("reason", "unknown") for conflict in preview["conflicts"])
        assigned_clients = {
            day.get("client")
            for entry in preview["assignments"].values()
            for day in entry["days"].values()
            if day.get("status") == "working"
        }

        self.stdout.write(
            self.style.SUCCESS(
                f"Edge-case data ready for {company.name}.\n"
                f"Clients: {company.clients.count()} "
                f"({company.clients.filter(is_active=True).count()} active), "
                f"pods: {company.pods.count()}, employees: {company.employees.count()}.\n"
                f"Roster {roster.get_month_display()} {year}: "
                f"{len(preview['assignments'])} employees, "
                f"{preview['summary'].get('filled_positions', 0)} filled / "
                f"{preview['summary'].get('requirement_slots', 0)} required slots, "
                f"{len(preview['conflicts'])} conflicts, "
                f"{len(assigned_clients)} clients staffed."
                f"{'' if created else ' (existing roster updated)'}\n"
                f"Conflict reasons: {dict(reasons)}"
            )
        )
