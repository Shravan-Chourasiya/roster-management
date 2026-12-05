"""Domain schema for the Smart Roster Management System.

Eight tables: Company, Employee, Client, EmployeeHistory, ClientHistory, Pod,
OperatingRule and Roster.

Configuration blobs (client processes, public holidays, staffing requirements,
roster assignments) are stored in PostgreSQL JSONB through Django's JSONField;
the expected shapes are documented on each model and validated in ``clean()``.

The pre-existing ``core`` app keeps the ``TestRecord`` demo table used by the
home page and is unrelated to this schema.
"""

import uuid
from datetime import date

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class TimeStampedModel(models.Model):
    """Abstract base that gives every table creation/update timestamps."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Company(TimeStampedModel):
    """The service provider that employs staff and serves multiple clients."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=150, unique=True)
    description = models.TextField(blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=32, blank=True)
    address = models.TextField(blank=True)
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "companies"

    def __str__(self):
        return self.name


class Client(TimeStampedModel):
    """A business receiving customer-support services from a company.

    JSON structures
    ---------------
    ``processes`` - list of the processes handled for this client::

        [
            {"code": "voice", "name": "Voice Support", "headcount": 12,
             "shift": "day", "is_primary": true,
             "required_employees": 2, "operating_days": [0, 1, 2, 3, 4]}
        ]

    ``required_employees`` and ``operating_days`` are optional per-process
    settings; when present the API mirrors them into the matching
    ``OperatingRule`` so the scheduler applies them.

    ``public_holidays`` - list of non-working dates for this client::

        [
            {"date": "2026-01-26", "name": "Republic Day", "is_optional": false},
            {"date": "2026-08-15", "name": "Independence Day"}
        ]

    ``staffing_requirements`` - per-client staffing targets::

        {
            "min_staff_per_day": 8,
            "recommended_headcount": 14,
            "min_staff_per_process": {"voice": 5, "email": 3},
            "supervisor_ratio": 0.15
        }
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="clients")
    name = models.CharField(max_length=150)
    client_code = models.CharField(max_length=32)
    description = models.TextField(blank=True)
    industry = models.CharField(max_length=100, blank=True)
    processes = models.JSONField(
        default=list,
        blank=True,
        help_text="List of objects: {code, name, headcount?, shift?, is_primary?}.",
    )
    public_holidays = models.JSONField(
        default=list,
        blank=True,
        help_text="List of objects: {date: 'YYYY-MM-DD', name, is_optional?}.",
    )
    staffing_requirements = models.JSONField(
        default=dict,
        blank=True,
        help_text="Object: {min_staff_per_day, recommended_headcount?, min_staff_per_process?}.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "client_code"], name="unique_client_code_per_company"
            ),
        ]
        indexes = [models.Index(fields=["company", "is_active"], name="client_company_active_idx")]

    def __str__(self):
        return f"{self.name} ({self.client_code})"

    def clean(self):
        """Validate the documented JSON shapes so bad data cannot be saved."""
        super().clean()
        errors = {}

        if not isinstance(self.processes, list):
            errors["processes"] = "Processes must be a list of objects."
        else:
            for index, process in enumerate(self.processes):
                if not isinstance(process, dict) or not process.get("code") or not process.get("name"):
                    errors["processes"] = (
                        f"processes[{index}] must be an object with non-empty 'code' and 'name'."
                    )
                    break
                required = process.get("required_employees")
                if required is not None and (
                    isinstance(required, bool) or not isinstance(required, int) or required < 0
                ):
                    errors["processes"] = (
                        f"processes[{index}].required_employees must be a non-negative integer."
                    )
                    break
                operating_days = process.get("operating_days")
                if operating_days is not None:
                    invalid_days = (
                        not isinstance(operating_days, list)
                        or any(
                            isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6
                            for day in operating_days
                        )
                        or len(set(operating_days)) != len(operating_days)
                    )
                    if invalid_days:
                        errors["processes"] = (
                            f"processes[{index}].operating_days must be unique integers 0-6."
                        )
                        break

        if not isinstance(self.public_holidays, list):
            errors["public_holidays"] = "Public holidays must be a list of objects."
        else:
            for index, holiday in enumerate(self.public_holidays):
                if not isinstance(holiday, dict) or not isinstance(holiday.get("date"), str):
                    errors["public_holidays"] = (
                        f"public_holidays[{index}] must be an object with an ISO 'date'."
                    )
                    break
                try:
                    date.fromisoformat(holiday["date"])
                except ValueError:
                    errors["public_holidays"] = (
                        f"public_holidays[{index}].date must be YYYY-MM-DD."
                    )
                    break

        if not isinstance(self.staffing_requirements, dict):
            errors["staffing_requirements"] = "Staffing requirements must be a JSON object."

        if errors:
            raise ValidationError(errors)


class Pod(TimeStampedModel):
    """An operational team of employees led by one of them."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="pods")
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    lead = models.ForeignKey(
        "roster.Employee",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="led_pods",
        help_text="Pod lead; must belong to the same company.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["company", "name"], name="unique_pod_name_per_company"),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.lead_id and self.lead.company_id != self.company_id:
            raise ValidationError({"lead": "The pod lead must belong to the same company."})


class Employee(TimeStampedModel):
    """An employee, including weekly off, availability and current assignment.

    Weekly off, basic availability and the current assignment live here by
    design instead of in separate tables.
    """

    class Role(models.TextChoices):
        AGENT = "agent", "Agent"
        SENIOR_AGENT = "senior_agent", "Senior Agent"
        TEAM_LEAD = "team_lead", "Team Lead"
        POD_LEAD = "pod_lead", "Pod Lead"
        QA_ANALYST = "qa_analyst", "QA Analyst"
        MANAGER = "manager", "Manager"

    class EmploymentStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        PROBATION = "probation", "Probation"
        ON_LEAVE = "on_leave", "On leave"
        RESIGNED = "resigned", "Resigned"
        TERMINATED = "terminated", "Terminated"

    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="employees")
    pod = models.ForeignKey(
        Pod, on_delete=models.SET_NULL, null=True, blank=True, related_name="members"
    )
    employee_code = models.CharField(max_length=32)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=32, blank=True)
    role = models.CharField(max_length=32, choices=Role, default=Role.AGENT)
    employment_status = models.CharField(
        max_length=20, choices=EmploymentStatus, default=EmploymentStatus.ACTIVE
    )
    date_of_joining = models.DateField()

    # Weekly off and basic availability.
    weekly_off_day = models.PositiveSmallIntegerField(
        choices=Weekday, default=Weekday.SUNDAY, help_text="0 = Monday, 6 = Sunday."
    )
    available_from = models.TimeField(null=True, blank=True)
    available_to = models.TimeField(null=True, blank=True)

    # Current assignment.
    current_client = models.ForeignKey(
        Client,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="current_employees",
    )
    current_process = models.CharField(max_length=100, blank=True)
    assignments = models.JSONField(
        default=list,
        blank=True,
        help_text="List of assignment objects: [{'client_id': '<client_uuid>', 'process': '<process_code>', 'active': true}]."
    )
    assignment_started_on = models.DateField(null=True, blank=True)

    # Date-specific planned leaves and comp-offs
    planned_leaves = models.JSONField(
        default=list,
        blank=True,
        help_text="List of leave records: [{'date': 'YYYY-MM-DD', 'type': 'planned_leave'|'comp_off'|'unavailability', 'status': 'approved'|'pending', 'description': '...'}]."
    )

    class Meta:
        ordering = ["first_name", "last_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "employee_code"], name="unique_employee_code_per_company"
            ),
            models.UniqueConstraint(
                fields=["company", "email"], name="unique_employee_email_per_company"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(available_from__isnull=True)
                    | models.Q(available_to__isnull=True)
                    | models.Q(available_to__gt=models.F("available_from"))
                ),
                name="employee_availability_window_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["company", "employment_status"], name="employee_company_status_idx"),
            models.Index(fields=["pod"], name="employee_pod_idx"),
        ]

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.employee_code})"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def clean(self):
        """Keep related company data consistent with the employee's company."""
        super().clean()
        errors = {}
        if self.pod_id and self.pod.company_id != self.company_id:
            errors["pod"] = "The pod must belong to the same company."
        if self.current_client_id and self.current_client.company_id != self.company_id:
            errors["current_client"] = "The current client must belong to the same company."
        if self.available_from and self.available_to and self.available_to <= self.available_from:
            errors["available_to"] = "Availability must end after it starts."
        if errors:
            raise ValidationError(errors)


