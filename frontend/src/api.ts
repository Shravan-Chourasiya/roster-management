/** The single API layer: every request to Django goes through here. */

import type {
  Availability,
  Client,
  ClientDashboard,
  ClientRosterResponse,
  Company,
  CompanyDashboard,
  Conflict,
  ConflictStatusResponse,
  ConflictsResponse,
  Employee,
  GeneratePreview,
  Me,
  MyRosterResponse,
  OperatingRule,
  Pod,
  Roster,
} from "./types";

export class ApiError extends Error {
  status: number;
  details: unknown;

  constructor(message: string, status: number, details?: unknown) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

/** Turn a DRF error body into one readable line. */
export function errorMessage(body: unknown, fallback: string): string {
  if (!body || typeof body !== "object") return fallback;
  const record = body as Record<string, unknown>;
  if (typeof record.detail === "string") return record.detail;
  const parts: string[] = [];
  for (const [field, value] of Object.entries(record)) {
    if (Array.isArray(value)) {
      parts.push(
        field === "non_field_errors" || field === "__all__"
          ? String(value.join(" "))
          : `${field}: ${value.join(" ")}`,
      );
    } else if (typeof value === "string") {
      parts.push(`${field}: ${value}`);
    } else if (value && typeof value === "object") {
      parts.push(`${field}: ${JSON.stringify(value)}`);
    }
  }
  return parts.length ? parts.join(" | ") : fallback;
}

function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

function query(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

let csrfReady: Promise<void> | null = null;

async function ensureCsrf(): Promise<void> {
  if (!csrfToken()) {
    csrfReady ??= fetch("/api/auth/csrf/", { credentials: "same-origin" }).then(() => undefined);
    await csrfReady;
    csrfReady = null;
  }
}

async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; queryParams?: Record<string, string | number | undefined | null> } = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && method !== "HEAD") {
    await ensureCsrf();
    headers["X-CSRFToken"] = csrfToken();
  }

  const send = () =>
    fetch(`/api${path}${options.queryParams ? query(options.queryParams) : ""}`, {
      method,
      headers,
      credentials: "same-origin",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });

  let response: Response;
  try {
    response = await send();
  } catch (cause) {
    // A dropped connection or DNS hiccup is often transient; retry reads once.
    if (method !== "GET") throw cause;
    await new Promise((resolve) => setTimeout(resolve, 400));
    response = await send();
  }

  if (response.status === 204) return undefined as T;

  const text = await response.text();
  let data: unknown = null;
  let unreadable = false;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      // Django can answer with an HTML/text error page (proxy, database or DNS
      // failure). Never surface a JSON parse error to the user.
      unreadable = true;
    }
  }

  if (!response.ok) {
    throw new ApiError(errorMessage(data, `Request failed (${response.status})`), response.status, data);
  }
  if (unreadable) {
    throw new ApiError("The server returned an unreadable response.", response.status);
  }
  return data as T;
}

/** Clients are needed by nearly every page; keep the last full list briefly so
 * navigation does not refetch over the (slow) database connection and leave
 * dropdowns empty in the meantime. Mutations clear it. */
let clientCache: { at: number; data: Client[] } | null = null;
const CLIENT_CACHE_MS = 30_000;

function clearClientCache() {
  clientCache = null;
}

