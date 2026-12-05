import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import type { Client, ClientDashboard, Holiday, ProcessConfig } from "../types";
import {
  Banner,
  Card,
  Empty,
  Field,
  MONTHS,
  Spinner,
  Stats,
  Table,
  WEEKDAYS,
  WeekdayPicker,
  formatDate,
  useLoad,
} from "../ui";

function useClientSelection() {
  const { me } = useAuth();
  const [params, setParams] = useSearchParams();
  const { data: clients, loading, error, reload } = useLoad(() => api.clients.list(), []);
  const selectedId = params.get("client") ?? clients?.[0]?.id ?? "";
  const client = clients?.find((item) => item.id === selectedId) ?? null;

  function select(id: string) {
    const next = new URLSearchParams(params);
    next.set("client", id);
    setParams(next, { replace: true });
  }

  return {
    me,
    clients: clients ?? [],
    client,
    selectedId,
    select,
    loading,
    error,
    reload,
  };
}

function ClientPicker({
  clients,
  selectedId,
  onSelect,
}: {
  clients: Client[];
  selectedId: string;
  onSelect: (id: string) => void;
}) {
  return (
    <Field label="Selected client">
      <select value={selectedId} onChange={(event) => onSelect(event.target.value)}>
        {clients.map((client) => (
          <option key={client.id} value={client.id}>
            {client.name} ({client.client_code})
          </option>
        ))}
      </select>
    </Field>
  );
}

export function ClientDashboardPage() {
  const selection = useClientSelection();
  const { data, loading, error } = useLoad<ClientDashboard | null>(
    () => (selection.selectedId ? api.clients.dashboard(selection.selectedId) : Promise.resolve(null)),
    [selection.selectedId],
  );

  if (!selection.loading && selection.clients.length === 0) {
    return <Empty>No clients are configured for your company yet.</Empty>;
  }

  return (
    <>
      <div className="page-head">
        <h1>Client Dashboard</h1>
        <p>Operational overview for one of your company&apos;s clients.</p>
      </div>

      <Banner>{selection.error ?? error}</Banner>

      <Card>
        <ClientPicker
          clients={selection.clients}
          selectedId={selection.selectedId}
          onSelect={selection.select}
        />
      </Card>

      {loading && <Spinner />}

      {data && (
        <>
          <Card title={data.client.name}>
            <dl className="kv">
              <dt>Client code</dt>
              <dd>{data.client.client_code}</dd>
              <dt>Industry</dt>
              <dd>{data.client.industry || "—"}</dd>
              <dt>Description</dt>
              <dd>{data.client.description || "—"}</dd>
              <dt>Status</dt>
              <dd>{data.client.is_active ? "Active" : "Inactive"}</dd>
              <dt>Assigned employees</dt>
              <dd>{data.assigned_employees}</dd>
            </dl>
          </Card>

          <Stats
            items={[
              { label: "Active processes", value: data.client.processes.length },
              { label: "Assigned employees", value: data.assigned_employees },
              {
                label: `${data.current_month.month_name} roster`,
                value: data.current_month.roster ? data.current_month.roster.status : "Not created",
                note: data.current_month.roster
                  ? `${data.current_month.roster.working_days_for_client ?? 0} client working days`
                  : undefined,
              },
              {
                label: "Upcoming operational days",
                value: data.upcoming_operational_dates.length,
                note: "Next 14 days",
              },
            ]}
          />

          <div className="split">
            <Card title="Active processes">
              {data.client.processes.length === 0 ? (
                <Empty>No processes configured.</Empty>
              ) : (
                <Table head={["Code", "Process", "Required", "Days"]}>
                  {data.client.processes.map((process) => (
                    <tr key={process.code}>
                      <td>{process.code}</td>
                      <td>{process.name}</td>
                      <td>{process.required_employees ?? "—"}</td>
                      <td>
                        {(process.operating_days ?? [])
                          .map((day) => WEEKDAYS[day])
                          .join(", ") || "Not set"}
                      </td>
                    </tr>
                  ))}
                </Table>
              )}
            </Card>

            <Card title="Upcoming operational dates">
              {data.upcoming_operational_dates.length === 0 ? (
                <Empty>No operational days in the next two weeks.</Empty>
              ) : (
                <div className="pill-list">
                  {data.upcoming_operational_dates.map((iso) => (
                    <span className="badge working" key={iso}>
                      {formatDate(iso)}
                    </span>
                  ))}
                </div>
              )}
            </Card>
          </div>
        </>
      )}
    </>
  );
}

