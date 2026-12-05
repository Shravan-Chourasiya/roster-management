import { useCallback, useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes } from "react-router-dom";
import { ApiError, api } from "./api";
import { AuthContext } from "./auth";
import type { Me } from "./types";
import { Spinner } from "./ui";
import Login from "./pages/Login";
import {
  EmployeeAvailabilityPage,
  EmployeeDashboardPage,
  EmployeeProfilePage,
  EmployeeRosterPage,
} from "./pages/employee";
import {
  ClientDashboardPage,
  ClientDetailsPage,
  ClientHolidaysPage,
  ClientProcessesPage,
  ClientRosterPage,
} from "./pages/client";
import {
  ClientConflictsPage,
  CompanyConflictsPage,
  MyConflictsPage,
} from "./pages/conflicts";
import {
  ClientManagementPage,
  CompanyDashboardPage,
  EmployeeManagementPage,
  PodManagementPage,
  RuleManagementPage,
} from "./pages/company";
import { RosterDetailPage, RosterGeneratePage, RosterListPage } from "./pages/rosters";

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const result = await api.me();
      setMe(result);
      setError(null);
    } catch (cause) {
      setMe(null);
      const signedOut =
        cause instanceof ApiError &&
        /credentials were not provided/i.test(cause.message);
      setError(
        signedOut
          ? null
          : cause instanceof Error
            ? cause.message
            : "Unable to load your account.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const logout = useCallback(async () => {
    await api.logout();
    setMe(null);
    setError(null);
  }, []);

  if (loading) {
    return (
      <div className="content">
        <Spinner label="Loading account…" />
      </div>
    );
  }

  if (!me) {
    return <Login onSuccess={refresh} initialError={error} />;
  }

  const home = "/employee/dashboard";

  return (
    <AuthContext.Provider value={{ me, refresh, logout }}>
      <div className="app">
        <nav className="sidebar">
          <div className="brand">
            Smart Roster
            <div style={{ fontSize: "0.72rem", color: "#8fa4b5", fontWeight: 400 }}>
              {me.company.name}
            </div>
          </div>

          <div className="nav-section">
            <h3>Employee</h3>
            <NavLink to="/employee/dashboard">Dashboard</NavLink>
            <NavLink to="/employee/profile">My Profile</NavLink>
            <NavLink to="/employee/availability">My Availability</NavLink>
            <NavLink to="/employee/roster">My Roster</NavLink>
          </div>

          <div className="nav-section">
            <h3>Client</h3>
            <NavLink to="/client/dashboard">Client Dashboard</NavLink>
            <NavLink to="/client/details">Client Details</NavLink>
            <NavLink to="/client/processes">Processes &amp; Requirements</NavLink>
            <NavLink to="/client/holidays">Public Holidays</NavLink>
            <NavLink to="/client/roster">Client Roster</NavLink>
            <NavLink to="/client/conflicts">Client Conflicts</NavLink>
          </div>

          {me.can_manage && (
            <div className="nav-section">
              <h3>Company</h3>
              <NavLink to="/company/dashboard">Dashboard</NavLink>
              <NavLink to="/company/employees">Employees</NavLink>
              <NavLink to="/company/clients">Clients</NavLink>
              <NavLink to="/company/pods">Pods</NavLink>
              <NavLink to="/company/rules">Operating Rules</NavLink>
              <NavLink to="/company/rosters">Roster Management</NavLink>
              <NavLink to="/company/conflicts">Conflicts</NavLink>
            </div>
          )}
        </nav>

        <div className="main">
          <header className="topbar">
            <div>
              <strong>{me.employee.full_name}</strong>{" "}
              <span className="muted">
                {me.employee.employee_code} · {me.employee.role_display}
              </span>
            </div>
            <div style={{ display: "flex", gap: "0.75rem", alignItems: "center" }}>
              <span className="muted">{me.user.email}</span>
              <button type="button" className="secondary" onClick={() => void logout()}>
                Sign out
              </button>
            </div>
          </header>

          <main className="content">
            <Routes>
              <Route path="/employee" element={<Navigate to={home} replace />} />
              <Route path="/employee/dashboard" element={<EmployeeDashboardPage />} />
              <Route path="/employee/profile" element={<EmployeeProfilePage />} />
              <Route path="/employee/availability" element={<EmployeeAvailabilityPage />} />
              <Route path="/employee/roster" element={<EmployeeRosterPage />} />
              <Route path="/employee/conflicts" element={<MyConflictsPage />} />

              <Route path="/client" element={<Navigate to="/client/dashboard" replace />} />
              <Route path="/client/dashboard" element={<ClientDashboardPage />} />
              <Route path="/client/details" element={<ClientDetailsPage />} />
              <Route path="/client/processes" element={<ClientProcessesPage />} />
              <Route path="/client/holidays" element={<ClientHolidaysPage />} />
              <Route path="/client/roster" element={<ClientRosterPage />} />
              <Route path="/client/conflicts" element={<ClientConflictsPage />} />

              {me.can_manage && (
                <>
                  <Route path="/company" element={<Navigate to="/company/dashboard" replace />} />
                  <Route path="/company/dashboard" element={<CompanyDashboardPage />} />
                  <Route path="/company/employees" element={<EmployeeManagementPage />} />
                  <Route path="/company/clients" element={<ClientManagementPage />} />
                  <Route path="/company/pods" element={<PodManagementPage />} />
                  <Route path="/company/rules" element={<RuleManagementPage />} />
                  <Route path="/company/rosters" element={<RosterListPage />} />
                  <Route path="/company/rosters/generate" element={<RosterGeneratePage />} />
                  <Route path="/company/rosters/:id" element={<RosterDetailPage />} />
                  <Route path="/company/conflicts" element={<CompanyConflictsPage />} />
                </>
              )}

              <Route path="*" element={<Navigate to={home} replace />} />
            </Routes>
          </main>
        </div>
      </div>
    </AuthContext.Provider>
  );
}
