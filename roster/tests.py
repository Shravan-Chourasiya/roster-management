"""Tests for the scheduling data-access layer in ``roster.services.data_fetcher``."""

from datetime import date, time

from django.test import TestCase

from roster.models import Client, Company, Employee, OperatingRule, Pod, Roster
from roster.services import data_fetcher as fetcher


def make_employee(company, code, **overrides):
    values = {
        "company": company,
        "employee_code": code,
        "first_name": f"First{code}",
        "last_name": "Tester",
        "email": f"{code.lower()}@example.com",
        "date_of_joining": date(2024, 1, 1),
    }
    values.update(overrides)
    return Employee.objects.create(**values)


class DataFetcherTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Acme Support")
        cls.other_company = Company.objects.create(name="Globex")

        cls.northwind = Client.objects.create(
            company=cls.company,
            name="Northwind",
            client_code="NW-01",
            industry="Retail",
            processes=[
                {"code": "voice", "name": "Voice Support", "headcount": 12},
                {"code": "email", "name": "Email Support", "headcount": 6},
            ],
            public_holidays=[{"date": "2026-01-26", "name": "Republic Day"}],
            staffing_requirements={
                "min_staff_per_day": 8,
                "recommended_headcount": 14,
                "min_staff_per_process": {"voice": 5, "email": 3},
            },
        )
        cls.inactive_client = Client.objects.create(
            company=cls.company, name="Dormant Co", client_code="DM-01", is_active=False
        )
        cls.other_client = Client.objects.create(
            company=cls.other_company,
            name="Initech",
            client_code="IN-01",
            processes=[{"code": "voice", "name": "Other Voice"}],
        )

        cls.pod = Pod.objects.create(company=cls.company, name="Pod Alpha")
        cls.other_pod = Pod.objects.create(company=cls.other_company, name="Pod Omega")

        cls.employee = make_employee(
            cls.company,
            "EMP-001",
            pod=cls.pod,
            first_name="Asha",
            last_name="Rao",
            email="asha@acme.test",
            role=Employee.Role.SENIOR_AGENT,
            weekly_off_day=Employee.Weekday.SUNDAY,
            available_from=time(9, 0),
            available_to=time(18, 0),
            current_client=cls.northwind,
            current_process="voice",
            assignment_started_on=date(2026, 1, 1),
        )
        cls.probation_employee = make_employee(
            cls.company,
            "EMP-002",
            pod=cls.pod,
            employment_status=Employee.EmploymentStatus.PROBATION,
            role=Employee.Role.AGENT,
        )
        cls.resigned_employee = make_employee(
            cls.company,
            "EMP-003",
            employment_status=Employee.EmploymentStatus.RESIGNED,
        )
        cls.other_employee = make_employee(
            cls.other_company, "GX-001", first_name="Globex", last_name="One"
        )

        cls.pod.lead = cls.employee
        cls.pod.save(update_fields=["lead"])

        cls.rule = OperatingRule.objects.create(
            company=cls.company,
            client=cls.northwind,
            process="voice",
            operating_weekdays=[0, 1, 2, 3, 4],
            min_staff_per_day=5,
            shift_start_time=time(9, 0),
            shift_end_time=time(18, 0),
        )
        cls.company_rule = OperatingRule.objects.create(
            company=cls.company,
            client=None,
            process="",
            operating_weekdays=[0, 1, 2, 3, 4, 5],
            min_staff_per_day=2,
        )
        cls.inactive_rule = OperatingRule.objects.create(
            company=cls.company,
            client=cls.northwind,
            process="email",
            operating_weekdays=[0],
            is_active=False,
        )
        cls.other_rule = OperatingRule.objects.create(
            company=cls.other_company,
            client=cls.other_client,
            process="voice",
            operating_weekdays=[0],
        )

        cls.roster = Roster.objects.create(
            company=cls.company,
            year=2026,
            month=1,
            status=Roster.Status.DRAFT,
            assignments={
                str(cls.employee.id): {
                    "employee_code": "EMP-001",
                    "employee_name": "Asha Rao",
                    "days": {
                        "5": {
                            "status": "working",
                            "client": str(cls.northwind.id),
                            "process": "voice",
                            "shift_start": "09:00",
                            "shift_end": "18:00",
                        },
                        "6": {"status": "weekly_off", "is_weekly_off": True},
                    },
                }
            },
        )
        cls.other_roster = Roster.objects.create(
            company=cls.other_company,
            year=2026,
            month=1,
            assignments={
                str(cls.other_employee.id): {
                    "employee_code": "GX-001",
                    "employee_name": "Globex One",
                    "days": {"5": {"status": "working"}},
                }
            },
        )


