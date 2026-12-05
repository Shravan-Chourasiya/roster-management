import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import type { DayAssignment, Employee, MyRosterResponse, RosterEntry } from "../types";
import {
  Banner,
  Card,
  Empty,
  Field,
  MONTHS,
  Spinner,
  Stats,
  Table,
  WEEKDAY_NAMES,
  formatDate,
  useLoad,
} from "../ui";

function daysInMonth(year: number, month: number): number {
  return new Date(year, month, 0).getDate();
}

function nextStatusDay(entry: RosterEntry | null, fromDay: number, days: number, status: string) {
  if (!entry) return null;
  for (let day = fromDay; day <= days; day += 1) {
    if (entry.days[String(day)]?.status === status) return day;
  }
  return null;
}

export function EmployeeDashboardPage() {
  const { me } = useAuth();
  const employee = me.employee;
  const now = new Date();
  const month = now.getMonth() + 1;
  const year = now.getFullYear();
  const { data, error, loading } = useLoad(() => api.myRoster(month, year), [month, year]);

  const entry = data?.rosters[0]?.entry ?? null;
  const total = daysInMonth(year, month);
  const workingDays = entry
    ? Object.values(entry.days).filter((day) => day.status === "working").length
    : 0;
  const offDays = entry
    ? Object.values(entry.days).filter((day) => day.status === "weekly_off").length
    : 0;
  const nextWorking = nextStatusDay(entry, now.getDate(), total, "working");
  const nextOff = nextStatusDay(entry, now.getDate(), total, "weekly_off");

  const upcoming: { day: number; assignment: DayAssignment | null }[] = [];
  for (let day = now.getDate(); day <= total && upcoming.length < 7; day += 1) {
    upcoming.push({ day, assignment: entry?.days[String(day)] ?? null });
  }

  return (
    <>
      <div className="page-head">
        <h1>Hello, {employee.first_name}</h1>
        <p>Your current assignment, pod and roster summary.</p>
      </div>

      {error && <Banner>{error}</Banner>}
      {loading && <Spinner />}

      <div className="split">
        <Card title="Employee information">
          <dl className="kv">
            <dt>Employee code</dt>
            <dd>{employee.employee_code}</dd>
            <dt>Role</dt>
            <dd>{employee.role_display}</dd>
            <dt>Status</dt>
            <dd>{employee.employment_status_display}</dd>
            <dt>Email</dt>
            <dd>{employee.email}</dd>
            <dt>Phone</dt>
            <dd>{employee.phone || "—"}</dd>
            <dt>Joined</dt>
            <dd>{formatDate(employee.date_of_joining)}</dd>
            <dt>Weekly off</dt>
            <dd>{WEEKDAY_NAMES[employee.weekly_off_day]}</dd>
            <dt>Availability</dt>
            <dd>
              {employee.available_from && employee.available_to
                ? `${employee.available_from.slice(0, 5)} – ${employee.available_to.slice(0, 5)}`
                : "Not set"}
            </dd>
          </dl>
        </Card>

        <Card title="Current assignment & pod">
          <dl className="kv">
            <dt>Client</dt>
            <dd>{employee.current_client_name ?? "Unassigned"}</dd>
            <dt>Process</dt>
            <dd>{employee.current_process || "—"}</dd>
            <dt>Assignment since</dt>
            <dd>
              {employee.assignment_started_on ? formatDate(employee.assignment_started_on) : "—"}
            </dd>
            <dt>Pod</dt>
            <dd>{employee.pod_name ?? "No pod"}</dd>
            <dt>Company</dt>
            <dd>{me.company.name}</dd>
          </dl>
        </Card>
      </div>

      <Card title={`Roster summary — ${MONTHS[month - 1]} ${year}`}>
        <Stats
          items={[
            { label: "Working days", value: workingDays },
            { label: "Weekly offs", value: offDays },
            { label: "Next working day", value: nextWorking ? formatDate(`${year}-${String(month).padStart(2, "0")}-${String(nextWorking).padStart(2, "0")}`) : "—" },
            { label: "Next off day", value: nextOff ? formatDate(`${year}-${String(month).padStart(2, "0")}-${String(nextOff).padStart(2, "0")}`) : "—" },
          ]}
        />
        {!entry && !loading && <Empty>No roster has been published for this month yet.</Empty>}
      </Card>

      <Card title="Upcoming days">
        <Table head={["Date", "Status", "Client", "Process", "Shift"]}>
          {upcoming.map(({ day, assignment }) => {
            const iso = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
            return (
              <tr key={day}>
                <td>{formatDate(iso)}</td>
                <td>
                  {assignment ? (
                    <span className={`badge ${assignment.status}`}>
                      {assignment.status === "working" ? "Working" : "Off"}
                    </span>
                  ) : (
                    <span className="muted">Not scheduled</span>
                  )}
                </td>
                <td>{assignment?.client_name ?? "—"}</td>
                <td>{assignment?.process ?? "—"}</td>
                <td>
                  {assignment?.shift_start && assignment?.shift_end
                    ? `${assignment.shift_start.slice(0, 5)} – ${assignment.shift_end.slice(0, 5)}`
                    : "—"}
                </td>
              </tr>
            );
          })}
        </Table>
      </Card>
    </>
  );
}

