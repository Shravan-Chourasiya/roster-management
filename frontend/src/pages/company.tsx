import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { Client, Employee, OperatingRule, Pod } from "../types";
import {
  Banner,
  Card,
  Empty,
  Field,
  MONTHS,
  ROLES,
  STATUSES,
  Spinner,
  Stats,
  Table,
  WEEKDAY_NAMES,
  WeekdayPicker,
  formatDate,
  useLoad,
} from "../ui";

export function CompanyDashboardPage() {
  const { data, loading, error, reload } = useLoad(() => api.company.dashboard(), []);

  return (
    <>
      <div className="page-head">
        <h1>Company Dashboard</h1>
        <p>Company-wide staffing, clients and current month roster status.</p>
      </div>

      <Banner onClose={() => reload()}>{error}</Banner>
      {loading && <Spinner />}

      {data && (
        <>
          <Stats
            items={[
              { label: "Total employees", value: data.total_employees, note: `${data.active_employees} active` },
              { label: "Total clients", value: data.total_clients, note: `${data.active_clients} active` },
              { label: "Total pods", value: data.total_pods },
              { label: "Operating rules", value: data.total_rules },
            ]}
          />

          <div className="split">
            <Card title={`${data.current_month.month_name} ${data.current_month.year} roster`}>
              {data.current_month.roster ? (
                <dl className="kv">
                  <dt>Status</dt>
                  <dd>{data.current_month.roster.status}</dd>
                  <dt>Employees scheduled</dt>
                  <dd>{data.current_month.roster.employees}</dd>
                  <dt>Working days assigned</dt>
                  <dd>{data.current_month.roster.working_days}</dd>
                  <dt>Reported conflicts</dt>
                  <dd>{data.current_month.roster.conflicts}</dd>
                  <dt>Generated</dt>
                  <dd>{new Date(data.current_month.roster.generated_at).toLocaleString()}</dd>
                </dl>
              ) : (
                <>
                  <Empty>No roster exists for the current month.</Empty>
                  <Link to="/company/rosters/generate">Generate a roster</Link>
                </>
              )}
            </Card>

            <Card title="Coverage summary">
              <dl className="kv">
                <dt>Clients staffed</dt>
                <dd>{data.coverage.clients_staffed}</dd>
                <dt>Employees scheduled</dt>
                <dd>{data.coverage.employees_scheduled}</dd>
                <dt>Total working days</dt>
                <dd>{data.coverage.working_days}</dd>
              </dl>
              <p className="muted" style={{ fontSize: "0.8rem" }}>
                Coverage is derived from the current month&apos;s saved roster.
              </p>
            </Card>
          </div>

          <Card title="Company">
            <dl className="kv">
              <dt>Name</dt>
              <dd>{data.company.name}</dd>
              <dt>Contact</dt>
              <dd>{data.company.contact_email || "—"}</dd>
              <dt>Timezone</dt>
              <dd>{data.company.timezone}</dd>
            </dl>
          </Card>
        </>
      )}
    </>
  );
}

interface EmployeeFormState {
  employee_code: string;
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  role: string;
  employment_status: string;
  date_of_joining: string;
  weekly_off_day: number;
  available_from: string;
  available_to: string;
  pod: string;
  current_client: string;
  current_process: string;
}

const EMPTY_EMPLOYEE: EmployeeFormState = {
  employee_code: "",
  first_name: "",
  last_name: "",
  email: "",
  phone: "",
  role: "agent",
  employment_status: "active",
  date_of_joining: new Date().toISOString().slice(0, 10),
  weekly_off_day: 6,
  available_from: "09:00",
  available_to: "18:00",
  pod: "",
  current_client: "",
  current_process: "",
};