class CompanyDataTests(DataFetcherTestCase):
    def test_company_data_includes_counts_and_settings(self):
        data = fetcher.get_company_data(self.company.id)

        self.assertEqual(data["name"], "Acme Support")
        self.assertEqual(data["employee_count"], 3)
        self.assertEqual(data["schedulable_employee_count"], 2)
        self.assertEqual(data["client_count"], 2)
        self.assertEqual(data["active_client_count"], 1)
        self.assertEqual(data["pod_count"], 1)
        self.assertEqual(data["timezone"], "Asia/Kolkata")
        self.assertTrue(data["is_active"])

    def test_unknown_company_raises(self):
        with self.assertRaises(Company.DoesNotExist):
            fetcher.get_company_data("00000000-0000-0000-0000-000000000000")


class EmployeeFetchTests(DataFetcherTestCase):
    def test_employees_are_scoped_to_the_company(self):
        employees = fetcher.get_employees(self.company.id)
        codes = [employee["employee_code"] for employee in employees]

        self.assertEqual(codes, ["EMP-001", "EMP-002", "EMP-003"])
        self.assertNotIn("GX-001", codes)
        self.assertTrue(all(e["company_id"] == str(self.company.id) for e in employees))

    def test_filter_by_employment_status(self):
        active = fetcher.get_employees(
            self.company.id, {"employment_status": Employee.EmploymentStatus.ACTIVE}
        )
        self.assertEqual([e["employee_code"] for e in active], ["EMP-001"])

        schedulable = fetcher.get_employees(
            self.company.id, {"employment_status": ["active", "probation"]}
        )
        self.assertEqual(
            [e["employee_code"] for e in schedulable], ["EMP-001", "EMP-002"]
        )

    def test_filter_by_role_pod_client_and_search(self):
        by_role = fetcher.get_employees(self.company.id, {"role": "senior_agent"})
        self.assertEqual([e["employee_code"] for e in by_role], ["EMP-001"])

        by_pod = fetcher.get_employees(self.company.id, {"pod_id": self.pod.id})
        self.assertEqual([e["employee_code"] for e in by_pod], ["EMP-001", "EMP-002"])

        by_client = fetcher.get_employees(self.company.id, {"client_id": self.northwind.id})
        self.assertEqual([e["employee_code"] for e in by_client], ["EMP-001"])

        by_search = fetcher.get_employees(self.company.id, {"search": "asha"})
        self.assertEqual([e["employee_code"] for e in by_search], ["EMP-001"])

    def test_unknown_filter_is_rejected(self):
        with self.assertRaises(ValueError):
            fetcher.get_employees(self.company.id, {"department": "voice"})

    def test_employee_data_includes_pod_lead_and_current_assignment(self):
        data = fetcher.get_employee_data(self.employee.id)

        self.assertEqual(data["full_name"], "Asha Rao")
        self.assertEqual(data["company"]["name"], "Acme Support")
        self.assertEqual(data["pod"]["name"], "Pod Alpha")
        self.assertEqual(data["pod_lead"]["employee_code"], "EMP-001")
        self.assertEqual(data["weekly_off_day"], {"index": 6, "name": "Sunday"})
        self.assertEqual(data["availability"], {"from": "09:00", "to": "18:00"})
        self.assertEqual(data["current_assignment"]["client"]["name"], "Northwind")
        self.assertEqual(data["current_assignment"]["process"], "voice")
        self.assertEqual(data["current_assignment"]["started_on"], "2026-01-01")
        self.assertEqual(data["role"], "senior_agent")
        self.assertEqual(data["employment_status"], "active")

    def test_employee_assignments_come_from_roster_json(self):
        assignments = fetcher.get_employee_assignments(self.employee.id)

        self.assertEqual(len(assignments), 1)
        assignment = assignments[0]
        self.assertEqual(assignment["roster_id"], str(self.roster.id))
        self.assertEqual((assignment["year"], assignment["month"]), (2026, 1))
        self.assertEqual(assignment["status"], "draft")
        self.assertEqual(assignment["assigned_day_count"], 2)
        self.assertEqual(assignment["days"]["5"]["process"], "voice")

    def test_employee_assignments_do_not_cross_companies(self):
        assignments = fetcher.get_employee_assignments(self.other_employee.id)
        roster_ids = {assignment["roster_id"] for assignment in assignments}

        self.assertEqual(roster_ids, {str(self.other_roster.id)})
        self.assertNotIn(str(self.roster.id), roster_ids)

    def test_availability_filters_by_date_range(self):
        inside = fetcher.get_employee_availability(
            self.employee.id, "2026-01-06", "2026-01-31"
        )
        self.assertEqual(inside["assigned_day_count"], 1)
        self.assertEqual(inside["assigned_days"][0]["date"], "2026-01-06")
        self.assertTrue(inside["assigned_days"][0]["is_weekly_off"])
        self.assertEqual(inside["weekly_off_day"]["name"], "Sunday")
        self.assertEqual(inside["availability"]["from"], "09:00")

        outside = fetcher.get_employee_availability(
            self.employee.id, date(2026, 1, 7), date(2026, 1, 31)
        )
        self.assertEqual(outside["assigned_days"], [])
        self.assertEqual(outside["assigned_day_count"], 0)

    def test_availability_rejects_inverted_range(self):
        with self.assertRaises(ValueError):
            fetcher.get_employee_availability(self.employee.id, "2026-01-31", "2026-01-01")