class EmployeeHistory(models.Model):
    """Employment history and previous assignments for an employee."""

    class EventType(models.TextChoices):
        JOINED = "joined", "Joined"
        ASSIGNMENT_STARTED = "assignment_started", "Assignment started"
        ASSIGNMENT_ENDED = "assignment_ended", "Assignment ended"
        POD_CHANGED = "pod_changed", "Pod changed"
        ROLE_CHANGED = "role_changed", "Role changed"
        STATUS_CHANGED = "status_changed", "Status changed"
        EXITED = "exited", "Exited"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="history")
    client = models.ForeignKey(
        Client, on_delete=models.SET_NULL, null=True, blank=True, related_name="employee_history"
    )
    pod = models.ForeignKey(
        Pod, on_delete=models.SET_NULL, null=True, blank=True, related_name="employee_history"
    )
    event_type = models.CharField(max_length=32, choices=EventType)
    previous_role = models.CharField(max_length=32, choices=Employee.Role, blank=True)
    new_role = models.CharField(max_length=32, choices=Employee.Role, blank=True)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Free-form object, e.g. {reason, approved_by, ticket_id}.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        verbose_name_plural = "employee histories"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(effective_to__isnull=True)
                    | models.Q(effective_to__gte=models.F("effective_from"))
                ),
                name="employee_history_period_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["employee", "-effective_from"], name="emp_history_employee_date_idx"),
        ]

    def __str__(self):
        return f"{self.employee} - {self.get_event_type_display()} ({self.effective_from})"


