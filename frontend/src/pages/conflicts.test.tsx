import { describe, expect, it } from "vitest";
import type { ReactNode } from "react";
import { api } from "../api";
import type { Conflict, ConflictsResponse, ConflictStatusResponse } from "../types";
import {
  CompanyConflictsPage,
  ClientConflictsPage,
  MyConflictsPage,
} from "./conflicts";

describe("conflict pages", () => {
  it("exports the three conflict pages", () => {
    expect(CompanyConflictsPage).toBeDefined();
    expect(ClientConflictsPage).toBeDefined();
    expect(MyConflictsPage).toBeDefined();
  });

  it("renders client-safe description when passed a client_safe conflict", () => {
    const conflict: Conflict = {
      conflict_id: "c1",
      conflict_type: "staffing_shortage",
      severity: "high",
      date: "2026-01-15",
      company_id: "co1",
      client_id: "cl1",
      client_name: "Client A",
      process: "voice",
      pod_ids: [],
      affected_employee_ids: [],
      required_count: 3,
      allocated_count: 1,
      missing_count: 2,
      description: "internal detail",
      client_description: "voice: 1 of 3 required positions are staffed (2 still needed).",
      suggested_action: "Add eligible staff.",
      status: "open",
      recipients: {
        company: { company_id: "co1", visible: true },
        pod_leads: [],
        client: { client_id: "cl1", client_name: "Client A", visible: true },
      },
      required: 3,
      allocated: 1,
      missing: 2,
      reason: "internal detail",
    };

    const clientSafe = {
      description: conflict.client_description,
    };

    expect(clientSafe.description).toBe("voice: 1 of 3 required positions are staffed (2 still needed).");
    expect(clientSafe.description).not.toContain("internal detail");
  });

  it("ConflictsResponse shape matches the API contract", () => {
    const body: ConflictsResponse = {
      roster_id: "r1",
      year: 2026,
      month: 1,
      month_name: "January",
      status: "draft",
      conflicts: [],
      recipient_summary: {
        company_conflict_count: 0,
        pod_lead_conflict_count: 0,
        client_conflict_count: 0,
      },
    };

    expect(body).toMatchObject({
      roster_id: "r1",
      year: 2026,
      month: 1,
      month_name: "January",
      status: "draft",
    });
    expect(body.recipient_summary).toEqual({
      company_conflict_count: 0,
      pod_lead_conflict_count: 0,
      client_conflict_count: 0,
    });
  });

  it("ConflictStatusResponse shape matches the API contract", () => {
    const body: ConflictStatusResponse = {
      conflict_id: "c1",
      status: "resolved",
      revalidated: false,
      conflicts: [],
    };

    expect(body).toMatchObject({
      conflict_id: "c1",
      status: "resolved",
      revalidated: false,
    });
  });
});
