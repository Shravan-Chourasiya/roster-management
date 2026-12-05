"""API tests for the roster REST layer.

Covers authentication, company isolation, employee self-service, client JSON
configuration, pods, operating rules, roster CRUD, manual assignment edits and
the alpha-1 generation endpoint.
"""

import uuid
from datetime import date, time

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from roster.models import Client, Company, Employee, OperatingRule, Pod, Roster

User = get_user_model()


class ApiTestBase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Northwind Services")
        cls.other_company = Company.objects.create(name="Other Services")

        cls.client_a = Client.objects.create(
            company=cls.company,
            name="Acme Retail",
            client_code="ACME",
            processes=[{"code": "voice", "name": "Voice Support"}],
            public_holidays=[{"date": "2026-01-26", "name": "Republic Day"}],
            staffing_requirements={"min_staff_per_day": 1},
        )
        cls.client_b = Client.objects.create(
            company=cls.other_company,
            name="Foreign Client",
            client_code="FGN",
            processes=[{"code": "voice", "name": "Voice Support"}],
        )
        cls.pod = Pod.objects.create(company=cls.company, name="Pod Alpha")

        cls.manager = Employee.objects.create(
            company=cls.company,
            pod=cls.pod,
            employee_code="EMP-001",
            first_name="Maya",
            last_name="Manager",
            email="manager@example.com",
            role=Employee.Role.MANAGER,
            date_of_joining=date(2024, 1, 1),
            weekly_off_day=6,
            available_from=time(9),
            available_to=time(18),
            current_client=cls.client_a,
            current_process="voice",
        )
        cls.agent = Employee.objects.create(
            company=cls.company,
            employee_code="EMP-002",
            first_name="Arun",
            last_name="Agent",
            email="agent@example.com",
            role=Employee.Role.AGENT,
            date_of_joining=date(2024, 3, 1),
            weekly_off_day=6,
            available_from=time(9),
            available_to=time(18),
            current_client=cls.client_a,
            current_process="voice",
        )
        cls.other_employee = Employee.objects.create(
            company=cls.other_company,
            employee_code="EMP-900",
            first_name="Other",
            last_name="Person",
            email="other@example.com",
            date_of_joining=date(2024, 1, 1),
        )
        cls.rule = OperatingRule.objects.create(
            company=cls.company,
            client=cls.client_a,
            process="voice",
            operating_weekdays=[0, 1, 2, 3, 4, 5, 6],
            sunday_operational=True,
            min_staff_per_day=1,
            shift_start_time=time(9),
            shift_end_time=time(18),
        )

        cls.manager_user = User.objects.create_user(
            username="manager@example.com", email="manager@example.com", password="secret123"
        )
        cls.agent_user = User.objects.create_user(
            username="agent@example.com", email="agent@example.com", password="secret123"
        )

    def login_manager(self):
        self.client.force_login(self.manager_user)

    def login_agent(self):
        self.client.force_login(self.agent_user)