class ClientHistory(models.Model):
    """Assignment and relationship history recorded from the client's side.

    Kept separate from EmployeeHistory because it tracks the client timeline,
    including optional satisfaction feedback.
    """

    class EventType(models.TextChoices):
        ASSIGNMENT_STARTED = "assignment_started", "Assignment started"
        ASSIGNMENT_ENDED = "assignment_ended", "Assignment ended"
        PROCESS_UPDATED = "process_updated", "Process updated"
        STAFFING_UPDATED = "staffing_updated", "Staffing updated"
        FEEDBACK_RECORDED = "feedback_recorded", "Feedback recorded"
        GENERAL = "general", "General"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="history")
    employee = models.ForeignKey(
        Employee, on_delete=models.SET_NULL, null=True, blank=True, related_name="client_history"
    )
    pod = models.ForeignKey(
        Pod, on_delete=models.SET_NULL, null=True, blank=True, related_name="client_history"
    )
    event_type = models.CharField(max_length=32, choices=EventType, default=EventType.GENERAL)
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True)
    satisfaction_score = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="Optional client satisfaction score from 1 to 5.",
    )
    feedback = models.TextField(blank=True)
    metadata = models.JSONField(
        default=dict, blank=True, help_text="Free-form object, e.g. {channel, contact_person}."
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "client histories"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(period_end__isnull=True)
                    | models.Q(period_start__isnull=True)
                    | models.Q(period_end__gte=models.F("period_start"))
                ),
                name="client_history_period_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(satisfaction_score__isnull=True)
                    | models.Q(satisfaction_score__gte=1, satisfaction_score__lte=5)
                ),
                name="client_history_score_range",
            ),
        ]
        indexes = [
            models.Index(fields=["client", "-created_at"], name="client_history_client_date_idx"),
        ]

    def __str__(self):
        return f"{self.client} - {self.get_event_type_display()} ({self.created_at:%Y-%m-%d})"


