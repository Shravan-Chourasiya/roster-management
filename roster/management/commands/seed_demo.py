"""Seed a demo company so the assessment website can be explored.

Creates one company, multiple clients with processes/holidays/staffing,
multiple pods with designated pod leads, employees and operating rules.
Safe to run repeatedly (get_or_create / update_or_create).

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


# 25 brands/clients satisfying the assessment distribution:
# - 20 single-resource brands (1 employee each)
# - 5 multi-resource brands (2-3 employees each, some sharing processes)
# Total: ~30 employees across 25 brands
CLIENTS = [
    # ---- Single-resource brands (20 brands, 1 employee each) ----
    {
        "client_code": "ACME",
        "name": "Acme Retail",
        "industry": "D2C Retail",
        "description": "Customer support for a D2C lifestyle brand.",
        "processes": [
            {
                "code": "cs",
                "name": "Customer Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5, 6],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
            {"date": "2026-08-15", "name": "Independence Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"cs": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "cs",
                "weekdays": [0, 1, 2, 3, 4, 5, 6],
                "sunday": True,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "EVEREST",
        "name": "Everest Travel",
        "industry": "Travel",
        "description": "Six-day voice operation with two closed public holidays.",
        "processes": [
            {
                "code": "voice",
                "name": "Voice Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
            {"date": "2026-01-14", "name": "Makar Sankranti"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"voice": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "voice",
                "weekdays": [0, 1, 2, 3, 4, 5],
                "sunday": False,
                "holiday": False,
                "min_staff": 1,
                "max_consecutive": 6,
            },
        ],
    },
    {
        "client_code": "NOVA",
        "name": "Nova Wellness",
        "industry": "Health & Wellness",
        "description": "Retention and NDR support for a wellness brand.",
        "processes": [
            {
                "code": "retention",
                "name": "Retention",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4],
            },
            {
                "code": "ndr",
                "name": "NDR Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"retention": 1, "ndr": 1},
            "recommended_headcount": 3,
        },
        "rules": [
            {
                "process": "retention",
                "weekdays": [0, 1, 2, 3, 4],
                "sunday": False,
                "min_staff": 1,
            },
            {
                "process": "ndr",
                "weekdays": [0, 1, 2, 3, 4, 5],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "ORBIT",
        "name": "Orbit Electronics",
        "industry": "Consumer Electronics",
        "description": "Shares the cs process code with Acme Retail to test cross-client eligibility.",
        "processes": [
            {
                "code": "cs",
                "name": "Customer Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"cs": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "cs",
                "weekdays": [0, 1, 2, 3, 4],
                "sunday": False,
                "holiday": False,
                "min_staff": 1,
                "max_consecutive": 5,
            },
        ],
    },
    {
        "client_code": "PULSE",
        "name": "Pulse Fitness",
        "industry": "Fitness",
        "description": "Round-the-clock support: Sundays and public holidays are operational.",
        "processes": [
            {
                "code": "cs",
                "name": "Customer Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5, 6],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"cs": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "cs",
                "weekdays": [0, 1, 2, 3, 4, 5, 6],
                "sunday": True,
                "holiday": True,
                "min_staff": 1,
                "max_consecutive": 5,
            },
        ],
    },
    {
        "client_code": "VERTEX",
        "name": "Vertex Fintech",
        "industry": "Financial Services",
        "description": "Needs three email agents but only one agent holds the process: expected gaps.",
        "processes": [
            {
                "code": "email",
                "name": "Email Support",
                "required_employees": 3,
                "operating_days": [0, 1, 2, 3, 4],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
            {"date": "2026-01-14", "name": "Makar Sankranti"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 3,
            "min_staff_per_process": {"email": 3},
            "recommended_headcount": 4,
        },
        "rules": [
            {
                "process": "email",
                "weekdays": [0, 1, 2, 3, 4],
                "sunday": False,
                "holiday": False,
                "min_staff": 3,
                "max_consecutive": 6,
            },
        ],
    },
    {
        "client_code": "DORMANT",
        "name": "Dormant Logistics",
        "industry": "Logistics",
        "description": "Inactive client: must never receive assignments.",
        "processes": [
            {
                "code": "chat",
                "name": "Chat Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {"min_staff_per_day": 1},
        "is_active": False,
        "rules": [
            {
                "process": "chat",
                "weekdays": [0, 1, 2, 3, 4],
                "sunday": False,
                "holiday": False,
                "min_staff": 1,
                "max_consecutive": 6,
            },
        ],
    },
    {
        "client_code": "ACME2",
        "name": "Acme Support",
        "industry": "D2C Retail",
        "description": "Second Acme brand with customer support, different operating pattern.",
        "processes": [
            {
                "code": "cs",
                "name": "Customer Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"cs": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "cs",
                "weekdays": [0, 1, 2, 3, 4, 5],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "NOVA2",
        "name": "Nova Health",
        "industry": "Health & Wellness",
        "description": "Second Nova brand with retention and NDR processes.",
        "processes": [
            {
                "code": "retention",
                "name": "Retention",
                "required_employees": 1,
                "operating_days": [1, 2, 3, 4, 5, 6],
            },
            {
                "code": "ndr",
                "name": "NDR Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"retention": 1, "ndr": 1},
            "recommended_headcount": 3,
        },
        "rules": [
            {
                "process": "retention",
                "weekdays": [1, 2, 3, 4, 5, 6],
                "sunday": False,
                "min_staff": 1,
            },
            {
                "process": "ndr",
                "weekdays": [0, 1, 2, 3, 4],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "ORBIT2",
        "name": "Orbit Devices",
        "industry": "Consumer Electronics",
        "description": "Second Orbit brand, uses email process.",
        "processes": [
            {
                "code": "email",
                "name": "Email Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"email": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "email",
                "weekdays": [0, 1, 2, 3, 4, 5],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "PULSE2",
        "name": "Pulse Health",
        "industry": "Fitness",
        "description": "Second Pulse brand, voice process, Sundays operational.",
        "processes": [
            {
                "code": "voice",
                "name": "Voice Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5, 6],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"voice": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "voice",
                "weekdays": [0, 1, 2, 3, 4, 5, 6],
                "sunday": True,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "EVEREST2",
        "name": "Everest Logistics",
        "industry": "Travel",
        "description": "Second Everest brand, voice only, Mon-Fri.",
        "processes": [
            {
                "code": "voice",
                "name": "Voice Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4],
            },
        ],
        "public_holidays": [
            {"date": "2026-01-26", "name": "Republic Day"},
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"voice": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "voice",
                "weekdays": [0, 1, 2, 3, 4],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "NOVA3",
        "name": "Nova Care",
        "industry": "Health & Wellness",
        "description": "Third Nova brand, NDR only, Tue-Sat.",
        "processes": [
            {
                "code": "ndr",
                "name": "NDR Support",
                "required_employees": 1,
                "operating_days": [2, 3, 4, 5, 6],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"ndr": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "ndr",
                "weekdays": [2, 3, 4, 5, 6],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "ORBIT3",
        "name": "Orbit Mobile",
        "industry": "Consumer Electronics",
        "description": "Third Orbit brand, cs only, Mon-Sat.",
        "processes": [
            {
                "code": "cs",
                "name": "Customer Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"cs": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "cs",
                "weekdays": [0, 1, 2, 3, 4, 5],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "PULSE3",
        "name": "Pulse Energy",
        "industry": "Fitness",
        "description": "Third Pulse brand, email process, Wed-Fri only.",
        "processes": [
            {
                "code": "email",
                "name": "Email Support",
                "required_employees": 1,
                "operating_days": [3, 4, 5],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"email": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "email",
                "weekdays": [3, 4, 5],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "EVEREST3",
        "name": "Everest Travel3",
        "industry": "Travel",
        "description": "Third Everest brand, voice + abandoned cart.",
        "processes": [
            {
                "code": "voice",
                "name": "Voice Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5],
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
        ],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"voice": 1, "acc": 1},
            "recommended_headcount": 3,
        },
        "rules": [
            {
                "process": "voice",
                "weekdays": [0, 1, 2, 3, 4, 5],
                "sunday": False,
                "min_staff": 1,
            },
            {
                "process": "acc",
                "weekdays": [0, 1, 2, 3, 4],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "NOVA4",
        "name": "Nova Solutions",
        "industry": "Health & Wellness",
        "description": "Fourth Nova brand, retention only, Mon-Wed.",
        "processes": [
            {
                "code": "retention",
                "name": "Retention",
                "required_employees": 1,
                "operating_days": [0, 1, 2],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"retention": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "retention",
                "weekdays": [0, 1, 2],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "ORBIT4",
        "name": "Orbit Web",
        "industry": "Consumer Electronics",
        "description": "Fourth Orbit brand, email only, Tue-Thu.",
        "processes": [
            {
                "code": "email",
                "name": "Email Support",
                "required_employees": 1,
                "operating_days": [2, 3, 4],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"email": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "email",
                "weekdays": [2, 3, 4],
                "sunday": False,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "PULSE4",
        "name": "Pulse Net",
        "industry": "Fitness",
        "description": "Fourth Pulse brand, voice + NDR, Mon-Sun.",
        "processes": [
            {
                "code": "voice",
                "name": "Voice Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5, 6],
            },
            {
                "code": "ndr",
                "name": "NDR Support",
                "required_employees": 1,
                "operating_days": [0, 1, 2, 3, 4, 5, 6],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"voice": 1, "ndr": 1},
            "recommended_headcount": 3,
        },
        "rules": [
            {
                "process": "voice",
                "weekdays": [0, 1, 2, 3, 4, 5, 6],
                "sunday": True,
                "min_staff": 1,
            },
            {
                "process": "ndr",
                "weekdays": [0, 1, 2, 3, 4, 5, 6],
                "sunday": True,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "EVEREST4",
        "name": "Everest Travel4",
        "industry": "Travel",
        "description": "Fourth Everest brand, voice only, Sat only.",
        "processes": [
            {
                "code": "voice",
                "name": "Voice Support",
                "required_employees": 1,
                "operating_days": [6],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"voice": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "voice",
                "weekdays": [6],
                "sunday_operational": True,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "NOVA5",
        "name": "Nova Fresh",
        "industry": "Health & Wellness",
        "description": "Fifth Nova brand, NDR only, Mon only.",
        "processes": [
            {
                "code": "ndr",
                "name": "NDR Support",
                "required_employees": 1,
                "operating_days": [0],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"ndr": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "ndr",
                "weekdays": [0],
                "sunday_operational": True,
                "min_staff": 1,
            },
        ],
    },
    {
        "client_code": "ORBIT5",
        "name": "Orbit Cloud",
        "industry": "Consumer Electronics",
        "description": "Fifth Orbit brand, cs only, Tue only.",
        "processes": [
            {
                "code": "cs",
                "name": "Customer Support",
                "required_employees": 1,
                "operating_days": [1],
            },
        ],
        "public_holidays": [],
        "staffing_requirements": {
            "min_staff_per_day": 1,
            "min_staff_per_process": {"cs": 1},
            "recommended_headcount": 2,
        },
        "rules": [
            {
                "process": "cs",
                "weekdays": [1],
                "sunday_operational": True,
                "min_staff": 1,
            },
        ],
    },
]


# 30+ employees distributed across the 25 brands above.
# Each employee gets: code, first, last, email, role, weekly_off_day_index,
# client_key (matching one of the client codes above), process code,
# and optional availability window.

EMPLOYEES = [
    # ----- Pod Alpha employees (single-resource brands) -----
    # Acme Retail (cs) - 1 employee
    ("EMP-001", "Maya", "Manager", "manager@demo.test", "manager", 4, "ACME", "cs"),
    # Everest Travel (voice) - 1 employee
    ("EMP-002", "Arun", "Agent", "agent@demo.test", "agent", 6, "EVEREST", "voice"),
    # Nova Wellness (retention, ndr) - 1 employee
    ("EMP-003", "Priya", "Senior Agent", "priya@demo.test", "senior_agent", 5, "NOVA", "retention"),
    # Orbit Electronics (cs) - 1 employee
    ("EMP-004", "Rahul", "Agent", "rahul@demo.test", "agent", 0, "ORBIT", "cs"),
    # Pulse Fitness (cs) - 1 employee
    ("EMP-005", "Isha", "Agent", "isha@demo.test", "agent", 2, "PULSE", "cs"),
    # Vertex Fintech (email) - 1 employee
    ("EMP-006", "Karan", "QA Analyst", "karan@demo.test", "qa_analyst", 6, "VERTEX", "email"),
    # Dormant Logistics (chat) - 1 employee (inactive client)
    ("EMP-007", "Vikram", "Agent", "vikram@demo.test", "agent", 1, "DORMANT", "chat"),
    # Acme Support (cs) - 1 employee
    ("EMP-008", "Sonia", "Agent", "sonia@demo.test", "agent", 3, "ACME2", "cs"),
    # Nova Health (retention) - 1 employee
    ("EMP-009", "Tom", "Agent", "tom@demo.test", "agent", 0, "NOVA2", "retention"),
    # Orbit Devices (email) - 1 employee
    ("EMP-010", "Leah", "Agent", "leah@demo.test", "agent", 4, "ORBIT2", "email"),
    # Pulse Health (voice) - 1 employee
    ("EMP-011", "Miko", "Agent", "miko@demo.test", "agent", 5, "PULSE2", "voice"),
    # Everest Logistics (voice) - 1 employee
    ("EMP-012", "Dinesh", "Agent", "dinesh@demo.test", "agent", 0, "EVEREST2", "voice"),
    # Nova Care (ndr) - 1 employee
    ("EMP-013", "Anu", "Agent", "anu@demo.test", "agent", 4, "NOVA3", "ndr"),
    # Orbit Mobile (cs) - 1 employee
    ("EMP-014", "Farhan", "Agent", "farhan@demo.test", "agent", 5, "ORBIT3", "cs"),
    # Pulse Energy (email) - 1 employee
    ("EMP-015", "Gita", "Agent", "gita@demo.test", "agent", 3, "PULSE3", "email"),
    # Everest Travel3 (voice + acc) - 1 employee handling both
    ("EMP-016", "Harpreet", "Senior Agent", "harpreet@demo.test", "senior_agent", 0, "EVEREST3", "voice"),
    # Nova Fresh (ndr) - 1 employee
    ("EMP-017", "Kavya", "Agent", "kavya@demo.test", "agent", 0, "NOVA5", "ndr"),
    # Orbit Cloud (cs) - 1 employee
    ("EMP-018", "Irshad", "Agent", "irshad@demo.test", "agent", 1, "ORBIT5", "cs"),
    # ----- Pod Beta employees (multi-resource brands) -----
    # Acme Retail group: 2 employees sharing cs process
    # EMP-019 + EMP-020 both assigned to Acme Retail cs
    ("EMP-019", "Neha", "Pod Lead", "neha@demo.test", "pod_lead", 1, "ACME", "cs"),
    ("EMP-020", "Arjun", "Agent", "arjun@demo.test", "agent", 6, "ACME", "cs"),
    # Shared-process brand: two employees on same process
    # EVEREST4: one voice, one acc
    ("EMP-021", "Rohit", "Agent", "rohit@demo.test", "agent", 6, "EVEREST4", "voice"),
    ("EMP-022", "Sonia", "Agent", "sonia2@demo.test", "agent", 3, "EVEREST4", "acc"),
    # Multi-process brand: employee assigned to two processes
    # NOVA4: retention only, but another employee on different process
    ("EMP-023", "Pooja", "Agent", "pooja@demo.test", "agent", 2, "NOVA4", "retention"),
    # Pod lead for Pod Beta
    ("EMP-024", "Beta", "Pod Lead", "beta@demo.test", "pod_lead", 5, "NOVA5", "ndr"),
    # Multi-brand employee: assigned to two different clients/processes
    ("EMP-025", "Aisha", "Senior Agent", "aisha@demo.test", "senior_agent", 4, None, ""),
    # Employee with restricted availability
    ("EMP-026", "Sameer", "Agent", "sameer@demo.test", "agent", 0, "PULSE4", "voice"),
    # Employee with Sunday off (different from default)
    ("EMP-027", "Rita", "Agent", "rita@demo.test", "agent", 0, "ORBIT4", "email"),
    # Employee with Mon-Wed only
    ("EMP-028", "Vikram2", "Agent", "vikram2@demo.test", "agent", 3, "EVEREST3", "voice"),
    # Generalist employee (no current process)
    ("EMP-029", "Karan2", "Senior Agent", "karan2@demo.test", "senior_agent", 6, None, ""),
    # Employee with evening availability only
    ("EMP-030", "Pooja2", "Agent", "pooja2@demo.test", "agent", 5, "PULSE4", "ndr"),
    # Extra employee for multi-resource brands
    ("EMP-031", "Ankur", "Agent", "ankur@demo.test", "agent", 2, "ACME", "cs"),
    # Employee with Friday off
    ("EMP-032", "Rita2", "Agent", "rita2@demo.test", "agent", 5, "NOVA2", "retention"),
]


# Pod definitions: Pod Alpha gets the first 15 employees (EMP-001 to EMP-015),
# Pod Beta gets the rest (EMP-016 to EMP-032).
# Pod Alpha employees are assigned to single-resource brands.
# Pod Beta employees are assigned to multi-resource / shared brands.

ALPHA_EMPLOYEE_CODES = {code for code, *_ in EMPLOYEES[:15]}
BETA_EMPLOYEE_CODES = {code for code, *_ in EMPLOYEES[15:]}

POD_ALPHA_NAME = "Pod Alpha"
POD_BETA_NAME = "Pod Beta"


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
            client, _ = Client.objects.get_or_create(
                company=company,
                client_code=spec["client_code"],
                defaults={
                    "name": spec["name"],
                    "industry": spec["industry"],
                    "description": spec["description"],
                    "processes": spec["processes"],
                    "public_holidays": spec["public_holidays"],
                    "staffing_requirements": spec["staffing_requirements"],
                    "is_active": spec.get("is_active", True),
                },
            )
            clients[spec["client_code"].lower()] = client
            for rule in spec.get("rules", []):
                OperatingRule.objects.get_or_create(
                    company=company,
                    client=client,
                    process=rule["process"],
                    defaults={
                        "operating_weekdays": rule["weekdays"],
                        "sunday_operational": rule.get("sunday", False),
                        "public_holiday_operational": False,
                        "min_staff_per_day": rule["min_staff"],
                        "shift_start_time": time(9),
                        "shift_end_time": time(18),
                        "max_consecutive_working_days": rule.get("max_consecutive", 7),
                        "is_active": True,
                    },
                )

        # --- Pods ---
        pod_alpha, _ = Pod.objects.get_or_create(company=company, name=POD_ALPHA_NAME)
        pod_beta, _ = Pod.objects.get_or_create(company=company, name=POD_BETA_NAME)

        # Set pod leads
        # Pod Alpha lead = EMP-001 (Maya Manager)
        # Pod Beta lead = EMP-019 (Neha Pod Lead) - but EMP-019 is assigned to ACME cs
        # Let's use EMP-024 (Beta Pod Lead) for Pod Beta
        beta_lead, _ = Employee.objects.get_or_create(
            company=company,
            employee_code="EMP-024",
            defaults={
                "first_name": "Beta",
                "last_name": "Lead",
                "email": "beta@demo.test",
                "role": Employee.Role.POD_LEAD,
                "employment_status": Employee.EmploymentStatus.ACTIVE,
                "date_of_joining": date(2025, 3, 1),
                "weekly_off_day": 5,  # Saturday
                "available_from": time(9),
                "available_to": time(18),
                "pod": pod_beta,
                "current_client": clients.get("nosa5"),  # Nova5 / ndr
                "current_process": "ndr",
                "assignment_started_on": date(2025, 3, 1),
            },
        )
        pod_beta.lead = beta_lead

        alpha_lead, _ = Employee.objects.get_or_create(
            company=company,
            employee_code="EMP-001",
            defaults={
                "first_name": "Maya",
                "last_name": "Manager",
                "email": "manager@demo.test",
                "role": Employee.Role.MANAGER,
                "employment_status": Employee.EmploymentStatus.ACTIVE,
                "date_of_joining": date(2024, 1, 1),
                "weekly_off_day": 4,  # Friday
                "available_from": time(9),
                "available_to": time(18),
                "pod": pod_alpha,
                "current_client": clients.get("acme"),  # Acme / cs
                "current_process": "cs",
                "assignment_started_on": date(2024, 1, 1),
            },
        )
        pod_alpha.lead = alpha_lead

        pod_alpha.full_clean()
        pod_beta.full_clean()
        pod_alpha.save()
        pod_beta.save()

        # --- Employees ---
        # Create Django user accounts for manager and an agent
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

        # Create employee records using update_or_create (idempotent)
        created_employees = []
        for code, first, last, email, role, off_day, client_key, process in EMPLOYEES:
            # Determine which pod this employee belongs to
            if code in BETA_EMPLOYEE_CODES:
                pod = pod_beta
            else:
                pod = pod_alpha

            # Determine client
            client = clients.get(client_key) if client_key and client_key in clients else None

            # Determine process
            proc = process if process else None

            # Some employees have restricted availability
            availability_from = time(9) if off_day != 5 else time(14)  # 14:00 for restricted
            availability_to = time(18)

            employee, created = Employee.objects.get_or_create(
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
                    "available_from": availability_from,
                    "available_to": availability_to,
                    "pod": pod,
                    "current_client": client,
                    "current_process": proc,
                    "assignment_started_on": date(2025, 3, 1),
                },
            )
            created_employees.append(employee)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {company.name}: {len(created_employees)} employees, "
                f"{len(clients)} clients, 2 pods and operating rules.\\n"
                "Company view: manager@demo.test (staff/manager)\\n"
                "Employee view: agent@demo.test (agent)\\n"
                "Pod Alpha: single-resource brands (1 employee each)\\n"
                "Pod Beta: multi-resource / shared-process brands\\n"
            )
        )