class ClientFetchTests(DataFetcherTestCase):
    def test_clients_are_scoped_and_can_exclude_inactive(self):
        all_clients = fetcher.get_clients(self.company.id)
        self.assertEqual(
            {client["client_code"] for client in all_clients}, {"NW-01", "DM-01"}
        )

        active = fetcher.get_clients(self.company.id, active_only=True)
        self.assertEqual([client["client_code"] for client in active], ["NW-01"])
        self.assertNotIn(
            "IN-01", {client["client_code"] for client in all_clients}
        )

    def test_client_processes(self):
        processes = fetcher.get_client_processes(self.northwind.id)
        self.assertEqual([process["code"] for process in processes], ["voice", "email"])
        self.assertEqual(fetcher.get_client_processes(self.other_client.id)[0]["code"], "voice")

    def test_client_requirements(self):
        requirements = fetcher.get_client_requirements(self.northwind.id)

        self.assertEqual(requirements["client_name"], "Northwind")
        self.assertEqual(requirements["min_staff_per_day"], 8)
        self.assertEqual(requirements["min_staff_per_process"]["voice"], 5)
        self.assertEqual(requirements["recommended_headcount"], 14)

    def test_client_data(self):
        data = fetcher.get_client_data(self.northwind.id)

        self.assertEqual(data["company"]["name"], "Acme Support")
        self.assertEqual(data["industry"], "Retail")
        self.assertEqual(data["public_holidays"][0]["date"], "2026-01-26")
        self.assertEqual(data["process_codes"], ["voice", "email"])


