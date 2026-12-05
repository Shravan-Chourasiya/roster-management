"""Serializers for the roster REST API.

Writes reuse the model ``clean()`` validation so the API and the ORM enforce the
same JSON shapes and cross-company references. Company ownership always comes
from the authenticated principal (``context["company"]``), never from the
request body.
"""

import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from roster.models import Client, Company, Employee, OperatingRule, Pod, Roster
from roster.services import scheduling_algo


def _save_with_model_validation(instance) -> None:
    """Run model validation and re-raise it as DRF field errors."""
    try:
        instance.full_clean()
    except DjangoValidationError as exc:
        raise serializers.ValidationError(exc.message_dict) from exc
    instance.save()


class CompanySerializer(serializers.ModelSerializer):
    class Meta:
        model = Company
        fields = [
            "id",
            "name",
            "description",
            "contact_email",
            "contact_phone",
            "address",
            "timezone",
            "is_active",
        ]
        read_only_fields = ["id"]


class EmployeeSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    role_display = serializers.CharField(source="get_role_display", read_only=True)
    employment_status_display = serializers.CharField(
        source="get_employment_status_display", read_only=True
    )
    weekly_off_day_name = serializers.CharField(
        source="get_weekly_off_day_display", read_only=True
    )
    pod_name = serializers.SerializerMethodField()
    current_client_name = serializers.SerializerMethodField()

    class Meta:
        model = Employee
        fields = [
            "id",
            "employee_code",
            "first_name",
            "last_name",
            "full_name",
            "email",
            "phone",
            "role",
            "role_display",
            "employment_status",
            "employment_status_display",
            "date_of_joining",
            "weekly_off_day",
            "weekly_off_day_name",
            "available_from",
            "available_to",
            "pod",
            "pod_name",
            "current_client",
            "current_client_name",
            "current_process",
            "assignment_started_on",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        company = self.context.get("company")
        if company is not None:
            self.fields["pod"].queryset = Pod.objects.filter(company=company)
            self.fields["current_client"].queryset = Client.objects.filter(company=company)
            self.fields["pod"].allow_null = True
            self.fields["pod"].required = False
            self.fields["current_client"].allow_null = True
            self.fields["current_client"].required = False

    def get_pod_name(self, obj: Employee) -> str | None:
        return obj.pod.name if obj.pod_id else None

    def get_current_client_name(self, obj: Employee) -> str | None:
        return obj.current_client.name if obj.current_client_id else None

    def create(self, validated_data):
        employee = Employee(company=self.context["company"], **validated_data)
        _save_with_model_validation(employee)
        return employee

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        _save_with_model_validation(instance)
        return instance


class SelfProfileSerializer(serializers.ModelSerializer):
    """The profile subset an employee may change on their own record."""

    class Meta:
        model = Employee
        fields = ["first_name", "last_name", "phone"]

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        _save_with_model_validation(instance)
        return instance


class AvailabilitySerializer(serializers.ModelSerializer):
    """The availability subset an employee is allowed to edit."""

    weekly_off_day_name = serializers.CharField(
        source="get_weekly_off_day_display", read_only=True
    )

    class Meta:
        model = Employee
        fields = ["weekly_off_day", "weekly_off_day_name", "available_from", "available_to"]

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        _save_with_model_validation(instance)
        return instance


class ClientSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source="company.name", read_only=True)
    process_codes = serializers.SerializerMethodField()

    class Meta:
        model = Client
        fields = [
            "id",
            "name",
            "client_code",
            "description",
            "industry",
            "processes",
            "public_holidays",
            "staffing_requirements",
            "is_active",
            "company_name",
            "process_codes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_process_codes(self, obj: Client) -> list[str]:
        return [
            process["code"]
            for process in (obj.processes or [])
            if isinstance(process, dict) and process.get("code")
        ]

    def create(self, validated_data):
        client = Client(company=self.context["company"], **validated_data)
        _save_with_model_validation(client)
        return client

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        _save_with_model_validation(instance)
        return instance


class ClientProcessesSerializer(serializers.Serializer):
    processes = serializers.ListField(child=serializers.DictField(), allow_empty=True)


class ClientHolidaysSerializer(serializers.Serializer):
    public_holidays = serializers.ListField(child=serializers.DictField(), allow_empty=True)


class ConflictSerializer(serializers.Serializer):
    """Serialise an Alpha 2 conflict document for the website.

    This mirrors the structured shape produced by ``scheduling_algo.generate_roster``
    (and stored in ``Roster.metadata.conflicts``). It is intentionally a
    ``Serializer`` rather than a ModelSerializer because conflicts are stored
    as JSON in the roster document, not in their own table.
    """

    conflict_id = serializers.CharField()
    conflict_type = serializers.ChoiceField(choices=list(scheduling_algo.CONFLICT_TYPES.keys()))
    severity = serializers.ChoiceField(choices=list(scheduling_algo.SEVERITIES))
    date = serializers.CharField(allow_null=True)
    company_id = serializers.CharField()
    client_id = serializers.CharField(allow_null=True)
    client_name = serializers.CharField(allow_null=True)
    process = serializers.CharField(allow_null=True)
    pod_ids = serializers.ListField(child=serializers.CharField(), allow_empty=True)
    affected_employee_ids = serializers.ListField(child=serializers.CharField(), allow_empty=True)
    required_count = serializers.IntegerField()
    allocated_count = serializers.IntegerField()
    missing_count = serializers.IntegerField()
    description = serializers.CharField()
    client_description = serializers.CharField()
    suggested_action = serializers.CharField()
    status = serializers.ChoiceField(choices=["open", "resolved"])
    recipients = serializers.DictField()

    # Alpha 1 compatibility keys the existing UI still reads.
    required = serializers.IntegerField()
    allocated = serializers.IntegerField()
    missing = serializers.IntegerField()
    reason = serializers.CharField()


class PodSerializer(serializers.ModelSerializer):
    lead_name = serializers.SerializerMethodField()
    member_count = serializers.SerializerMethodField()

    class Meta:
        model = Pod
        fields = [
            "id",
            "name",
            "description",
            "lead",
            "lead_name",
            "member_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        company = self.context.get("company")
        if company is not None:
            self.fields["lead"].queryset = Employee.objects.filter(company=company)
            self.fields["lead"].allow_null = True
            self.fields["lead"].required = False

    def get_lead_name(self, obj: Pod) -> str | None:
        return obj.lead.full_name if obj.lead_id else None

    def get_member_count(self, obj: Pod) -> int:
        return obj.members.count()

    def create(self, validated_data):
        pod = Pod(company=self.context["company"], **validated_data)
        _save_with_model_validation(pod)
        return pod

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        _save_with_model_validation(instance)
        return instance


class OperatingRuleSerializer(serializers.ModelSerializer):
    client_name = serializers.SerializerMethodField()

    class Meta:
        model = OperatingRule
        fields = [
            "id",
            "client",
            "client_name",
            "process",
            "operating_weekdays",
            "sunday_operational",
            "public_holiday_operational",
            "min_staff_per_day",
            "shift_start_time",
            "shift_end_time",
            "max_consecutive_working_days",
            "notes",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        company = self.context.get("company")
        if company is not None:
            self.fields["client"].queryset = Client.objects.filter(company=company)
            self.fields["client"].allow_null = True
            self.fields["client"].required = False

    def get_client_name(self, obj: OperatingRule) -> str | None:
        return obj.client.name if obj.client_id else None

    def validate(self, attrs):
        company = self.context["company"]
        client = attrs.get("client", getattr(self.instance, "client", None))
        process = attrs.get("process", getattr(self.instance, "process", "")) or ""
        duplicates = OperatingRule.objects.filter(company=company, client=client, process=process)
        if self.instance is not None:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError(
                "An operating rule already exists for this client and process."
            )
        return attrs

    def create(self, validated_data):
        rule = OperatingRule(company=self.context["company"], **validated_data)
        _save_with_model_validation(rule)
        return rule

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        _save_with_model_validation(instance)
        return instance


class RosterSerializer(serializers.ModelSerializer):
    month_name = serializers.CharField(source="get_month_display", read_only=True)

    class Meta:
        model = Roster
        fields = ["id", "year", "month", "month_name", "status", "generated_at", "assignments", "metadata"]
        read_only_fields = ["id", "generated_at"]

    @staticmethod
    def _uuid_list(values) -> set[str]:
        parsed = set()
        for value in values:
            try:
                parsed.add(str(uuid.UUID(str(value))))
            except (ValueError, AttributeError, TypeError) as exc:
                raise serializers.ValidationError(f"'{value}' is not a valid UUID.") from exc
        return parsed

    def validate_assignments(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Assignments must be an object keyed by employee id.")

        employee_ids: set[str] = set()
        client_ids: set[str] = set()
        for employee_key, entry in value.items():
            if not isinstance(entry, dict) or not isinstance(entry.get("days"), dict):
                raise serializers.ValidationError(
                    f"assignments['{employee_key}'] must be an object with a 'days' object."
                )
            employee_ids.add(str(employee_key))
            for day, assignment in entry["days"].items():
                if not str(day).isdigit() or not 1 <= int(day) <= 31:
                    raise serializers.ValidationError(
                        f"Invalid day '{day}' for employee {employee_key}."
                    )
                if not isinstance(assignment, dict):
                    raise serializers.ValidationError(
                        f"assignments['{employee_key}']['days']['{day}'] must be an object."
                    )
                if assignment.get("status") not in {"working", "weekly_off"}:
                    raise serializers.ValidationError(
                        f"Day {day} of {employee_key} has an invalid status; "
                        "use 'working' or 'weekly_off'."
                    )
                if assignment.get("client"):
                    client_ids.add(str(assignment["client"]))

        company = self.context.get("company")
        if company is not None:
            known_employees = {
                str(pk)
                for pk in Employee.objects.filter(
                    company=company, pk__in=self._uuid_list(employee_ids)
                ).values_list("id", flat=True)
            }
            unknown = employee_ids - known_employees
            if unknown:
                raise serializers.ValidationError(
                    f"Unknown employees for this company: {', '.join(sorted(unknown)[:3])}."
                )
            if client_ids:
                known_clients = {
                    str(pk)
                    for pk in Client.objects.filter(
                        company=company, pk__in=self._uuid_list(client_ids)
                    ).values_list("id", flat=True)
                }
                unknown_clients = client_ids - known_clients
                if unknown_clients:
                    raise serializers.ValidationError(
                        f"Unknown clients for this company: {', '.join(sorted(unknown_clients)[:3])}."
                    )
        return value

    def validate_metadata(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Metadata must be a JSON object.")
        return value

    def validate(self, attrs):
        company = self.context["company"]
        year = attrs.get("year", getattr(self.instance, "year", None))
        month = attrs.get("month", getattr(self.instance, "month", None))
        duplicates = Roster.objects.filter(company=company, year=year, month=month)
        if self.instance is not None:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError(
                {"month": "A roster for this company and month already exists."}
            )
        return attrs

    def create(self, validated_data):
        roster = Roster(company=self.context["company"], **validated_data)
        _save_with_model_validation(roster)
        return roster

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        _save_with_model_validation(instance)
        return instance