export function ClientDetailsPage() {
  const selection = useClientSelection();
  const { me } = useAuth();
  const [form, setForm] = useState<Partial<Client>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    if (!selection.client) return;
    const client = selection.client;
    setForm({
      name: client.name,
      client_code: client.client_code,
      industry: client.industry,
      description: client.description,
      is_active: client.is_active,
    });
  }, [selection.client]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!selection.client) return;
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await api.clients.update(selection.client.id, form);
      selection.reload();
      setSuccess("Client details saved.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the client.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>Client Details</h1>
        <p>Maintain the client record used across rosters and staffing.</p>
      </div>

      <Banner>{selection.error}</Banner>
      <Banner onClose={() => setError(null)}>{error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card>
        <ClientPicker
          clients={selection.clients}
          selectedId={selection.selectedId}
          onSelect={selection.select}
        />
      </Card>

      {selection.loading && <Spinner />}

      {selection.client && (
        <Card title={selection.client.name}>
          {!me.can_manage && (
            <Banner kind="info">Only managers can edit client details; this view is read-only.</Banner>
          )}
          <form onSubmit={(event) => void save(event)}>
            <div className="form-grid">
              <Field label="Name">
                <input
                  value={form.name ?? ""}
                  disabled={!me.can_manage}
                  onChange={(event) => setForm({ ...form, name: event.target.value })}
                  required
                />
              </Field>
              <Field label="Client code">
                <input
                  value={form.client_code ?? ""}
                  disabled={!me.can_manage}
                  onChange={(event) => setForm({ ...form, client_code: event.target.value })}
                  required
                />
              </Field>
              <Field label="Industry">
                <input
                  value={form.industry ?? ""}
                  disabled={!me.can_manage}
                  onChange={(event) => setForm({ ...form, industry: event.target.value })}
                />
              </Field>
              <Field label="Active">
                <select
                  value={form.is_active ? "true" : "false"}
                  disabled={!me.can_manage}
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
                value={form.description ?? ""}
                disabled={!me.can_manage}
                onChange={(event) => setForm({ ...form, description: event.target.value })}
              />
            </Field>
            {me.can_manage && (
              <div className="actions">
                <button type="submit" disabled={saving}>
                  {saving ? "Saving…" : "Save client"}
                </button>
              </div>
            )}
          </form>
        </Card>
      )}
    </>
  );
}