export function EmployeeProfilePage() {
  const { me, refresh } = useAuth();
  const [form, setForm] = useState<Partial<Employee>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const { data, loading, error: loadError } = useLoad(() => api.myProfile(), []);

  useEffect(() => {
    if (data) {
      setForm({ first_name: data.first_name, last_name: data.last_name, phone: data.phone });
    }
  }, [data]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await api.updateMyProfile(form);
      await refresh();
      setSuccess("Profile updated.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the profile.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>My Profile</h1>
        <p>You can update your name and phone number. Employment details are managed by your company.</p>
      </div>

      <Banner onClose={() => setError(null)}>{error ?? loadError}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <div className="split">
        <Card title="Employment details">
          <dl className="kv">
            <dt>Employee code</dt>
            <dd>{me.employee.employee_code}</dd>
            <dt>Email</dt>
            <dd>{me.employee.email}</dd>
            <dt>Role</dt>
            <dd>{me.employee.role_display}</dd>
            <dt>Status</dt>
            <dd>{me.employee.employment_status_display}</dd>
            <dt>Joining date</dt>
            <dd>{formatDate(me.employee.date_of_joining)}</dd>
            <dt>Pod</dt>
            <dd>{me.employee.pod_name ?? "—"}</dd>
          </dl>
        </Card>

        <Card title="Editable details">
          {loading ? (
            <Spinner />
          ) : (
            <form onSubmit={(event) => void save(event)}>
              <div className="form-grid">
                <Field label="First name">
                  <input
                    value={form.first_name ?? ""}
                    onChange={(event) => setForm({ ...form, first_name: event.target.value })}
                    required
                  />
                </Field>
                <Field label="Last name">
                  <input
                    value={form.last_name ?? ""}
                    onChange={(event) => setForm({ ...form, last_name: event.target.value })}
                    required
                  />
                </Field>
                <Field label="Phone">
                  <input
                    value={form.phone ?? ""}
                    onChange={(event) => setForm({ ...form, phone: event.target.value })}
                  />
                </Field>
              </div>
              <div className="actions">
                <button type="submit" disabled={saving}>
                  {saving ? "Saving…" : "Save changes"}
                </button>
              </div>
            </form>
          )}
        </Card>
      </div>
    </>
  );
}

export function EmployeeAvailabilityPage() {
  const [form, setForm] = useState<{ weekly_off_day: number; available_from: string; available_to: string }>({
    weekly_off_day: 6,
    available_from: "",
    available_to: "",
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const { data, loading } = useLoad(() => api.myAvailability(), []);

  useEffect(() => {
    if (data) {
      setForm({
        weekly_off_day: data.weekly_off_day,
        available_from: data.available_from?.slice(0, 5) ?? "",
        available_to: data.available_to?.slice(0, 5) ?? "",
      });
    }
  }, [data]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSuccess(null);
    if (form.available_from && form.available_to && form.available_to <= form.available_from) {
      setError("Availability must end after it starts.");
      return;
    }
    setSaving(true);
    try {
      await api.updateMyAvailability({
        weekly_off_day: form.weekly_off_day,
        available_from: form.available_from || null,
        available_to: form.available_to || null,
      });
      setSuccess("Availability updated.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save availability.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>My Availability</h1>
        <p>Set your weekly off day and the hours you can be scheduled.</p>
      </div>

      <Banner onClose={() => setError(null)}>{error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card title="Availability">
        {loading ? (
          <Spinner />
        ) : (
          <form onSubmit={(event) => void save(event)}>
            <div className="form-grid">
              <Field label="Weekly off day">
                <select
                  value={form.weekly_off_day}
                  onChange={(event) => setForm({ ...form, weekly_off_day: Number(event.target.value) })}
                >
                  {WEEKDAY_NAMES.map((name, index) => (
                    <option key={name} value={index}>
                      {name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Available from">
                <input
                  type="time"
                  value={form.available_from}
                  onChange={(event) => setForm({ ...form, available_from: event.target.value })}
                />
              </Field>
              <Field label="Available to">
                <input
                  type="time"
                  value={form.available_to}
                  onChange={(event) => setForm({ ...form, available_to: event.target.value })}
                />
              </Field>
            </div>
            <div className="actions">
              <button type="submit" disabled={saving}>
                {saving ? "Saving…" : "Save availability"}
              </button>
            </div>
          </form>
        )}
      </Card>
    </>
  );
}

export function EmployeeRosterPage() {
  const now = new Date();
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [year, setYear] = useState(now.getFullYear());
  const [clients, setClients] = useState<Record<string, string>>({});
  const { data, loading, error } = useLoad<MyRosterResponse>(
    () => api.myRoster(month, year),
    [month, year],
  );

  useEffect(() => {
    api
      .clients
      .list()
      .then((list) => setClients(Object.fromEntries(list.map((client) => [client.id, client.name]))))
      .catch(() => undefined);
  }, []);

  const entry = data?.rosters[0]?.entry ?? null;
  const total = daysInMonth(year, month);
  const rows = Array.from({ length: total }, (_, index) => index + 1);

  return (
    <>
      <div className="page-head">
        <h1>My Roster</h1>
        <p>Your monthly schedule with working days and off days.</p>
      </div>

      <Card
        title="Month"
        actions={
          <>
            <select value={month} onChange={(event) => setMonth(Number(event.target.value))}>
              {MONTHS.map((name, index) => (
                <option key={name} value={index + 1}>
                  {name}
                </option>
              ))}
            </select>
            <select value={year} onChange={(event) => setYear(Number(event.target.value))}>
              {[year - 1, year, year + 1].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </>
        }
      >
        {error && <Banner>{error}</Banner>}
        {loading && <Spinner />}
        {!loading && !entry && <Empty>No roster is available for {MONTHS[month - 1]} {year}.</Empty>}
        {entry && (
          <Table head={["Date", "Status", "Client", "Process", "Shift"]}>
            {rows.map((day) => {
              const iso = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
              const assignment = entry.days[String(day)];
              return (
                <tr key={day}>
                  <td>{formatDate(iso)}</td>
                  <td>
                    {assignment ? (
                      <span className={`badge ${assignment.status}`}>
                        {assignment.status === "working" ? "Working" : "Weekly off"}
                      </span>
                    ) : (
                      <span className="muted">Not scheduled</span>
                    )}
                  </td>
                  <td>
                    {assignment?.client_name ??
                      (assignment?.client ? clients[assignment.client] ?? "—" : "—")}
                  </td>
                  <td>{assignment?.process ?? "—"}</td>
                  <td>
                    {assignment?.shift_start && assignment?.shift_end
                      ? `${assignment.shift_start.slice(0, 5)} – ${assignment.shift_end.slice(0, 5)}`
                      : "—"}
                  </td>
                </tr>
              );
            })}
          </Table>
        )}
      </Card>
    </>
  );
}