class SchedulingFetchTests(DataFetcherTestCase):
    def test_operating_rules_are_active_and_company_scoped(self):
        rules = fetcher.get_operating_rules(self.company.id)
        rule_ids = {rule["id"] for rule in rules}

        self.assertEqual(rule_ids, {str(self.rule.id), str(self.company_rule.id)})
        self.assertNotIn(str(self.inactive_rule.id), rule_ids)
        self.assertNotIn(str(self.other_rule.id), rule_ids)

        client_rule = next(rule for rule in rules if rule["id"] == str(self.rule.id))
        self.assertEqual(client_rule["operating_weekday_names"][0], "Monday")
        self.assertEqual(client_rule["shift"], {"start": "09:00", "end": "18:00"})
        self.assertEqual(client_rule["client"]["name"], "Northwind")

    def test_operating_rules_narrow_to_client_and_company_wide(self):
        rules = fetcher.get_operating_rules(self.company.id, client_id=self.northwind.id)

        self.assertEqual(len(rules), 2)
        self.assertTrue(
            all(rule["client"] is None or rule["client"]["id"] == str(self.northwind.id) for rule in rules)
        )
        self.assertNotIn(str(self.other_rule.id), {rule["id"] for rule in rules})

    def test_pods_include_lead_and_member_count(self):
        pods = fetcher.get_pods(self.company.id)

        self.assertEqual(len(pods), 1)
        self.assertEqual(pods[0]["name"], "Pod Alpha")
        self.assertEqual(pods[0]["lead"]["employee_code"], "EMP-001")
        self.assertEqual(pods[0]["member_count"], 2)

    def test_existing_roster_lookup(self):
        roster = fetcher.get_existing_roster(self.company.id, 1, 2026)

        self.assertIsNotNone(roster)
        self.assertEqual(roster["id"], str(self.roster.id))
        self.assertEqual(roster["status"], "draft")
        self.assertIn(str(self.employee.id), roster["assignments"])

        self.assertIsNone(fetcher.get_existing_roster(self.company.id, 2, 2026))

        with self.assertRaises(ValueError):
            fetcher.get_existing_roster(self.company.id, 13, 2026)

    def test_schedule_input_structure(self):
        data = fetcher.get_schedule_input(self.company.id, 1, 2026)

        self.assertEqual(
            set(data),
            {
                "company",
                "period",
                "employees",
                "employee_assignments",
                "clients",
                "pods",
                "operating_rules",
                "existing_roster",
                "fetched_at",
            },
        )
        self.assertEqual(data["company"]["name"], "Acme Support")
        self.assertEqual(data["period"]["days_in_month"], 31)
        self.assertEqual(data["period"]["start_date"], "2026-01-01")
        self.assertEqual(data["period"]["end_date"], "2026-01-31")
        self.assertEqual(data["period"]["first_weekday"], {"index": 3, "name": "Thursday"})

        employee_codes = [employee["employee_code"] for employee in data["employees"]]
        self.assertEqual(employee_codes, ["EMP-001", "EMP-002"])

        self.assertEqual([client["client_code"] for client in data["clients"]], ["NW-01"])
        self.assertEqual(data["existing_roster"]["id"], str(self.roster.id))
        self.assertEqual(
            set(data["employee_assignments"]), {str(self.employee.id), str(self.probation_employee.id)}
        )

    def test_schedule_input_never_mixes_companies(self):
        data = fetcher.get_schedule_input(self.company.id, 1, 2026)
        company_id = str(self.company.id)

        self.assertTrue(all(e["company_id"] == company_id for e in data["employees"]))
        self.assertTrue(all(c["company_id"] == company_id for c in data["clients"]))
        self.assertTrue(all(p["company_id"] == company_id for p in data["pods"]))
        self.assertTrue(all(r["company_id"] == company_id for r in data["operating_rules"]))
        self.assertNotIn("GX-001", [e["employee_code"] for e in data["employees"]])

    def test_schedule_input_uses_a_fixed_number_of_queries(self):
        with self.assertNumQueries(6):
            fetcher.get_schedule_input(self.company.id, 1, 2026)