class OperatingRule(TimeStampedModel):
    """Scheduling rules that apply to a client and, optionally, one process."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="operating_rules")
    client = models.ForeignKey(
        Client,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="operating_rules",
        help_text="Leave empty for a company-wide rule.",
    )
    process = models.CharField(
        max_length=100,
        blank=True,
        help_text="Process code from Client.processes; blank means every process.",
    )
    operating_weekdays = models.JSONField(
        default=list,
        blank=True,
        help_text="ISO weekday numbers, 0 = Monday ... 6 = Sunday, e.g. [0, 1, 2, 3, 4].",
    )
    sunday_operational = models.BooleanField(default=False)
    public_holiday_operational = models.BooleanField(default=False)
    min_staff_per_day = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1)]
    )
    shift_start_time = models.TimeField(null=True, blank=True)
    shift_end_time = models.TimeField(null=True, blank=True)
    max_consecutive_working_days = models.PositiveSmallIntegerField(
        default=6, validators=[MinValueValidator(1), MaxValueValidator(7)]
    )
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["company", "client", "process"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "client", "process"],
                name="unique_operating_rule",
                nulls_distinct=False,
            ),
            models.CheckConstraint(
                condition=models.Q(min_staff_per_day__gte=1),
                name="operating_rule_min_staff_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    max_consecutive_working_days__gte=1, max_consecutive_working_days__lte=7
                ),
                name="operating_rule_max_consecutive_days",
            ),
        ]
        indexes = [
            models.Index(fields=["company", "client"], name="rule_company_client_idx"),
        ]

    def __str__(self):
        scope = self.client.name if self.client_id else "All clients"
        return f"{scope} - {self.process or 'all processes'}"

    def clean(self):
        super().clean()
        errors = {}

        if self.client_id and self.client.company_id != self.company_id:
            errors["client"] = "The client must belong to the same company."

        if not isinstance(self.operating_weekdays, list):
            errors["operating_weekdays"] = "Operating weekdays must be a list of integers 0-6."
        else:
            invalid = [
                day
                for day in self.operating_weekdays
                if not isinstance(day, int) or isinstance(day, bool) or not 0 <= day <= 6
            ]
            if invalid:
                errors["operating_weekdays"] = (
                    f"Invalid weekday values {invalid}; use integers 0 (Monday) to 6 (Sunday)."
                )
            elif len(set(self.operating_weekdays)) != len(self.operating_weekdays):
                errors["operating_weekdays"] = "Operating weekdays must not repeat."

        if (
            self.shift_start_time
            and self.shift_end_time
            and self.shift_end_time <= self.shift_start_time
        ):
            errors["shift_end_time"] = "Shift must end after it starts."

        if errors:
            raise ValidationError(errors)


class Roster(TimeStampedModel):
    """A generated monthly roster for one company.

    ``assignments`` holds the daily roster. Employee keys are Employee UUID
    strings; each entry carries a display name and per-day shifts keyed by the
    day of the month::

        {
            "1a2b3c4d-0000-0000-0000-000000000000": {
                "employee_code": "EMP-001",
                "employee_name": "Asha Rao",
                "days": {
                    "1": {
                        "client": "5f6e...",
                        "process": "voice",
                        "shift_start": "09:00",
                        "shift_end": "18:00",
                        "status": "working",
                        "is_weekly_off": false,
                        "is_public_holiday": false
                    },
                    "2": {"status": "weekly_off", "is_weekly_off": true}
                }
            }
        }

    ``metadata`` records generation details, e.g. ``{"generated_by": "...",
    "rules_applied": ["unique_operating_rule"]}``.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        ARCHIVED = "archived", "Archived"

    class Month(models.IntegerChoices):
        JANUARY = 1, "January"
        FEBRUARY = 2, "February"
        MARCH = 3, "March"
        APRIL = 4, "April"
        MAY = 5, "May"
        JUNE = 6, "June"
        JULY = 7, "July"
        AUGUST = 8, "August"
        SEPTEMBER = 9, "September"
        OCTOBER = 10, "October"
        NOVEMBER = 11, "November"
        DECEMBER = 12, "December"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="rosters")
    year = models.PositiveSmallIntegerField(validators=[MinValueValidator(2000), MaxValueValidator(2100)])
    month = models.PositiveSmallIntegerField(choices=Month)
    status = models.CharField(max_length=20, choices=Status, default=Status.DRAFT)
    generated_at = models.DateTimeField(auto_now_add=True)
    assignments = models.JSONField(
        default=dict,
        blank=True,
        help_text="Object keyed by employee UUID: {employee_code, employee_name, days: {day: shift}}.",
    )
    metadata = models.JSONField(
        default=dict, blank=True, help_text="Generation details, e.g. {generated_by, rules_applied}."
    )

    class Meta:
        ordering = ["-year", "-month", "-generated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "year", "month"], name="unique_roster_per_company_month"
            ),
        ]
        indexes = [
            models.Index(fields=["company", "status"], name="roster_company_status_idx"),
        ]

    def __str__(self):
        return f"{self.get_month_display()} {self.year} - {self.get_status_display()}"

    def clean(self):
        super().clean()
        errors = {}

        if not isinstance(self.assignments, dict):
            errors["assignments"] = "Assignments must be a JSON object keyed by employee UUID."
        else:
            for employee_id, entry in self.assignments.items():
                if not isinstance(entry, dict) or not isinstance(entry.get("days"), dict):
                    errors["assignments"] = (
                        f"assignments['{employee_id}'] must be an object with a 'days' object."
                    )
                    break

        if not isinstance(self.metadata, dict):
            errors["metadata"] = "Metadata must be a JSON object."

        if errors:
            raise ValidationError(errors)
