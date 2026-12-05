import { useEffect, useState } from "react";
import { api } from "../api";
import type { Conflict, ConflictsResponse } from "../types";
import { Badge, Button, Card, Heading, Page } from "../ui";

interface ScopeState {
  conflicts: Conflict[];
  summary: ConflictsResponse["recipient_summary"];
  status: string | null;
  month: number;
  year: number;
  loading: boolean;
  error: string | null;
}

function useScopedConflicts(
  scope: "company" | "pod-lead" | "employee" | "client",
  clientId?: string,
) {
  const [state, setState] = useState<ScopeState>({
    conflicts: [],
    summary: {
      company_conflict_count: 0,
      pod_lead_conflict_count: 0,
      client_conflict_count: 0,
    },
    status: null,
    month: new Date().getMonth() + 1,
    year: new Date().getFullYear(),
    loading: true,
    error: null,
  });

  useEffect(() => {
    let cancelled = false;
    setState((s) => ({ ...s, loading: true, error: null }));
    api
      .conflicts.list({ scope, month: state.month, year: state.year })
      .then((body) => {
        if (cancelled) return;
        setState({
          conflicts: body.conflicts,
          summary: body.recipient_summary,
          status: body.status,
          month: body.month,
          year: body.year,
          loading: false,
          error: null,
        });
      })
      .catch((cause) => {
        if (cancelled) return;
        setState((s) => ({
          ...s,
          loading: false,
          error:
            cause instanceof Error ? cause.message : "Unable to load conflicts.",
        }));
      });
    return () => {
      cancelled = true;
    };
  }, [scope, state.month, state.year]);

  useEffect(() => {
    let cancelled = false;
    if (scope === "client" && clientId && state.status !== "resolved") {
      // Refresh the client scope when the chosen client changes.
      api
        .conflicts.list({ scope: "client", client_id: clientId, month: state.month, year: state.year })
        .then((body) => {
          if (cancelled) return;
          setState((s) => ({
            ...s,
            conflicts: body.conflicts,
            summary: body.recipient_summary,
            status: body.status,
            month: body.month,
            year: body.year,
            loading: false,
            error: null,
          }));
        })
        .catch((cause) => {
          if (cancelled) return;
          setState((s) => ({
            ...s,
            loading: false,
            error:
              cause instanceof Error ? cause.message : "Unable to load conflicts.",
          }));
        });
    }
    return () => {
      cancelled = true;
    };
  }, [clientId]);

  return state;
}

function ConflictCard({
  conflict,
  clientSafe,
  onResolve,
  canManage,
}: {
  conflict: Conflict;
  clientSafe?: boolean;
  onResolve?: (id: string, status: "open" | "resolved") => void;
  canManage?: boolean;
}) {
  const severityClass = `badge--${conflict.severity}`;
  const statusClass = conflict.status === "resolved" ? "badge--resolved" : "badge--open";

  return (
    <Card>
      <div className="conflict-header">
        <Badge tone={severityClass}>{conflict.severity}</Badge>
        <Badge tone={statusClass}>{conflict.status}</Badge>
        <span className="muted">{conflict.conflict_type.replace(/_/g, " ")}</span>
      </div>
      <div className="conflict-body">
        {conflict.date && (
          <div className="field">
            <span className="label">Date</span>
            <span className="value">{conflict.date}</span>
          </div>
        )}
        {conflict.client_name && (
          <div className="field">
            <span className="label">Client</span>
            <span className="value">{conflict.client_name}</span>
          </div>
        )}
        {conflict.process && (
          <div className="field">
            <span className="label">Process</span>
            <span className="value">{conflict.process}</span>
          </div>
        )}
        <div className="field">
          <span className="label">
            {clientSafe ? "Staffed" : "Required"}
          </span>
          <span className="value">
            {conflict.allocated_count} / {conflict.required_count}
            {!clientSafe && conflict.missing_count > 0
              ? ` (${conflict.missing_count} missing)`
              : ""}
          </span>
        </div>
        <div className="field">
          <span className="label">Description</span>
          <span className="value conflict-description">
            {clientSafe ? conflict.client_description : conflict.description}
          </span>
        </div>
        {!clientSafe && (
          <div className="field">
            <span className="label">Suggested action</span>
            <span className="value">{conflict.suggested_action}</span>
          </div>
        )}
      </div>
      {canManage && (
        <div className="conflict-footer">
          <Button
            variant={conflict.status === "resolved" ? "secondary" : "primary"}
            size="sm"
            onClick={() =>
              onResolve?.(conflict.conflict_id, conflict.status === "open" ? "resolved" : "open")
            }
          >
            {conflict.status === "resolved" ? "Re-open" : "Resolve"}
          </Button>
        </div>
      )}
    </Card>
  );
}