export const api = {
  login: async (email: string, password: string) => {
    await ensureCsrf();
    return request<{ linked: boolean; detail?: string } & Partial<Me>>("/auth/login/", {
      method: "POST",
      body: { email, password },
    });
  },
  logout: () => request<void>("/auth/logout/", { method: "POST" }),
  me: () => request<Me>("/auth/me/"),

  myProfile: () => request<Employee>("/me/profile/"),
  updateMyProfile: (body: Partial<Employee>) =>
    request<Employee>("/me/profile/", { method: "PATCH", body }),
  myAvailability: () => request<Availability>("/me/availability/"),
  updateMyAvailability: (body: Partial<Availability>) =>
    request<Availability>("/me/availability/", { method: "PATCH", body }),
  myRoster: (month?: number, year?: number) =>
    request<MyRosterResponse>("/me/roster/", { queryParams: { month, year } }),

  company: {
    current: () => request<Company>("/companies/current/"),
    update: (body: Partial<Company>) =>
      request<Company>("/companies/current/", { method: "PATCH", body }),
    dashboard: () => request<CompanyDashboard>("/dashboard/company/"),
  },

  employees: {
    list: (params: Record<string, string | number | undefined> = {}) =>
      request<Employee[]>("/employees/", { queryParams: params }),
    get: (id: string) => request<Employee>(`/employees/${id}/`),
    create: (body: Partial<Employee>) =>
      request<Employee>("/employees/", { method: "POST", body }),
    update: (id: string, body: Partial<Employee>) =>
      request<Employee>(`/employees/${id}/`, { method: "PATCH", body }),
    remove: (id: string) => request<Employee>(`/employees/${id}/`, { method: "DELETE" }),
    availability: (id: string) => request<Availability>(`/employees/${id}/availability/`),
    updateAvailability: (id: string, body: Partial<Availability>) =>
      request<Availability>(`/employees/${id}/availability/`, { method: "PATCH", body }),
  },

  clients: {
    list: async (params: Record<string, string | number | undefined> = {}) => {
      const filtered = Object.keys(params).length > 0;
      if (!filtered && clientCache && Date.now() - clientCache.at < CLIENT_CACHE_MS) {
        return clientCache.data;
      }
      const data = await request<Client[]>("/clients/", { queryParams: params });
      if (!filtered) clientCache = { at: Date.now(), data };
      return data;
    },
    get: (id: string) => request<Client>(`/clients/${id}/`),
    create: async (body: Partial<Client>) => {
      const result = await request<Client>("/clients/", { method: "POST", body });
      clearClientCache();
      return result;
    },
    update: async (id: string, body: Partial<Client>) => {
      const result = await request<Client>(`/clients/${id}/`, { method: "PATCH", body });
      clearClientCache();
      return result;
    },
    remove: async (id: string) => {
      const result = await request<Client>(`/clients/${id}/`, { method: "DELETE" });
      clearClientCache();
      return result;
    },
    setProcesses: async (id: string, processes: Client["processes"]) => {
      const result = await request<{ processes: Client["processes"]; rules_synced: string[] }>(
        `/clients/${id}/processes/`,
        { method: "PUT", body: { processes } },
      );
      clearClientCache();
      return result;
    },
    setHolidays: async (id: string, public_holidays: Client["public_holidays"]) => {
      const result = await request<{ public_holidays: Client["public_holidays"] }>(
        `/clients/${id}/holidays/`,
        { method: "PUT", body: { public_holidays } },
      );
      clearClientCache();
      return result;
    },
    roster: (id: string, params: Record<string, string | number | undefined>) =>
      request<ClientRosterResponse>(`/clients/${id}/roster/`, { queryParams: params }),
    dashboard: (id: string) => request<ClientDashboard>(`/dashboard/clients/${id}/`),
  },

  pods: {
    list: () => request<Pod[]>("/pods/"),
    create: (body: Partial<Pod>) => request<Pod>("/pods/", { method: "POST", body }),
    update: (id: string, body: Partial<Pod>) =>
      request<Pod>(`/pods/${id}/`, { method: "PATCH", body }),
    remove: (id: string) => request<void>(`/pods/${id}/`, { method: "DELETE" }),
    setMembers: (id: string, employeeIds: string[]) =>
      request<Pod>(`/pods/${id}/members/`, { method: "PUT", body: { employee_ids: employeeIds } }),
  },

  rules: {
    list: () => request<OperatingRule[]>("/operating-rules/"),
    create: (body: Partial<OperatingRule>) =>
      request<OperatingRule>("/operating-rules/", { method: "POST", body }),
    update: (id: string, body: Partial<OperatingRule>) =>
      request<OperatingRule>(`/operating-rules/${id}/`, { method: "PATCH", body }),
    remove: (id: string) => request<void>(`/operating-rules/${id}/`, { method: "DELETE" }),
  },

  rosters: {
    list: (params: Record<string, string | number | undefined> = {}) =>
      request<Roster[]>("/rosters/", { queryParams: params }),
    get: (id: string) => request<Roster>(`/rosters/${id}/`),
    create: (body: {
      year: number;
      month: number;
      assignments: Roster["assignments"];
      metadata?: Roster["metadata"];
      status?: string;
    }) => request<Roster>("/rosters/", { method: "POST", body }),
    update: (id: string, body: Partial<Roster>) =>
      request<Roster>(`/rosters/${id}/`, { method: "PATCH", body }),
    remove: (id: string) => request<void>(`/rosters/${id}/`, { method: "DELETE" }),
    generate: (month: number, year: number) =>
      request<GeneratePreview>("/rosters/generate/", { method: "POST", body: { month, year } }),
    setAssignment: (
      rosterId: string,
      body: { employee_id: string; day: number; assignment: Record<string, unknown> | null },
    ) => request<Roster>(`/rosters/${rosterId}/assignment/`, { method: "POST", body }),
  },

  conflicts: {
    list: (params: Record<string, string | number | undefined> = {}) =>
      request<ConflictsResponse>("/conflicts/", { queryParams: params }),
    setStatus: (body: { conflict_id: string; status: "open" | "resolved"; month?: number; year?: number }) =>
      request<ConflictStatusResponse>("/conflicts/status/", { method: "POST", body }),
  },
};
