"""Seed a demo company so the assessment website can be explored.

Creates one company, two clients with processes/holidays/staffing, one pod,
employees and operating rules. Safe to run repeatedly (get_or_create).

    uv run python manage.py seed_demo --manager-password ... --agent-password ...

The two passwords create (or update) two Django users whose emails match seeded
employees, which is how the API links an account to an employee record.
"""

from datetime import date, time

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from roster.models import Client, Company, Employee, OperatingRule, Pod

User = get_user_model()

COMPANY_NAME = "Demo Support Co"

CLIENTS = [
    {
        "client_code": "ACME",
        "name": "Acme Retail",
        "industry": "D2C Retail",
        "description": "Customer support for a D2C lifestyle brand.",
        "processes": [
            {
                "code": "cs",
                "name": "Customer Support",
                "required_employees": 2,
                "operating_days": [0, 1, 2, 3, 4, 5, 6],
            },
            {
                "code": "acc",
                "name": "Abandoned Cart Conversion",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
            {"date": "2026-08-15", "name": "Independence Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 2,
            "min_staff_per_process": {"cs": 2, "acc": 1},
            "recommended_headcount": 6,
        },
        "rules": [
            {"process": "cs", "weekdays": [0, 1, 2, 3, 4, 5, 6], "sunday": True, "min_staff": 2},
            {"process": "acc", "weekdays": [0, 1, 2, 3, 4], "sunday": False, "min_staff": 1},
        ],
    },
    {
        "client_code": "NOVA",
        "name": "Nova Wellness",
        "industry": "Health & Wellness",
        "description": "Retention and NDR support for a wellness brand.",
        "processes": [
            {"code": "retention", "name": "Retention", "required_employees": 1, "operating_days": [0, 1, 2, 3, 4]},
            {"code": "ndr", "name": "NDR Support", "required_employees": 1, "operating_days": [0, 1, 2, 3, 4, 5]},
        ],
        "public_holidays": [{"date": "2026-01-26", "name": "Republic Day"}],
        "staffing_requirements": {"min_staff_per_day": 1, "min_staff_per_process": {"retention": 1, "ndr": 1}},
        "rules": [
            {"process": "retention", "weekdays": [0, 1, 2, 3, 4], "sunday": False, "min_staff": 1},
            {"process": "ndr", "weekdays": [0, 1, 2, 3, 4, 5], "sunday": False, "min_staff": 1},
        ],
    },
]

EMPLOYEES = [
    ("EMP-001", "Maya", "Manager", "manager@demo.test", "manager", 4, "acme", "cs"),
    ("EMP-002", "Arun", "Agent", "agent@demo.test", "agent", 6, "acme", "cs"),
    ("EMP-003", "Priya", "Shah", "priya@demo.test", "senior_agent", 5, "acme", "cs"),
    ("EMP-004", "Rahul", "Verma", "rahul@demo.test", "agent", 0, "acme", "acc"),
    ("EMP-005", "Isha", "Nair", "isha@demo.test", "agent", 2, "nova", "retention"),
    ("EMP-006", "Karan", "Mehta", "karan@demo.test", "qa_analyst", 6, "nova", "ndr"),
]


class Command(BaseCommand):
    help = "Create demo roster data and two login accounts for the website."

    def add_arguments(self, parser):
        parser.add_argument("--manager-password", required=True)
        parser.add_argument("--agent-password", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        company, _ = Company.objects.get_or_create(
            name=COMPANY_NAME,
            defaults={
                "description": "Customer-experience partner for D2C brands.",
                "contact_email": "ops@demo.test",
                "timezone": "Asia/Kolkata",
            },
        )

        clients = {}
        for spec in CLIENTS:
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
                    "is_active": True,
                },
            )
            clients[spec["client_code"].lower()] = client
            for rule in spec["rules"]:
                OperatingRule.objects.update_or_create(
                    company=company,
                    client=client,
                    process=rule["process"],
                    defaults={
                        "operating_weekdays": rule["weekdays"],
                        "sunday_operational": rule["sunday"],
                        "public_holiday_operational": False,
                        "min_staff_per_day": rule["min_staff"],
                        "shift_start_time": time(9),
                        "shift_end_time": time(18),
                        "is_active": True,
                    },
                )

        pod, _ = Pod.objects.get_or_create(company=company, name="Pod Alpha")

        employees = []
        for code, first, last, email, role, off_day, client_key, process in EMPLOYEES:
            employee, _ = Employee.objects.update_or_create(
                company=company,
                employee_code=code,
                defaults={
                    "first_name": first,
                    "last_name": last,
                    "email": email,
                    "role": role,
                    "employment_status": Employee.EmploymentStatus.ACTIVE,
                    "date_of_joining": date(2024, 1, 15),
                    "weekly_off_day": off_day,
                    "available_from": time(9),
                    "available_to": time(18),
                    "pod": pod,
                    "current_client": clients[client_key],
                    "current_process": process,
                    "assignment_started_on": date(2025, 1, 1),
                },
            )
            employees.append(employee)

        pod.lead = employees[0]
        pod.full_clean()
        pod.save()

        manager_user, _ = User.objects.get_or_create(
            username="manager@demo.test", defaults={"email": "manager@demo.test", "is_staff": True}
        )
        manager_user.email = "manager@demo.test"
        manager_user.is_staff = True
        manager_user.set_password(options["manager_password"])
        manager_user.save()

        agent_user, _ = User.objects.get_or_create(
            username="agent@demo.test", defaults={"email": "agent@demo.test"}
        )
        agent_user.email = "agent@demo.test"
        agent_user.set_password(options["agent_password"])
        agent_user.save()

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {company.name}: {len(employees)} employees, "
                f"{len(clients)} clients, 1 pod and operating rules.\n"
                "Company view: manager@demo.test (staff/manager)\n"
                "Employee view: agent@demo.test (agent)"
            )
        )