function CompanyConflictsPage() {
  const me = useMe();
  const [month, setMonth] = useState(
    () => new Date().getMonth() + 1,
  );
  const [year, setYear] = useState(() => new Date().getFullYear());
  const state = useScopedConflicts("company");

  const canManage = me?.can_manage ?? false;

  if (!me) {
    return <Page disabled>Signed in as a different account.</Page>;
  }

  return (
    <Page>
      <Heading>Company Conflicts</Heading>
      <p className="muted">
        All conflicts reported on the current company roster, routed to the
        company, pod leads and (where visible) clients.
      </p>

      <div className="filters">
        <label className="field">
          <span className="label">Month</span>
          <select
            value={month}
            onChange={(e) => setMonth(Number(e.target.value))}
          >
            {Array.from({ length: 12 }, (_, i) => (
              <option key={i + 1} value={i + 1}>
                {new Date(2026, i).toLocaleString("en", { month: "long" })}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">Year</span>
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
          >
            {Array.from({ length: 5 }, (_, i) => (
              <option key={2026 + i} value={2026 + i}>
                {2026 + i}
              </option>
            ))}
          </select>
        </label>
      </div>

      <RecipientSummary summary={state.summary} />

      {state.loading ? (
        <div className="empty">Loading conflicts…</div>
      ) : state.error ? (
        <div className="empty">{state.error}</div>
      ) : state.conflicts.length === 0 ? (
        <div className="empty">No conflicts reported for this period.</div>
      ) : (
        <div className="conflict-grid">
          {state.conflicts
            .sort((a, b) => (a.date ?? "").localeCompare(b.date ?? ""))
            .map((conflict) => (
              <ConflictCard
                key={conflict.conflict_id}
                conflict={conflict}
                onResolve={canManage ? resolveConflict : undefined}
                canManage={canManage}
              />
            ))}
        </div>
      )}
    </Page>
  );
}

function ClientConflictsPage({ clientId }: { clientId?: string }) {
  const me = useMe();
  const [month, setMonth] = useState(
    () => new Date().getMonth() + 1,
  );
  const [year, setYear] = useState(() => new Date().getFullYear());
  const state = useScopedConflicts("client", clientId);

  const canManage = me?.can_manage ?? false;

  if (!me) {
    return <Page disabled>Signed in as a different account.</Page>;
  }

  return (
    <Page>
      <Heading>Client Conflicts</Heading>
      <p className="muted">
        Coverage gaps and scheduling issues visible to the client. Employee
        details and internal routing are not shown here.
      </p>

      <div className="filters">
        <label className="field">
          <span className="label">Month</span>
          <select
            value={month}
            onChange={(e) => setMonth(Number(e.target.value))}
          >
            {Array.from({ length: 12 }, (_, i) => (
              <option key={i + 1} value={i + 1}>
                {new Date(2026, i).toLocaleString("en", { month: "long" })}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">Year</span>
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
          >
            {Array.from({ length: 5 }, (_, i) => (
              <option key={2026 + i} value={2026 + i}>
                {2026 + i}
              </option>
            ))}
          </select>
        </label>
      </div>

      <RecipientSummary summary={state.summary} />

      {state.loading ? (
        <div className="empty">Loading conflicts…</div>
      ) : state.error ? (
        <div className="empty">{state.error}</div>
      ) : state.conflicts.length === 0 ? (
        <div className="empty">No client-visible conflicts for this period.</div>
      ) : (
        <div className="conflict-grid">
          {state.conflicts
            .sort((a, b) => (a.date ?? "").localeCompare(b.date ?? ""))
            .map((conflict) => (
              <ConflictCard
                key={conflict.conflict_id}
                conflict={conflict}
                clientSafe
                onResolve={canManage ? resolveConflict : undefined}
                canManage={canManage}
              />
            ))}
        </div>
      )}
    </Page>
  );
}

function MyConflictsPage() {
  const me = useMe();
  const [month, setMonth] = useState(
    () => new Date().getMonth() + 1,
  );
  const [year, setYear] = useState(() => new Date().getFullYear());
  const state = useScopedConflicts("employee");
  const canManage = me?.can_manage ?? false;

  if (!me) {
    return <Page disabled>Signed in as a different account.</Page>;
  }

  return (
    <Page>
      <Heading>My Conflicts</Heading>
      <p className="muted">
        Conflicts that involve you on the current company roster.
      </p>

      <div className="filters">
        <label className="field">
          <span className="label">Month</span>
          <select
            value={month}
            onChange={(e) => setMonth(Number(e.target.value))}
          >
            {Array.from({ length: 12 }, (_, i) => (
              <option key={i + 1} value={i + 1}>
                {new Date(2026, i).toLocaleString("en", { month: "long" })}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">Year</span>
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
          >
            {Array.from({ length: 5 }, (_, i) => (
              <option key={2026 + i} value={2026 + i}>
                {2026 + i}
              </option>
            ))}
          </select>
        </label>
      </div>

      <RecipientSummary summary={state.summary} />

      {state.loading ? (
        <div className="empty">Loading conflicts…</div>
      ) : state.error ? (
        <div className="empty">{state.error}</div>
      ) : state.conflicts.length === 0 ? (
        <div className="empty">No conflicts involve you for this period.</div>
      ) : (
        <div className="conflict-grid">
          {state.conflicts
            .sort((a, b) => (a.date ?? "").localeCompare(b.date ?? ""))
            .map((conflict) => (
              <ConflictCard
                key={conflict.conflict_id}
                conflict={conflict}
                onResolve={canManage ? resolveConflict : undefined}
                canManage={canManage}
              />
            ))}
        </div>
      )}
    </Page>
  );
}

function RecipientSummary({ summary }: { summary: ConflictsResponse["recipient_summary"] }) {
  return (
    <div className="recipient-summary">
      <div className="summary-card">
        <span className="label">Company</span>
        <span className="value">{summary.company_conflict_count}</span>
      </div>
      <div className="summary-card">
        <span className="label">Pod leads</span>
        <span className="value">{summary.pod_lead_conflict_count}</span>
      </div>
      <div className="summary-card">
        <span className="label">Clients</span>
        <span className="value">{summary.client_conflict_count}</span>
      </div>
    </div>
  );
}

async function resolveConflict(
  conflictId: string,
  status: "open" | "resolved",
  month?: number,
  year?: number,
) {
  try {
    const body = await api.conflicts.setStatus({
      conflict_id: conflictId,
      status,
      month,
      year,
    });
    window.location.reload();
  } catch (cause) {
    window.alert(
      cause instanceof Error ? cause.message : "Unable to update the conflict status.",
    );
  }
}

function useMe() {
  const { me } = useAuth();
  return me;
}

function useAuth() {
  const [me, setMe] = useState<ReturnType<typeof api.me> extends Promise<infer T> ? T : never>(
    undefined as any,
  );
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let cancelled = false;
    api.me().then((result) => {
      if (!cancelled) {
        setMe(result);
        setLoading(false);
      }
    }).catch(() => {
      if (!cancelled) setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, []);
  return { me, loading };
}

export { CompanyConflictsPage, ClientConflictsPage, MyConflictsPage };