export function ClientProcessesPage() {
  const selection = useClientSelection();
  const { me } = useAuth();
  const [processes, setProcesses] = useState<ProcessConfig[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    setProcesses(selection.client?.processes ?? []);
  }, [selection.client]);

  function update(index: number, patch: Partial<ProcessConfig>) {
    setProcesses((rows) => rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!selection.client) return;
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const result = await api.clients.setProcesses(selection.client.id, processes);
      selection.reload();
      setSuccess(
        `Processes saved.${
          result.rules_synced.length
            ? ` Operating rules updated for: ${result.rules_synced.join(", ")}.`
            : ""
        }`,
      );
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save processes.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>Processes &amp; Requirements</h1>
        <p>Configure each client process, its headcount and operating days.</p>
      </div>

      <Banner>{selection.error}</Banner>
      <Banner onClose={() => setError(null)}>{error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card>
        <ClientPicker
          clients={selection.clients}
          selectedId={selection.selectedId}
          onSelect={selection.select}
        />
      </Card>

      {selection.client && (
        <Card
          title={`Processes — ${selection.client.name}`}
          actions={
            me.can_manage ? (
              <button
                type="button"
                className="secondary"
                onClick={() =>
                  setProcesses([...processes, { code: "", name: "", required_employees: 1, operating_days: [0, 1, 2, 3, 4] }])
                }
              >
                Add process
              </button>
            ) : undefined
          }
        >
          {!me.can_manage && <Banner kind="info">Manager access is required to edit processes.</Banner>}
          {processes.length === 0 && <Empty>No processes configured yet.</Empty>}
          {processes.length > 0 && (
            <form onSubmit={(event) => void save(event)}>
              <Table head={["Code", "Name", "Required staff", "Operating days", ""]}>
                {processes.map((process, index) => (
                  <tr key={`${process.code}-${index}`}>
                    <td>
                      <input
                        value={process.code}
                        disabled={!me.can_manage}
                        onChange={(event) => update(index, { code: event.target.value })}
                        required
                      />
                    </td>
                    <td>
                      <input
                        value={process.name}
                        disabled={!me.can_manage}
                        onChange={(event) => update(index, { name: event.target.value })}
                        required
                      />
                    </td>
                    <td>
                      <input
                        type="number"
                        min={0}
                        value={process.required_employees ?? 0}
                        disabled={!me.can_manage}
                        onChange={(event) =>
                          update(index, { required_employees: Number(event.target.value) })
                        }
                      />
                    </td>
                    <td>
                      <WeekdayPicker
                        value={process.operating_days ?? []}
                        onChange={(days) => update(index, { operating_days: days })}
                      />
                    </td>
                    <td>
                      {me.can_manage && (
                        <button
                          type="button"
                          className="danger"
                          onClick={() => setProcesses(processes.filter((_, i) => i !== index))}
                        >
                          Remove
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </Table>
              {me.can_manage && (
                <div className="actions">
                  <button type="submit" disabled={saving}>
                    {saving ? "Saving…" : "Save processes"}
                  </button>
                </div>
              )}
            </form>
          )}
        </Card>
      )}
    </>
  );
}

export function ClientHolidaysPage() {
  const selection = useClientSelection();
  const { me } = useAuth();
  const [holidays, setHolidays] = useState<Holiday[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    setHolidays(selection.client?.public_holidays ?? []);
  }, [selection.client]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!selection.client) return;
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await api.clients.setHolidays(selection.client.id, holidays);
      selection.reload();
      setSuccess("Public holidays saved.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save holidays.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>Public Holidays</h1>
        <p>Client holidays are skipped by scheduling unless the operating rule allows them.</p>
      </div>

      <Banner>{selection.error}</Banner>
      <Banner onClose={() => setError(null)}>{error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card>
        <ClientPicker
          clients={selection.clients}
          selectedId={selection.selectedId}
          onSelect={selection.select}
        />
      </Card>

      {selection.client && (
        <Card
          title={`Holidays — ${selection.client.name}`}
          actions={
            me.can_manage ? (
              <button
                type="button"
                className="secondary"
                onClick={() => setHolidays([...holidays, { date: "", name: "", is_optional: false }])}
              >
                Add holiday
              </button>
            ) : undefined
          }
        >
          {!me.can_manage && <Banner kind="info">Manager access is required to edit holidays.</Banner>}
          {holidays.length === 0 && <Empty>No public holidays configured.</Empty>}
          {holidays.length > 0 && (
            <form onSubmit={(event) => void save(event)}>
              <Table head={["Date", "Name", "Optional", ""]}>
                {holidays.map((holiday, index) => (
                  <tr key={`${holiday.date}-${index}`}>
                    <td>
                      <input
                        type="date"
                        value={holiday.date}
                        disabled={!me.can_manage}
                        onChange={(event) =>
                          setHolidays(
                            holidays.map((row, i) =>
                              i === index ? { ...row, date: event.target.value } : row,
                            ),
                          )
                        }
                        required
                      />
                    </td>
                    <td>
                      <input
                        value={holiday.name}
                        disabled={!me.can_manage}
                        onChange={(event) =>
                          setHolidays(
                            holidays.map((row, i) =>
                              i === index ? { ...row, name: event.target.value } : row,
                            ),
                          )
                        }
                        required
                      />
                    </td>
                    <td>
                      <input
                        type="checkbox"
                        checked={Boolean(holiday.is_optional)}
                        disabled={!me.can_manage}
                        onChange={(event) =>
                          setHolidays(
                            holidays.map((row, i) =>
                              i === index ? { ...row, is_optional: event.target.checked } : row,
                            ),
                          )
                        }
                      />
                    </td>
                    <td>
                      {me.can_manage && (
                        <button
                          type="button"
                          className="danger"
                          onClick={() => setHolidays(holidays.filter((_, i) => i !== index))}
                        >
                          Remove
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </Table>
              {me.can_manage && (
                <div className="actions">
                  <button type="submit" disabled={saving}>
                    {saving ? "Saving…" : "Save holidays"}
                  </button>
                </div>
              )}
            </form>
          )}
        </Card>
      )}
    </>
  );
}

export function ClientRosterPage() {
  const selection = useClientSelection();
  const now = new Date();
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [year, setYear] = useState(now.getFullYear());
  const [date, setDate] = useState("");
  const [process, setProcess] = useState("");

  const { data, loading, error } = useLoad(
    () =>
      selection.selectedId
        ? api.clients.roster(selection.selectedId, {
            month,
            year,
            date: date || undefined,
            process: process || undefined,
          })
        : Promise.resolve(null),
    [selection.selectedId, month, year, date, process],
  );

  const processOptions = selection.client?.processes ?? [];

  return (
    <>
      <div className="page-head">
        <h1>Client Roster</h1>
        <p>Employees assigned to this client, filtered by month, date and process.</p>
      </div>

      <Banner>{selection.error ?? error}</Banner>

      <Card>
        <div className="form-grid">
          <ClientPicker
            clients={selection.clients}
            selectedId={selection.selectedId}
            onSelect={selection.select}
          />
          <Field label="Month">
            <select value={month} onChange={(event) => setMonth(Number(event.target.value))}>
              {MONTHS.map((name, index) => (
                <option key={name} value={index + 1}>
                  {name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Year">
            <select value={year} onChange={(event) => setYear(Number(event.target.value))}>
              {[year - 1, year, year + 1].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Date (optional)">
            <input type="date" value={date} onChange={(event) => setDate(event.target.value)} />
          </Field>
          <Field label="Process">
            <select value={process} onChange={(event) => setProcess(event.target.value)}>
              <option value="">All processes</option>
              {processOptions.map((item) => (
                <option key={item.code} value={item.code}>
                  {item.name}
                </option>
              ))}
            </select>
          </Field>
        </div>
      </Card>

      {loading && <Spinner />}
      {data && !data.roster && (
        <Empty>No roster exists for {MONTHS[month - 1]} {year}.</Empty>
      )}

      {data?.roster && (
        <>
          <Stats
            items={[
              { label: "Month", value: `${MONTHS[month - 1]} ${year}` },
              { label: "Assigned rows", value: data.rows.length },
              { label: "Days with staffing", value: data.daily.length },
              { label: "Roster status", value: data.roster.status },
            ]}
          />

          <Card title="Daily staffing">
            {data.daily.length === 0 ? (
              <Empty>No staffing recorded for these filters.</Empty>
            ) : (
              <Table head={["Date", "Staff assigned"]}>
                {data.daily.map((row) => (
                  <tr key={row.date}>
                    <td>{formatDate(row.date)}</td>
                    <td>{row.staff}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>

          <Card title="Assignments">
            {data.rows.length === 0 ? (
              <Empty>No assignments match these filters.</Empty>
            ) : (
              <Table head={["Date", "Employee", "Code", "Process", "Shift"]}>
                {data.rows.map((row) => (
                  <tr key={`${row.date}-${row.employee_id}-${row.process}`}>
                    <td>{formatDate(row.date)}</td>
                    <td>{row.employee_name}</td>
                    <td>{row.employee_code}</td>
                    <td>{row.process}</td>
                    <td>
                      {row.shift_start && row.shift_end
                        ? `${row.shift_start.slice(0, 5)} – ${row.shift_end.slice(0, 5)}`
                        : "—"}
                    </td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>
        </>
      )}
    </>
  );
}