class AuthTests(ApiTestBase):
    def test_anonymous_requests_are_rejected(self):
        response = self.client.get("/api/employees/")
        self.assertEqual(response.status_code, 403)

    def test_login_and_logout_use_session_auth(self):
        self.client.get("/api/auth/csrf/")
        response = self.client.post(
            "/api/auth/login/",
            {"email": "manager@example.com", "password": "secret123"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["can_manage"])
        self.assertEqual(response.data["employee"]["employee_code"], "EMP-001")

        me = self.client.get("/api/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["company"]["name"], "Northwind Services")

        self.assertEqual(self.client.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 403)

    def test_login_rejects_bad_password(self):
        self.client.get("/api/auth/csrf/")
        response = self.client.post(
            "/api/auth/login/",
            {"email": "manager@example.com", "password": "wrong"},
            format="json",
        )
        self.assertEqual(response.status_code, 401)

    def test_unlinked_account_gets_a_clear_error(self):
        user = User.objects.create_user(
            username="stranger@example.com", email="stranger@example.com", password="secret123"
        )
        self.client.force_login(user)
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 403)
        self.assertIn("not linked", response.data["detail"])


class EmployeeApiTests(ApiTestBase):
    def test_employee_list_is_scoped_to_self_for_agents(self):
        self.login_agent()
        response = self.client.get("/api/employees/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["employee_code"], "EMP-002")

    def test_agent_cannot_read_another_employee(self):
        self.login_agent()
        response = self.client.get(f"/api/employees/{self.manager.id}/")
        self.assertEqual(response.status_code, 404)

    def test_agent_cannot_create_or_edit_employees(self):
        self.login_agent()
        payload = {
            "employee_code": "EMP-500",
            "first_name": "New",
            "last_name": "Hire",
            "email": "new@example.com",
            "date_of_joining": "2025-01-01",
        }
        self.assertEqual(self.client.post("/api/employees/", payload, format="json").status_code, 403)
        response = self.client.patch(
            f"/api/employees/{self.manager.id}/", {"phone": "1"}, format="json"
        )
        self.assertEqual(response.status_code, 403)
        self.manager.refresh_from_db()
        self.assertEqual(self.manager.phone, "")

    def test_agent_can_update_own_availability(self):
        self.login_agent()
        response = self.client.patch(
            "/api/me/availability/", {"weekly_off_day": 0}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.weekly_off_day, 0)

    def test_agent_updates_own_profile_but_not_email(self):
        self.login_agent()
        response = self.client.patch(
            "/api/me/profile/", {"first_name": "Arun K", "phone": "98765"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.first_name, "Arun K")
        self.assertEqual(self.agent.phone, "98765")

        ignored = self.client.patch(
            "/api/me/profile/", {"email": "hijack@example.com"}, format="json"
        )
        self.assertEqual(ignored.status_code, 200)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.email, "agent@example.com")

    def test_availability_window_must_be_valid(self):
        self.login_agent()
        response = self.client.patch(
            "/api/me/availability/",
            {"available_from": "18:00", "available_to": "09:00"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_manager_lists_only_company_employees(self):
        self.login_manager()
        response = self.client.get("/api/employees/")
        self.assertEqual(response.status_code, 200)
        codes = {row["employee_code"] for row in response.data}
        self.assertEqual(codes, {"EMP-001", "EMP-002"})

    def test_manager_creates_employee_and_cannot_use_foreign_pod(self):
        self.login_manager()
        payload = {
            "employee_code": "EMP-003",
            "first_name": "Neha",
            "last_name": "Iyer",
            "email": "neha@example.com",
            "date_of_joining": "2025-02-01",
            "role": "agent",
            "weekly_off_day": 2,
            "pod": str(self.pod.id),
            "current_client": str(self.client_a.id),
            "available_from": "09:00",
            "available_to": "18:00",
        }
        response = self.client.post("/api/employees/", payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Employee.objects.filter(company=self.company).count(), 3)

        foreign_pod = Pod.objects.create(company=self.other_company, name="Foreign Pod")
        payload["employee_code"] = "EMP-004"
        payload["email"] = "four@example.com"
        payload["pod"] = str(foreign_pod.id)
        response = self.client.post("/api/employees/", payload, format="json")
        self.assertEqual(response.status_code, 400)

    def test_manager_cannot_edit_foreign_employee(self):
        self.login_manager()
        response = self.client.patch(
            f"/api/employees/{self.other_employee.id}/", {"phone": "1"}, format="json"
        )
        self.assertEqual(response.status_code, 404)

    def test_delete_deactivates_employee(self):
        self.login_manager()
        response = self.client.delete(f"/api/employees/{self.agent.id}/")
        self.assertEqual(response.status_code, 200)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.employment_status, Employee.EmploymentStatus.TERMINATED)
        self.assertTrue(Employee.objects.filter(pk=self.agent.pk).exists())


class ClientApiTests(ApiTestBase):
    def test_manager_updates_processes_and_rules_are_synced(self):
        self.login_manager()
        response = self.client.put(
            f"/api/clients/{self.client_a.id}/processes/",
            {
                "processes": [
                    {
                        "code": "voice",
                        "name": "Voice Support",
                        "required_employees": 2,
                        "operating_days": [0, 1, 2, 3, 4],
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["rules_synced"], ["voice"])
        rule = OperatingRule.objects.get(company=self.company, client=self.client_a, process="voice")
        self.assertEqual(rule.min_staff_per_day, 2)
        self.assertEqual(rule.operating_weekdays, [0, 1, 2, 3, 4])
        self.assertFalse(rule.sunday_operational)

    def test_process_validation_rejects_bad_operating_days(self):
        self.login_manager()
        response = self.client.put(
            f"/api/clients/{self.client_a.id}/processes/",
            {"processes": [{"code": "voice", "name": "Voice", "operating_days": [9]}]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_holidays_replace_and_validate(self):
        self.login_manager()
        response = self.client.put(
            f"/api/clients/{self.client_a.id}/holidays/",
            {"public_holidays": [{"date": "2026-08-15", "name": "Independence Day"}]},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["public_holidays"]), 1)

        bad = self.client.put(
            f"/api/clients/{self.client_a.id}/holidays/",
            {"public_holidays": [{"date": "15-08-2026", "name": "Bad"}]},
            format="json",
        )
        self.assertEqual(bad.status_code, 400)

    def test_agent_cannot_modify_clients(self):
        self.login_agent()
        response = self.client.patch(
            f"/api/clients/{self.client_a.id}/", {"name": "Hacked"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_client_dashboard_and_isolation(self):
        self.login_manager()
        response = self.client.get(f"/api/dashboard/clients/{self.client_a.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["client"]["name"], "Acme Retail")
        self.assertIn("upcoming_operational_dates", response.data)

        foreign = self.client.get(f"/api/dashboard/clients/{self.client_b.id}/")
        self.assertEqual(foreign.status_code, 404)


class PodAndRuleApiTests(ApiTestBase):
    def test_pod_crud_and_member_assignment(self):
        self.login_manager()
        response = self.client.post(
            "/api/pods/", {"name": "Pod Beta", "lead": str(self.agent.id)}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        pod_id = response.data["id"]

        members = self.client.put(
            f"/api/pods/{pod_id}/members/",
            {"employee_ids": [str(self.agent.id)]},
            format="json",
        )
        self.assertEqual(members.status_code, 200)
        self.agent.refresh_from_db()
        self.assertEqual(str(self.agent.pod_id), pod_id)

        cleared = self.client.put(
            f"/api/pods/{pod_id}/members/", {"employee_ids": []}, format="json"
        )
        self.assertEqual(cleared.status_code, 200)
        self.agent.refresh_from_db()
        self.assertIsNone(self.agent.pod_id)

    def test_rule_duplicate_and_invalid_weekday(self):
        self.login_manager()
        duplicate = self.client.post(
            "/api/operating-rules/",
            {
                "client": str(self.client_a.id),
                "process": "voice",
                "operating_weekdays": [0, 1],
                "min_staff_per_day": 1,
            },
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)

        invalid = self.client.post(
            "/api/operating-rules/",
            {"client": str(self.client_a.id), "process": "email", "operating_weekdays": [9]},
            format="json",
        )
        self.assertEqual(invalid.status_code, 400)

    def test_foreign_rule_is_not_visible(self):
        foreign_rule = OperatingRule.objects.create(
            company=self.other_company, client=self.client_b, process="voice", operating_weekdays=[0]
        )
        self.login_manager()
        response = self.client.get(f"/api/operating-rules/{foreign_rule.id}/")
        self.assertEqual(response.status_code, 404)


class RosterApiTests(ApiTestBase):
    def test_generate_preview_save_filter_and_edit(self):
        self.login_manager()

        preview = self.client.post(
            "/api/rosters/generate/", {"month": 1, "year": 2026}, format="json"
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data["algorithm_version"], "0.2-alpha")
        self.assertIn(str(self.manager.id), preview.data["assignments"])
        self.assertIsInstance(preview.data["conflicts"], list)

        # Alpha 2 adds recipient_summary and validation to the preview shape when
        # there are pods/leads on the company. This minimal test company has no
        # pod lead in the schedule input, so recipient_summary may be omitted.
        if preview.data.get("recipient_summary") is not None:
            self.assertIn("company_conflict_count", preview.data["recipient_summary"])

        save = self.client.post(
            "/api/rosters/",
            {
                "year": 2026,
                "month": 1,
                "assignments": preview.data["assignments"],
                "metadata": {
                    "conflicts": preview.data["conflicts"],
                    "summary": preview.data["summary"],
                    "algorithm_version": preview.data["algorithm_version"],
                },
            },
            format="json",
        )
        self.assertEqual(save.status_code, 201, save.data)
        roster_id = save.data["id"]

        duplicate = self.client.post(
            "/api/rosters/",
            {"year": 2026, "month": 1, "assignments": {}},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)

        listing = self.client.get("/api/rosters/?month=1&year=2026")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.data), 1)

        by_client = self.client.get(f"/api/rosters/?client={self.client_a.id}")
        self.assertEqual(len(by_client.data), 1)

        edit = self.client.post(
            f"/api/rosters/{roster_id}/assignment/",
            {
                "employee_id": str(self.agent.id),
                "day": 1,
                "assignment": {
                    "client": str(self.client_a.id),
                    "process": "voice",
                    "shift_start": "09:00",
                    "shift_end": "18:00",
                    "status": "working",
                },
            },
            format="json",
        )
        self.assertEqual(edit.status_code, 200, edit.data)
        self.assertEqual(
            edit.data["assignments"][str(self.agent.id)]["days"]["1"]["process"], "voice"
        )

        bad_client = self.client.post(
            f"/api/rosters/{roster_id}/assignment/",
            {
                "employee_id": str(self.agent.id),
                "day": 2,
                "assignment": {"client": str(self.client_b.id), "status": "working"},
            },
            format="json",
        )
        self.assertEqual(bad_client.status_code, 400)

        deleted = self.client.delete(f"/api/rosters/{roster_id}/")
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(Roster.objects.filter(pk=roster_id).exists())

    def test_unknown_employee_in_assignments_is_rejected(self):
        self.login_manager()
        response = self.client.post(
            "/api/rosters/",
            {
                "year": 2026,
                "month": 2,
                "assignments": {
                    str(uuid.uuid4()): {
                        "employee_code": "X",
                        "employee_name": "Ghost",
                        "days": {"1": {"status": "weekly_off"}},
                    }
                },
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_agent_cannot_generate_or_list_rosters(self):
        self.login_agent()
        self.assertEqual(
            self.client.post(
                "/api/rosters/generate/", {"month": 1, "year": 2026}, format="json"
            ).status_code,
            403,
        )
        listing = self.client.get("/api/rosters/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data, [])

    def test_employee_reads_own_roster_and_client_roster_rows(self):
        self.login_manager()
        preview = self.client.post(
            "/api/rosters/generate/", {"month": 1, "year": 2026}, format="json"
        )
        self.client.post(
            "/api/rosters/",
            {"year": 2026, "month": 1, "assignments": preview.data["assignments"]},
            format="json",
        )
        self.login_agent()
        mine = self.client.get("/api/me/roster/?month=1&year=2026")
        self.assertEqual(mine.status_code, 200)
        self.assertEqual(len(mine.data["rosters"]), 1)

        self.login_manager()
        rows = self.client.get(f"/api/clients/{self.client_a.id}/roster/?month=1&year=2026")
        self.assertEqual(rows.status_code, 200)
        self.assertTrue(rows.data["rows"])
        self.assertTrue(all(row["process"] == "voice" for row in rows.data["rows"]))

    def test_company_dashboard_statistics(self):
        self.login_manager()
        response = self.client.get("/api/dashboard/company/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total_employees"], 2)
        self.assertEqual(response.data["total_clients"], 1)
        self.assertEqual(response.data["total_pods"], 1)

        self.login_agent()
        self.assertEqual(self.client.get("/api/dashboard/company/").status_code, 403)


class ApiValidationTests(ApiTestBase):
    def test_missing_required_fields_return_field_errors(self):
        self.login_manager()
        response = self.client.post(
            "/api/employees/", {"employee_code": "EMP-X"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("first_name", response.data)
        self.assertIn("date_of_joining", response.data)

    def test_foreign_client_reference_is_rejected(self):
        self.login_manager()
        response = self.client.post(
            "/api/employees/",
            {
                "employee_code": "EMP-Y",
                "first_name": "Y",
                "last_name": "Z",
                "email": "y@example.com",
                "date_of_joining": "2025-01-01",
                "current_client": str(self.client_b.id),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("current_client", response.data)

    def test_pod_members_reject_foreign_employee(self):
        self.login_manager()
        response = self.client.put(
            f"/api/pods/{self.pod.id}/members/",
            {"employee_ids": [str(self.other_employee.id)]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_roster_metadata_conflicts_survive_retrieval(self):
        self.login_manager()
        conflict = {
            "date": "2026-01-01",
            "client_id": str(self.client_a.id),
            "client_name": "Acme Retail",
            "process": "voice",
            "required": 2,
            "allocated": 1,
            "missing": 1,
            "reason": "test",
        }
        created = self.client.post(
            "/api/rosters/",
            {
                "year": 2026,
                "month": 3,
                "assignments": {},
                "metadata": {"conflicts": [conflict], "summary": {"filled_positions": 1}},
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        fetched = self.client.get(f"/api/rosters/{created.data['id']}/")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.data["metadata"]["conflicts"], [conflict])
        self.assertEqual(fetched.data["metadata"]["summary"]["filled_positions"], 1)

    def test_generation_without_rules_reports_conflicts(self):
        self.login_manager()
        OperatingRule.objects.filter(company=self.company).delete()
        preview = self.client.post(
            "/api/rosters/generate/", {"month": 4, "year": 2026}, format="json"
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertTrue(preview.data["conflicts"])
        self.assertIn("no operating rule", preview.data["conflicts"][0]["reason"])
        self.assertEqual(preview.data["summary"]["filled_positions"], 0)

    def test_client_roster_is_company_scoped(self):
        self.login_manager()
        response = self.client.get(f"/api/clients/{self.client_b.id}/roster/")
        self.assertEqual(response.status_code, 404)
