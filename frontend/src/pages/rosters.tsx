import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import type { GeneratePreview, Roster, RosterEntry } from "../types";
import {
  Banner,
  Card,
  Empty,
  Field,
  MONTHS,
  Spinner,
  Stats,
  Table,
  formatDate,
  useLoad,
} from "../ui";

const YEARS = [new Date().getFullYear() - 1, new Date().getFullYear(), new Date().getFullYear() + 1];

function daysInMonth(year: number, month: number): number {
  return new Date(year, month, 0).getDate();
}

function RosterGrid({
  assignments,
  days,
  onCell,
}: {
  assignments: Record<string, RosterEntry>;
  days: number;
  onCell?: (employeeId: string, day: number) => void;
}) {
  const rows = Object.entries(assignments).sort((a, b) =>
    (a[1].employee_code ?? "").localeCompare(b[1].employee_code ?? ""),
  );
  if (rows.length === 0) return <Empty>No assignments in this roster.</Empty>;

  return (
    <div className="table-wrap">
      <table className="roster-grid">
        <thead>
          <tr>
            <th style={{ textAlign: "left" }}>Employee</th>
            {Array.from({ length: days }, (_, index) => (
              <th key={index}>{index + 1}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([employeeId, entry]) => (
            <tr key={employeeId}>
              <td style={{ textAlign: "left", whiteSpace: "nowrap" }}>
                {entry.employee_code} · {entry.employee_name}
              </td>
              {Array.from({ length: days }, (_, index) => {
                const assignment = entry.days[String(index + 1)];
                const label = assignment ? (assignment.status === "working" ? "W" : "O") : "–";
                const title = assignment
                  ? `${assignment.client_name ?? assignment.client ?? ""} ${
                      assignment.process ?? ""
                    }`.trim()
                  : "Not assigned";
                return (
                  <td key={index}>
                    <span
                      className={`cell ${assignment?.status ?? "empty"}${
                        onCell ? " selectable" : ""
                      }`}
                      title={title}
                      onClick={onCell ? () => onCell(employeeId, index + 1) : undefined}
                    >
                      {label}
                    </span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ConflictTable({ conflicts }: { conflicts: { date: string; client_name: string; process: string | null; required: number; allocated: number; missing: number; reason: string }[] }) {
  if (conflicts.length === 0) return <Empty>No conflicts were reported.</Empty>;
  return (
    <Table head={["Date", "Client", "Process", "Required", "Allocated", "Missing", "Reason"]}>
      {conflicts.map((conflict, index) => (
        <tr key={`${conflict.date}-${conflict.client_name}-${conflict.process}-${index}`}>
          <td>{formatDate(conflict.date)}</td>
          <td>{conflict.client_name}</td>
          <td>{conflict.process ?? "All"}</td>
          <td>{conflict.required}</td>
          <td>{conflict.allocated}</td>
          <td>
            <span className="badge missing">{conflict.missing}</span>
          </td>
          <td>{conflict.reason}</td>
        </tr>
      ))}
    </Table>
  );
}

export function RosterListPage() {
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState("");
  const [clientId, setClientId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const clients = useLoad(() => api.clients.list(), []);
  const rosters = useLoad(
    () =>
      api.rosters.list({
        year,
        month: month || undefined,
        client: clientId || undefined,
      }),
    [year, month, clientId],
  );

  async function remove(roster: Roster) {
    if (!window.confirm(`Delete the ${roster.month_name} ${roster.year} roster?`)) return;
    try {
      await api.rosters.remove(roster.id);
      rosters.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not delete the roster.");
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>Roster Management</h1>
        <p>View, generate and maintain monthly rosters for the company.</p>
      </div>

      <Banner onClose={() => setError(null)}>{error ?? rosters.error ?? clients.error}</Banner>

      <Card
        title="Filters"
        actions={
          <Link to="/company/rosters/generate">
            <button type="button">Generate roster</button>
          </Link>
        }
      >
        <div className="form-grid">
          <Field label="Year">
            <select value={year} onChange={(event) => setYear(Number(event.target.value))}>
              {YEARS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Month">
            <select value={month} onChange={(event) => setMonth(event.target.value)}>
              <option value="">All months</option>
              {MONTHS.map((name, index) => (
                <option key={name} value={index + 1}>
                  {name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Client">
            <select value={clientId} onChange={(event) => setClientId(event.target.value)}>
              <option value="">All clients</option>
              {(clients.data ?? []).map((client) => (
                <option key={client.id} value={client.id}>
                  {client.name}
                </option>
              ))}
            </select>
          </Field>
        </div>
      </Card>

      <Card title="Rosters">
        {rosters.loading && <Spinner />}
        {!rosters.loading && (rosters.data ?? []).length === 0 && (
          <Empty>No rosters match these filters. Generate one to get started.</Empty>
        )}
        {(rosters.data ?? []).length > 0 && (
          <Table head={["Month", "Status", "Employees", "Working days", "Conflicts", "Generated", ""]}>
            {(rosters.data ?? []).map((roster) => {
              const entries = Object.values(roster.assignments ?? {});
              const workingDays = entries.reduce(
                (total, entry) =>
                  total +
                  Object.values(entry.days ?? {}).filter((day) => day.status === "working").length,
                0,
              );
              const conflicts = roster.metadata?.conflicts?.length ?? 0;
              return (
                <tr key={roster.id}>
                  <td>
                    {roster.month_name} {roster.year}
                  </td>
                  <td>
                    <span className={`badge ${roster.status}`}>{roster.status}</span>
                  </td>
                  <td>{entries.length}</td>
                  <td>{workingDays}</td>
                  <td>{conflicts}</td>
                  <td>{new Date(roster.generated_at).toLocaleDateString()}</td>
                  <td>
                    <div className="row-actions">
                      <Link to={`/company/rosters/${roster.id}`}>View / edit</Link>
                      <button type="button" className="danger" onClick={() => void remove(roster)}>
                        Delete
                      </button>
                    </div>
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

function cellForm(
  status: string,
  clientId: string,
  process: string,
  start: string,
  end: string,
) {
  return { status, clientId, process, start, end };
}

export function RosterDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const roster = useLoad(() => api.rosters.get(id ?? ""), [id]);
  const clients = useLoad(() => api.clients.list(), []);
  const [cell, setCell] = useState<{ employeeId: string; employeeCode: string; day: number } | null>(null);
  const [form, setForm] = useState(cellForm("working", "", "", "09:00", "18:00"));
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!cell || !roster.data) return;
    const assignment = roster.data.assignments[cell.employeeId]?.days[String(cell.day)];
    setForm(
      cellForm(
        assignment?.status ?? "working",
        assignment?.client ?? "",
        assignment?.process ?? "",
        assignment?.shift_start?.slice(0, 5) ?? "09:00",
        assignment?.shift_end?.slice(0, 5) ?? "18:00",
      ),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cell]);

  async function saveAssignment(remove = false) {
    if (!cell || !roster.data) return;
    if (!remove && form.status === "working" && !form.clientId) {
      setError("Choose a client for a working assignment.");
      return;
    }
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await api.rosters.setAssignment(roster.data.id, {
        employee_id: cell.employeeId,
        day: cell.day,
        assignment: remove
          ? null
          : form.status === "weekly_off"
            ? { status: "weekly_off", is_weekly_off: true }
            : {
                client: form.clientId,
                process: form.process,
                shift_start: form.start || null,
                shift_end: form.end || null,
                status: "working",
              },
      });
      setSuccess(`Day ${cell.day} updated for ${cell.employeeCode}.`);
      roster.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update the assignment.");
    } finally {
      setBusy(false);
    }
  }

  async function changeStatus(status: string) {
    if (!roster.data) return;
    try {
      await api.rosters.update(roster.data.id, { status: status as Roster["status"] });
      setSuccess(`Roster marked ${status}.`);
      roster.reload();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update the roster.");
    }
  }

  async function removeRoster() {
    if (!roster.data) return;
    if (!window.confirm("Delete this roster?")) return;
    try {
      await api.rosters.remove(roster.data.id);
      navigate("/company/rosters");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not delete the roster.");
    }
  }

  if (roster.loading) return <Spinner />;
  if (roster.error) return <Banner>{roster.error}</Banner>;
  if (!roster.data) return <Empty>Roster not found.</Empty>;

  const data = roster.data;
  const days = daysInMonth(data.year, data.month);
  const processOptions =
    (clients.data ?? []).find((client) => client.id === form.clientId)?.processes ?? [];

  return (
    <>
      <div className="page-head">
        <h1>
          {data.month_name} {data.year} roster
        </h1>
        <p>
          Click any day cell to set or clear an assignment. Conflicting or invalid assignments are
          rejected by the API.
        </p>
      </div>

      <Banner onClose={() => setError(null)}>{error ?? clients.error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card
        actions={
          <>
            <Link to="/company/rosters">Back to rosters</Link>
            <button type="button" className="danger" onClick={() => void removeRoster()}>
              Delete roster
            </button>
          </>
        }
      >
        <div className="form-grid">
          <Field label="Status">
            <select value={data.status} onChange={(event) => void changeStatus(event.target.value)}>
              <option value="draft">Draft</option>
              <option value="published">Published</option>
              <option value="archived">Archived</option>
            </select>
          </Field>
          <Field label="Generated">
            <input value={new Date(data.generated_at).toLocaleString()} readOnly />
          </Field>
          <Field label="Algorithm version">
            <input value={String(data.metadata?.algorithm_version ?? "—")} readOnly />
          </Field>
        </div>
      </Card>

      <Card title="Assignments (W = working, O = weekly off)">
        <RosterGrid
          assignments={data.assignments}
          days={days}
          onCell={(employeeId, day) => {
            const entry = data.assignments[employeeId];
            setCell({ employeeId, employeeCode: entry?.employee_code ?? "", day });
            setError(null);
            setSuccess(null);
          }}
        />
      </Card>

      {cell && (
        <Card
          title={`Edit ${cell.employeeCode} · day ${cell.day}`}
          actions={
            <button type="button" className="secondary" onClick={() => setCell(null)}>
              Close
            </button>
          }
        >
          <div className="form-grid">
            <Field label="Status">
              <select
                value={form.status}
                onChange={(event) => setForm({ ...form, status: event.target.value })}
              >
                <option value="working">Working</option>
                <option value="weekly_off">Weekly off</option>
              </select>
            </Field>
            {form.status === "working" && (
              <>
                <Field label="Client">
                  <select
                    value={form.clientId}
                    onChange={(event) =>
                      setForm({ ...form, clientId: event.target.value, process: "" })
                    }
                  >
                    <option value="">Select client</option>
                    {(clients.data ?? []).map((client) => (
                      <option key={client.id} value={client.id}>
                        {client.name}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Process">
                  <select
                    value={form.process}
                    onChange={(event) => setForm({ ...form, process: event.target.value })}
                  >
                    <option value="">Select process</option>
                    {processOptions.map((process) => (
                      <option key={process.code} value={process.code}>
                        {process.name}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Shift start">
                  <input
                    type="time"
                    value={form.start}
                    onChange={(event) => setForm({ ...form, start: event.target.value })}
                  />
                </Field>
                <Field label="Shift end">
                  <input
                    type="time"
                    value={form.end}
                    onChange={(event) => setForm({ ...form, end: event.target.value })}
                  />
                </Field>
              </>
            )}
          </div>
          <div className="actions">
            <button type="button" disabled={busy} onClick={() => void saveAssignment(false)}>
              {busy ? "Saving…" : "Save assignment"}
            </button>
            <button
              type="button"
              className="danger"
              disabled={busy}
              onClick={() => void saveAssignment(true)}
            >
              Remove assignment
            </button>
          </div>
        </Card>
      )}

      <Card title="Reported conflicts">
        <ConflictTable conflicts={data.metadata?.conflicts ?? []} />
      </Card>
    </>
  );
}

export function RosterGeneratePage() {
  const now = new Date();
  const navigate = useNavigate();
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [year, setYear] = useState(now.getFullYear());
  const [preview, setPreview] = useState<GeneratePreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  async function generate(event?: FormEvent) {
    event?.preventDefault();
    setLoading(true);
    setError(null);
    setSuccess(null);
    setPreview(null);
    try {
      const result = await api.rosters.generate(month, year);
      setPreview(result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Roster generation failed.");
    } finally {
      setLoading(false);
    }
  }

  async function save() {
    if (!preview) return;
    setSaving(true);
    setError(null);
    try {
      const created = await api.rosters.create({
        year: preview.period.year,
        month: preview.period.month,
        assignments: preview.assignments,
        metadata: {
          conflicts: preview.conflicts,
          summary: preview.summary,
          algorithm_version: preview.algorithm_version,
        },
        status: "draft",
      });
      navigate(`/company/rosters/${created.id}`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the roster.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="page-head">
        <h1>Generate Roster</h1>
        <p>
          Runs the existing data fetcher and Alpha 1 scheduler. Review the conflicts before saving.
        </p>
      </div>

      <Banner onClose={() => setError(null)}>{error}</Banner>
      <Banner kind="success" onClose={() => setSuccess(null)}>{success}</Banner>

      <Card title="Period">
        <form onSubmit={(event) => void generate(event)}>
          <div className="form-grid">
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
                {YEARS.map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <div className="actions">
            <button type="submit" disabled={loading}>
              {loading ? "Generating…" : "Generate roster"}
            </button>
            <Link to="/company/rosters">Cancel</Link>
          </div>
        </form>
      </Card>

      {loading && <Spinner label="Running the scheduler…" />}

      {preview && (
        <>
          {preview.existing_roster_id && (
            <Banner kind="info">
              A roster already exists for this month. Saving will fail until it is deleted; the
              preview is not written to the database.
            </Banner>
          )}

          <Stats
            items={[
              { label: "Employees considered", value: preview.summary.employees_considered },
              { label: "Employees scheduled", value: preview.summary.employees_scheduled },
              { label: "Requirement slots", value: preview.summary.requirement_slots },
              { label: "Filled positions", value: preview.summary.filled_positions },
              { label: "Unfilled positions", value: preview.summary.unfilled_positions },
              { label: "Conflicts", value: preview.conflicts.length },
            ]}
          />

          {preview.missing_input_fields.length > 0 && (
            <Banner kind="info">
              Inputs the algorithm does not receive: {preview.missing_input_fields.join(", ")}.
            </Banner>
          )}

          <Card
            title={`Preview — ${preview.period.month_name} ${preview.period.year}`}
            actions={
              <button type="button" onClick={() => void save()} disabled={saving}>
                {saving ? "Saving…" : "Save this roster"}
              </button>
            }
          >
            <RosterGrid assignments={preview.assignments} days={preview.period.days_in_month} />
          </Card>

          <Card title={`Conflicts — ${preview.algorithm_version}`}>
            <ConflictTable conflicts={preview.conflicts} />
          </Card>
        </>
      )}
    </>
  );
}