export function EmployeeManagementPage() {
  const employees = useLoad(() => api.employees.list(), []);
  const pods = useLoad(() => api.pods.list(), []);
  const clients = useLoad(() => api.clients.list(), []);
  const [form, setForm] = useState<EmployeeFormState>(EMPTY_EMPLOYEE);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function startEdit(employee: Employee) {
    setEditingId(employee.id);
    setError(null);
    setSuccess(null);
    setForm({
      employee_code: employee.employee_code,
      first_name: employee.first_name,
      last_name: employee.last_name,
      email: employee.email,
      phone: employee.phone,
      role: employee.role,
      employment_status: employee.employment_status,
      date_of_joining: employee.date_of_joining,
      weekly_off_day: employee.weekly_off_day,
      available_from: employee.available_from?.slice(0, 5) ?? "",
      available_to: employee.available_to?.slice(0, 5) ?? "",
      pod: employee.pod ?? "",
      current_client: employee.current_client ?? "",
      current_process: employee.current_process,
    });
  }

  function reset() {
    setEditingId(null);
    setForm(EMPTY_EMPLOYEE);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSuccess(null);
    const payload = {
      ...form,
      pod: form.pod || null,
      current_client: form.current_client || null,
      available_from: form.available_from || null,
      available_to: form.available_to || null,
    };
    try {
      if (editingId) {
        await api.employees.update(editingId, payload as Partial<Employee>);
        setSuccess("Employee updated.");
      } else {
        await api.employees.create(payload as Partial<Employee>);
        setSuccess("Employee created.");
      }
      reset();
      employees.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the employee.");
    } finally {
      setBusy(false);
    }
  }

  async function deactivate(employee: Employee) {
    if (!window.confirm(`Deactivate ${employee.full_name}? Their history and rosters are kept.`)) return;
    setError(null);
    try {
      await api.employees.remove(employee.id);
      setSuccess(`${employee.full_name} deactivated.`);
      employees.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not deactivate the employee.");
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>Employee Management</h1>
        <p>Create employees, edit their assignment, availability and pod.</p>
      </div>

      <Banner onClose={() => setError(null)}>{error ?? employees.error ?? clients.error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card title={editingId ? "Edit employee" : "Add employee"}>
        <form onSubmit={(event) => void save(event)}>
          <div className="form-grid">
            <Field label="Employee code">
              <input
                value={form.employee_code}
                onChange={(event) => setForm({ ...form, employee_code: event.target.value })}
                required
              />
            </Field>
            <Field label="First name">
              <input
                value={form.first_name}
                onChange={(event) => setForm({ ...form, first_name: event.target.value })}
                required
              />
            </Field>
            <Field label="Last name">
              <input
                value={form.last_name}
                onChange={(event) => setForm({ ...form, last_name: event.target.value })}
                required
              />
            </Field>
            <Field label="Email">
              <input
                type="email"
                value={form.email}
                onChange={(event) => setForm({ ...form, email: event.target.value })}
                required
              />
            </Field>
            <Field label="Phone">
              <input
                value={form.phone}
                onChange={(event) => setForm({ ...form, phone: event.target.value })}
              />
            </Field>
            <Field label="Role">
              <select
                value={form.role}
                onChange={(event) => setForm({ ...form, role: event.target.value })}
              >
                {ROLES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Employment status">
              <select
                value={form.employment_status}
                onChange={(event) => setForm({ ...form, employment_status: event.target.value })}
              >
                {STATUSES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Date of joining">
              <input
                type="date"
                value={form.date_of_joining}
                onChange={(event) => setForm({ ...form, date_of_joining: event.target.value })}
                required
              />
            </Field>
            <Field label="Weekly off">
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
            <Field label="Pod">
              <select
                value={form.pod}
                onChange={(event) => setForm({ ...form, pod: event.target.value })}
              >
                <option value="">No pod</option>
                {(pods.data ?? []).map((pod) => (
                  <option key={pod.id} value={pod.id}>
                    {pod.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Current client">
              <select
                value={form.current_client}
                onChange={(event) => setForm({ ...form, current_client: event.target.value })}
              >
                <option value="">Unassigned</option>
                {(clients.data ?? []).map((client) => (
                  <option key={client.id} value={client.id}>
                    {client.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Current process" hint="Process code, e.g. cs or acc.">
              <input
                value={form.current_process}
                onChange={(event) => setForm({ ...form, current_process: event.target.value })}
              />
            </Field>
          </div>
          <div className="actions">
            <button type="submit" disabled={busy}>
              {busy ? "Saving…" : editingId ? "Save employee" : "Add employee"}
            </button>
            {editingId && (
              <button type="button" className="secondary" onClick={reset}>
                Cancel
              </button>
            )}
          </div>
        </form>
      </Card>

      <Card title="Employees">
        {employees.loading && <Spinner />}
        {!employees.loading && (employees.data ?? []).length === 0 && (
          <Empty>No employees yet. Add the first one above.</Empty>
        )}
        {(employees.data ?? []).length > 0 && (
          <Table head={["Code", "Name", "Role", "Status", "Pod", "Client / process", "Weekly off", ""]}>
            {(employees.data ?? []).map((employee) => (
              <tr key={employee.id}>
                <td>{employee.employee_code}</td>
                <td>{employee.full_name}</td>
                <td>{employee.role_display}</td>
                <td>{employee.employment_status_display}</td>
                <td>{employee.pod_name ?? "—"}</td>
                <td>
                  {employee.current_client_name ?? "—"}
                  {employee.current_process ? ` / ${employee.current_process}` : ""}
                </td>
                <td>{employee.weekly_off_day_name}</td>
                <td>
                  <div className="row-actions">
                    <button type="button" className="secondary" onClick={() => startEdit(employee)}>
                      Edit
                    </button>
                    <button type="button" className="danger" onClick={() => void deactivate(employee)}>
                      Deactivate
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}

interface ClientFormState {
  name: string;
  client_code: string;
  industry: string;
  description: string;
  is_active: boolean;
}

const EMPTY_CLIENT: ClientFormState = {
  name: "",
  client_code: "",
  industry: "",
  description: "",
  is_active: true,
};

export function ClientManagementPage() {
  const clients = useLoad(() => api.clients.list(), []);
  const [form, setForm] = useState<ClientFormState>(EMPTY_CLIENT);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function startEdit(client: Client) {
    setEditingId(client.id);
    setError(null);
    setSuccess(null);
    setForm({
      name: client.name,
      client_code: client.client_code,
      industry: client.industry,
      description: client.description,
      is_active: client.is_active,
    });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      if (editingId) {
        await api.clients.update(editingId, form);
        setSuccess("Client updated.");
      } else {
        await api.clients.create(form as Partial<Client>);
        setSuccess("Client created. Add its processes next.");
      }
      setForm(EMPTY_CLIENT);
      setEditingId(null);
      clients.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the client.");
    } finally {
      setBusy(false);
    }
  }

  async function deactivate(client: Client) {
    if (!window.confirm(`Deactivate ${client.name}?`)) return;
    try {
      await api.clients.remove(client.id);
      setSuccess(`${client.name} deactivated.`);
      clients.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not deactivate the client.");
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>Client Management</h1>
        <p>Add clients, maintain their details and manage processes and holidays.</p>
      </div>

      <Banner onClose={() => setError(null)}>{error ?? clients.error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card title={editingId ? "Edit client" : "Add client"}>
        <form onSubmit={(event) => void save(event)}>
          <div className="form-grid">
            <Field label="Name">
              <input
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
                required
              />
            </Field>
            <Field label="Client code">
              <input
                value={form.client_code}
                onChange={(event) => setForm({ ...form, client_code: event.target.value })}
                required
              />
            </Field>
            <Field label="Industry">
              <input
                value={form.industry}
                onChange={(event) => setForm({ ...form, industry: event.target.value })}
              />
            </Field>
            <Field label="Active">
              <select
                value={form.is_active ? "true" : "false"}
                onChange={(event) => setForm({ ...form, is_active: event.target.value === "true" })}
              >
                <option value="true">Active</option>
                <option value="false">Inactive</option>
              </select>
            </Field>
          </div>
          <div style={{ height: "0.7rem" }} />
          <Field label="Description">
            <textarea
              value={form.description}
              onChange={(event) => setForm({ ...form, description: event.target.value })}
            />
          </Field>
          <div className="actions">
            <button type="submit" disabled={busy}>
              {busy ? "Saving…" : editingId ? "Save client" : "Add client"}
            </button>
            {editingId && (
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setEditingId(null);
                  setForm(EMPTY_CLIENT);
                }}
              >
                Cancel
              </button>
            )}
          </div>
        </form>
      </Card>

      <Card title="Clients">
        {clients.loading && <Spinner />}
        {!clients.loading && (clients.data ?? []).length === 0 && <Empty>No clients yet.</Empty>}
        {(clients.data ?? []).length > 0 && (
          <Table head={["Code", "Name", "Industry", "Processes", "Status", ""]}>
            {(clients.data ?? []).map((client) => (
              <tr key={client.id}>
                <td>{client.client_code}</td>
                <td>{client.name}</td>
                <td>{client.industry || "—"}</td>
                <td>{client.processes.length}</td>
                <td>{client.is_active ? "Active" : "Inactive"}</td>
                <td>
                  <div className="row-actions">
                    <button type="button" className="secondary" onClick={() => startEdit(client)}>
                      Edit
                    </button>
                    <Link to={`/client/processes?client=${client.id}`}>Processes</Link>
                    <Link to={`/client/holidays?client=${client.id}`}>Holidays</Link>
                    <button type="button" className="danger" onClick={() => void deactivate(client)}>
                      Deactivate
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}

export function PodManagementPage() {
  const pods = useLoad(() => api.pods.list(), []);
  const employees = useLoad(() => api.employees.list(), []);
  const [form, setForm] = useState({ name: "", description: "", lead: "" });
  const [editingId, setEditingId] = useState<string | null>(null);
  const [selectedPodId, setSelectedPodId] = useState("");
  const [memberIds, setMemberIds] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!selectedPodId) {
      setMemberIds([]);
      return;
    }
    setMemberIds(
      (employees.data ?? []).filter((employee) => employee.pod === selectedPodId).map((e) => e.id),
    );
  }, [selectedPodId, employees.data]);

  function startEdit(pod: Pod) {
    setEditingId(pod.id);
    setForm({ name: pod.name, description: pod.description, lead: pod.lead ?? "" });
    setSelectedPodId(pod.id);
    setError(null);
    setSuccess(null);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const payload = { ...form, lead: form.lead || null };
      if (editingId) {
        await api.pods.update(editingId, payload);
        setSuccess("Pod updated.");
      } else {
        const created = await api.pods.create(payload);
        setSelectedPodId(created.id);
        setSuccess("Pod created. Choose its members below.");
      }
      setForm({ name: "", description: "", lead: "" });
      setEditingId(null);
      pods.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the pod.");
    } finally {
      setBusy(false);
    }
  }

  async function saveMembers() {
    if (!selectedPodId) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await api.pods.setMembers(selectedPodId, memberIds);
      setSuccess("Pod members updated.");
      pods.reload();
      employees.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update pod members.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(pod: Pod) {
    if (!window.confirm(`Delete pod ${pod.name}? Members become unassigned.`)) return;
    try {
      await api.pods.remove(pod.id);
      setSuccess("Pod deleted.");
      if (selectedPodId === pod.id) setSelectedPodId("");
      pods.reload();
      employees.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not delete the pod.");
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>Pod Management</h1>
        <p>Group employees under a pod lead and keep membership up to date.</p>
      </div>

      <Banner onClose={() => setError(null)}>{error ?? pods.error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card title={editingId ? "Edit pod" : "Create pod"}>
        <form onSubmit={(event) => void save(event)}>
          <div className="form-grid">
            <Field label="Name">
              <input
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
                required
              />
            </Field>
            <Field label="Pod lead">
              <select
                value={form.lead}
                onChange={(event) => setForm({ ...form, lead: event.target.value })}
              >
                <option value="">No lead</option>
                {(employees.data ?? []).map((employee) => (
                  <option key={employee.id} value={employee.id}>
                    {employee.full_name} ({employee.employee_code})
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Description">
              <input
                value={form.description}
                onChange={(event) => setForm({ ...form, description: event.target.value })}
              />
            </Field>
          </div>
          <div className="actions">
            <button type="submit" disabled={busy}>
              {busy ? "Saving…" : editingId ? "Save pod" : "Create pod"}
            </button>
            {editingId && (
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setEditingId(null);
                  setForm({ name: "", description: "", lead: "" });
                }}
              >
                Cancel
              </button>
            )}
          </div>
        </form>
      </Card>

      <Card title="Pods">
        {pods.loading && <Spinner />}
        {!pods.loading && (pods.data ?? []).length === 0 && <Empty>No pods yet.</Empty>}
        {(pods.data ?? []).length > 0 && (
          <Table head={["Name", "Lead", "Members", ""]}>
            {(pods.data ?? []).map((pod) => (
              <tr key={pod.id}>
                <td>{pod.name}</td>
                <td>{pod.lead_name ?? "—"}</td>
                <td>{pod.member_count}</td>
                <td>
                  <div className="row-actions">
                    <button type="button" className="secondary" onClick={() => startEdit(pod)}>
                      Edit
                    </button>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => setSelectedPodId(pod.id)}
                    >
                      Members
                    </button>
                    <button type="button" className="danger" onClick={() => void remove(pod)}>
                      Delete
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      {selectedPodId && (
        <Card title="Pod members">
          {(employees.data ?? []).length === 0 ? (
            <Empty>No employees available.</Empty>
          ) : (
            <div className="form-grid">
              {(employees.data ?? []).map((employee) => (
                <label key={employee.id} className="weekday">
                  <input
                    type="checkbox"
                    checked={memberIds.includes(employee.id)}
                    onChange={(event) =>
                      setMemberIds(
                        event.target.checked
                          ? [...memberIds, employee.id]
                          : memberIds.filter((id) => id !== employee.id),
                      )
                    }
                  />
                  {employee.full_name} ({employee.employee_code})
                </label>
              ))}
            </div>
          )}
          <div className="actions">
            <button type="button" onClick={() => void saveMembers()} disabled={busy}>
              Save members
            </button>
          </div>
          <p className="muted" style={{ fontSize: "0.8rem" }}>
            Saving replaces the pod&apos;s membership with the checked employees.
          </p>
        </Card>
      )}
    </>
  );
}

interface RuleFormState {
  client: string;
  process: string;
  operating_weekdays: number[];
  sunday_operational: boolean;
  public_holiday_operational: boolean;
  min_staff_per_day: number;
  shift_start_time: string;
  shift_end_time: string;
  max_consecutive_working_days: number;
  notes: string;
  is_active: boolean;
}

const EMPTY_RULE: RuleFormState = {
  client: "",
  process: "",
  operating_weekdays: [0, 1, 2, 3, 4],
  sunday_operational: false,
  public_holiday_operational: false,
  min_staff_per_day: 1,
  shift_start_time: "09:00",
  shift_end_time: "18:00",
  max_consecutive_working_days: 6,
  notes: "",
  is_active: true,
};

export function RuleManagementPage() {
  const rules = useLoad(() => api.rules.list(), []);
  const clients = useLoad(() => api.clients.list(), []);
  const [form, setForm] = useState<RuleFormState>(EMPTY_RULE);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function startEdit(rule: OperatingRule) {
    setEditingId(rule.id);
    setError(null);
    setSuccess(null);
    setForm({
      client: rule.client ?? "",
      process: rule.process,
      operating_weekdays: rule.operating_weekdays,
      sunday_operational: rule.sunday_operational,
      public_holiday_operational: rule.public_holiday_operational,
      min_staff_per_day: rule.min_staff_per_day,
      shift_start_time: rule.shift_start_time?.slice(0, 5) ?? "",
      shift_end_time: rule.shift_end_time?.slice(0, 5) ?? "",
      max_consecutive_working_days: rule.max_consecutive_working_days,
      notes: rule.notes,
      is_active: rule.is_active,
    });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSuccess(null);
    const payload = {
      ...form,
      client: form.client || null,
      shift_start_time: form.shift_start_time || null,
      shift_end_time: form.shift_end_time || null,
    };
    try {
      if (editingId) {
        await api.rules.update(editingId, payload as Partial<OperatingRule>);
        setSuccess("Operating rule updated.");
      } else {
        await api.rules.create(payload as Partial<OperatingRule>);
        setSuccess("Operating rule created.");
      }
      setForm(EMPTY_RULE);
      setEditingId(null);
      rules.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the rule.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(rule: OperatingRule) {
    if (!window.confirm("Delete this operating rule?")) return;
    try {
      await api.rules.remove(rule.id);
      setSuccess("Operating rule deleted.");
      rules.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not delete the rule.");
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>Operating Rules</h1>
        <p>Control operating days, staffing minimums and shift windows used by scheduling.</p>
      </div>

      <Banner onClose={() => setError(null)}>{error ?? rules.error ?? clients.error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card title={editingId ? "Edit rule" : "Create rule"}>
        <form onSubmit={(event) => void save(event)}>
          <div className="form-grid">
            <Field label="Client" hint="Leave empty for a company-wide rule.">
              <select
                value={form.client}
                onChange={(event) => setForm({ ...form, client: event.target.value })}
              >
                <option value="">All clients</option>
                {(clients.data ?? []).map((client) => (
                  <option key={client.id} value={client.id}>
                    {client.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Process" hint="Process code; leave empty for every process.">
              <input
                value={form.process}
                onChange={(event) => setForm({ ...form, process: event.target.value })}
              />
            </Field>
            <Field label="Minimum staff per day">
              <input
                type="number"
                min={1}
                value={form.min_staff_per_day}
                onChange={(event) =>
                  setForm({ ...form, min_staff_per_day: Number(event.target.value) })
                }
              />
            </Field>
            <Field label="Shift start">
              <input
                type="time"
                value={form.shift_start_time}
                onChange={(event) => setForm({ ...form, shift_start_time: event.target.value })}
              />
            </Field>
            <Field label="Shift end">
              <input
                type="time"
                value={form.shift_end_time}
                onChange={(event) => setForm({ ...form, shift_end_time: event.target.value })}
              />
            </Field>
            <Field label="Max consecutive days">
              <input
                type="number"
                min={1}
                max={7}
                value={form.max_consecutive_working_days}
                onChange={(event) =>
                  setForm({ ...form, max_consecutive_working_days: Number(event.target.value) })
                }
              />
            </Field>
            <Field label="Sunday operational">
              <select
                value={form.sunday_operational ? "true" : "false"}
                onChange={(event) =>
                  setForm({ ...form, sunday_operational: event.target.value === "true" })
                }
              >
                <option value="false">No</option>
                <option value="true">Yes</option>
              </select>
            </Field>
            <Field label="Public holidays operational">
              <select
                value={form.public_holiday_operational ? "true" : "false"}
                onChange={(event) =>
                  setForm({ ...form, public_holiday_operational: event.target.value === "true" })
                }
              >
                <option value="false">No</option>
                <option value="true">Yes</option>
              </select>
            </Field>
            <Field label="Active">
              <select
                value={form.is_active ? "true" : "false"}
                onChange={(event) => setForm({ ...form, is_active: event.target.value === "true" })}
              >
                <option value="true">Active</option>
                <option value="false">Inactive</option>
              </select>
            </Field>
            <Field label="Notes">
              <input
                value={form.notes}
                onChange={(event) => setForm({ ...form, notes: event.target.value })}
              />
            </Field>
          </div>
          <div style={{ height: "0.7rem" }} />
          <Field label="Operating weekdays">
            <WeekdayPicker
              value={form.operating_weekdays}
              onChange={(days) => setForm({ ...form, operating_weekdays: days })}
            />
          </Field>
          <div className="actions">
            <button type="submit" disabled={busy}>
              {busy ? "Saving…" : editingId ? "Save rule" : "Create rule"}
            </button>
            {editingId && (
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setEditingId(null);
                  setForm(EMPTY_RULE);
                }}
              >
                Cancel
              </button>
            )}
          </div>
        </form>
      </Card>

      <Card title="Rules">
        {rules.loading && <Spinner />}
        {!rules.loading && (rules.data ?? []).length === 0 && <Empty>No operating rules yet.</Empty>}
        {(rules.data ?? []).length > 0 && (
          <Table head={["Client", "Process", "Days", "Min staff", "Shift", "Flags", ""]}>
            {(rules.data ?? []).map((rule) => (
              <tr key={rule.id}>
                <td>{rule.client_name ?? "All clients"}</td>
                <td>{rule.process || "All processes"}</td>
                <td>{rule.operating_weekdays.map((day) => WEEKDAY_NAMES[day]).join(", ")}</td>
                <td>{rule.min_staff_per_day}</td>
                <td>
                  {rule.shift_start_time && rule.shift_end_time
                    ? `${rule.shift_start_time.slice(0, 5)} – ${rule.shift_end_time.slice(0, 5)}`
                    : "—"}
                </td>
                <td>
                  {rule.sunday_operational ? "Sun " : ""}
                  {rule.public_holiday_operational ? "Holidays " : ""}
                  {rule.is_active ? "" : "(inactive)"}
                </td>
                <td>
                  <div className="row-actions">
                    <button type="button" className="secondary" onClick={() => startEdit(rule)}>
                      Edit
                    </button>
                    <button type="button" className="danger" onClick={() => void remove(rule)}>
                      Delete
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}

export function monthLabel(month: number): string {
  return MONTHS[month - 1];
}

export function joinedLabel(employee: Employee): string {
  return formatDate(employee.date_of_joining);
}
