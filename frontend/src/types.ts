/** Shared API types mirroring the Django REST responses. */

export interface Company {
  id: string;
  name: string;
  description: string;
  contact_email: string;
  contact_phone: string;
  address: string;
  timezone: string;
  is_active: boolean;
}

export interface Employee {
  id: string;
  employee_code: string;
  first_name: string;
  last_name: string;
  full_name: string;
  email: string;
  phone: string;
  role: string;
  role_display: string;
  employment_status: string;
  employment_status_display: string;
  date_of_joining: string;
  weekly_off_day: number;
  weekly_off_day_name: string;
  available_from: string | null;
  available_to: string | null;
  pod: string | null;
  pod_name: string | null;
  current_client: string | null;
  current_client_name: string | null;
  current_process: string;
  assignment_started_on: string | null;
}

export interface Availability {
  weekly_off_day: number;
  weekly_off_day_name: string;
  available_from: string | null;
  available_to: string | null;
}

export interface ProcessConfig {
  code: string;
  name: string;
  required_employees?: number;
  operating_days?: number[];
  headcount?: number;
  shift?: string;
  is_primary?: boolean;
}

export interface Holiday {
  date: string;
  name: string;
  is_optional?: boolean;
}

export interface StaffingRequirements {
  min_staff_per_day?: number | null;
  min_staff_per_process?: Record<string, number>;
  recommended_headcount?: number | null;
  supervisor_ratio?: number;
}

export interface Client {
  id: string;
  name: string;
  client_code: string;
  description: string;
  industry: string;
  processes: ProcessConfig[];
  public_holidays: Holiday[];
  staffing_requirements: StaffingRequirements;
  is_active: boolean;
  company_name: string;
  process_codes: string[];
}

export interface Pod {
  id: string;
  name: string;
  description: string;
  lead: string | null;
  lead_name: string | null;
  member_count: number;
}

export interface OperatingRule {
  id: string;
  client: string | null;
  client_name: string | null;
  process: string;
  operating_weekdays: number[];
  sunday_operational: boolean;
  public_holiday_operational: boolean;
  min_staff_per_day: number;
  shift_start_time: string | null;
  shift_end_time: string | null;
  max_consecutive_working_days: number;
  notes: string;
  is_active: boolean;
}

export type AssignmentStatus = "working" | "weekly_off";

export interface DayAssignment {
  client?: string;
  client_name?: string;
  process?: string;
  shift_start?: string | null;
  shift_end?: string | null;
  status: AssignmentStatus;
  is_weekly_off?: boolean;
  is_public_holiday?: boolean;
}

export interface RosterEntry {
  employee_code: string;
  employee_name: string;
  days: Record<string, DayAssignment>;
}

/** Alpha 2 structured conflict document.

This is the shape the roster algorithm, the API and the website agree on. The
public fields are the same shape the employee and client pages render; the
recipient routing metadata is present for the company/pod-lead pages and for
status resolution, but is stripped from client-facing responses.
*/
export interface Conflict {
  conflict_id: string;
  conflict_type: ConflictType;
  severity: Severity;
  date: string | null;
  company_id: string;
  client_id: string | null;
  client_name: string | null;
  process: string | null;
  pod_ids: string[];
  affected_employee_ids: string[];
  required_count: number;
  allocated_count: number;
  missing_count: number;
  description: string;
  client_description: string;
  suggested_action: string;
  status: "open" | "resolved";
  recipients: ConflictRecipients;
  // Alpha 1 compatibility keys the existing roster UI still reads.
  required: number;
  allocated: number;
  missing: number;
  reason: string;
}

export type ConflictType =
  | "staffing_shortage"
  | "employee_unavailability"
  | "eligibility_issue"
  | "assignment_conflict"
  | "operating_calendar"
  | "invalid_data";

export type Severity = "critical" | "high" | "medium" | "low";

export interface ConflictRecipients {
  company: { company_id: string; visible: boolean };
  pod_leads: PodLeadRecipient[];
  client: { client_id: string | null; client_name: string | null; visible: boolean };
}

export interface PodLeadRecipient {
  pod_id: string;
  pod_name: string | null;
  pod_lead_id: string;
  pod_lead_name: string | null;
}

export interface ConflictScope {
  company_id: string;
  company_name: string;
  pod_leads: PodLeadRecipient[];
  client: {
    client_id: string | null;
    client_name: string | null;
    visible: boolean;
  };
}

export interface GenerateSummary {
  employees_considered: number;
  employees_scheduled: number;
  employees_idle: string[];
  requirement_slots: number;
  filled_positions: number;
  unfilled_positions: number;
  conflicts: number;
}

export interface RosterPeriod {
  month: number;
  year: number;
  month_name: string;
  start_date: string;
  end_date: string;
  days_in_month: number;
  first_weekday: { index: number; name: string };
}

export interface Roster {
  id: string;
  year: number;
  month: number;
  month_name: string;
  status: "draft" | "published" | "archived";
  generated_at: string;
  assignments: Record<string, RosterEntry>;
  metadata: {
    conflicts?: Conflict[];
    summary?: GenerateSummary;
    algorithm_version?: string;
    [key: string]: unknown;
  };
}

export interface RosterSummaryRow {
  id: string;
  year: number;
  month: number;
  month_name: string;
  status: string;
  employees: number;
  working_days: number;
  conflicts: number;
  generated_at: string;
  working_days_for_client?: number;
}

export interface GeneratePreview {
  algorithm_version: string;
  missing_input_fields: string[];
  period: RosterPeriod;
  summary: GenerateSummary;
  conflicts: Conflict[];
  assignments: Record<string, RosterEntry>;
  existing_roster_id: string | null;
}

export interface Me {
  user: { email: string; is_staff: boolean };
  employee: Employee;
  company: Company;
  can_manage: boolean;
}

export interface CompanyDashboard {
  company: Company;
  total_employees: number;
  active_employees: number;
  total_clients: number;
  active_clients: number;
  total_pods: number;
  total_rules: number;
  current_month: {
    year: number;
    month: number;
    month_name: string;
    roster: RosterSummaryRow | null;
  };
  coverage: {
    clients_staffed: number;
    employees_scheduled: number;
    working_days: number;
  };
}

export interface ClientDashboard {
  client: Client & { company: { id: string; name: string } };
  assigned_employees: number;
  upcoming_operational_dates: string[];
  current_month: {
    year: number;
    month: number;
    month_name: string;
    roster: RosterSummaryRow | null;
  };
}

export interface ClientRosterRow {
  date: string;
  day: number;
  employee_id: string;
  employee_code: string;
  employee_name: string;
  process: string;
  shift_start: string | null;
  shift_end: string | null;
  is_public_holiday: boolean;
}

export interface ClientRosterResponse {
  roster: RosterSummaryRow | null;
  month: number;
  year: number;
  rows: ClientRosterRow[];
  daily: { date: string; staff: number }[];
}

export interface MyRosterResponse {
  employee_id: string;
  rosters: {
    id: string;
    year: number;
    month: number;
    month_name: string;
    status: string;
    entry: RosterEntry | null;
  }[];
}

export interface ConflictsResponse {
  roster_id: string | null;
  year: number;
  month: number;
  month_name: string;
  status: string | null;
  conflicts: Conflict[];
  recipient_summary: {
    company_conflict_count: number;
    pod_lead_conflict_count: number;
    client_conflict_count: number;
  };
}

export interface ConflictStatusResponse {
  conflict_id: string;
  status: "open" | "resolved";
  revalidated: boolean;
  conflicts: Conflict[];
}
