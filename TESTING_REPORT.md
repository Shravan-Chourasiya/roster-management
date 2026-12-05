# Smart Roster Management System — Testing Report

Date: 5 December 2026
Project root: `django_hello/`

## 1. Project overview

A Smart Roster Management System for a customer-experience company that staffs
multiple clients and processes. The application is split into an independent,
database-free scheduling module and a Django/React web application.

| Component | Location | Responsibility |
| --- | --- | --- |
| Domain models | `roster/models.py` | Eight tables: Company, Employee, Client, EmployeeHistory, ClientHistory, Pod, OperatingRule, Roster |
| Constraints contract | `SCHEDULING_CONSTRAINTS.md` | Hard (HC-1…HC-8) and soft (SC-1…SC-7) constraints |
| Data fetcher | `roster/services/data_fetcher.py` | Builds scheduling input from the ORM (company-scoped, fixed query count) |
| Alpha 1 scheduler | `roster/services/scheduling_algo.py` | Deterministic greedy allocation and conflict reporting |
| REST API | `roster/api/` | DRF viewsets, serializers, session authentication, company isolation |
| Frontend | `frontend/` | React 19 + TypeScript (Vite), three views, hash routing |
| Existing tests | `roster/tests.py`, `roster/test_scheduling_algo.py`, `roster/test_alpha1.py`, `roster/api/tests.py`, `frontend/src/api.test.ts` | Automated backend and frontend tests |

Implemented features: employee/client/pod/operating-rule CRUD, client process,
holiday and staffing JSON configuration, roster CRUD with filters, manual
per-day assignment edits, roster generation from the Alpha 1 scheduler with
conflict preview and save, employee self-service (profile, availability,
roster), client dashboards/roster and a company dashboard.

## 2. Testing environment

| Item | Value |
| --- | --- |
| OS | Windows 11 (Git Bash) |
| Python | 3.12 (uv-managed `.venv`) |
| Django | 6.1.4 |
| Django REST Framework | 3.18.3 |
| Database driver | psycopg 3.3.9 |
| Database under test | Supabase PostgreSQL through the session pooler; Django test database `test_postgres` |
| Frontend | React 19.3, TypeScript 7.0.2, Vite 8.4.1, Vitest |
| Node | 24.19.0 / npm 11.4.2 |

Commands used:

```bash
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run python -m unittest roster.test_alpha1 -v
uv run python -m unittest roster.test_scheduling_algo -v
uv run python manage.py test roster --keepdb
cd frontend && npm test && npm run build
```

`--keepdb` is used because the Supabase test database cannot always be dropped
while other pooled sessions are open (`database "test_postgres" is being
accessed by other users`). Tests never run against the application database.

## 3. Algorithm testing (Alpha 1)

The algorithm was tested without Django or Supabase using hand-built input
dictionaries in the exact shape produced by `get_schedule_input()`.
`roster/test_alpha1.py` adds **70 tests**, and every test also passes an
independent hard-constraint validator (company ownership, schedulable status,
process eligibility, weekly off, leave, shift/availability fit, operating
calendar, one assignment per day, consecutive-day cap, and conflict counts).

### A. Basic allocation

| Test case | Expected | Actual | Status |
| --- | --- | --- | --- |
| One client, one employee (Mon–Fri) | 22 working days, no conflicts | 22, none | Pass |
| One client requires 2 employees | Both work 22 days | Both 22 | Pass |
| Two clients on the same date | Two distinct assignments | 2, distinct clients | Pass |
| One client, two processes | Both processes staffed | voice + email | Pass |
| Different headcount per process (2 / 1) | 2 voice + 1 email per day | Exact | Pass |
| Multiple operational dates in a month | 22 working + 4 weekly-off days | 26 entries, 22 working | Pass |
| Same employee, different clients on different dates | No same-day overlap | Disjoint day sets | Pass |

### B. Employee eligibility

| Test case | Expected | Actual | Status |
| --- | --- | --- | --- |
| Active employee | Allocated | Allocated | Pass |
| On leave / resigned / terminated | Never allocated, conflict reason states status | No assignments, reason `employment status` | Pass |
| Employee assigned to another process | Excluded | Excluded, reason names the process | Pass |
| Generalist (`current_process` empty) | Can serve multiple processes on different dates | voice Monday, email Tuesday | Pass |
| Employee from another company | Excluded | `different company` | Pass |
| Inactive client in hand-built input | Not staffed | No assignments, no requirements | Pass |
| `process_eligibility()` helper | Empty process = any; mismatched = ineligible | Matches | Pass |

### C. Availability

| Test case | Expected | Actual | Status |
| --- | --- | --- | --- |
| Available employee | Allocated | 22 days | Pass |
| Weekly off (Sunday) | Never scheduled; 27 of 31 days with all-day operation | 27 working, 4 `weekly_off` entries | Pass |
| Single-date leave (`unavailability`) | Date skipped, conflict mentions approved leave | 21 days, reason `approved leave` | Pass |
| Three-date leave range | All three skipped | 19 days | Pass |
| Shift outside availability (12:00 start) | Excluded, reason mentions availability | 0 assignments | Pass |
| No availability window | No time restriction | 22 days | Pass |

### D. Double-booking

| Test case | Expected | Actual | Status |
| --- | --- | --- | --- |
| One employee eligible for two clients | At most one assignment per day; second client conflict | One assignment, conflict `already assigned` | Pass |
| Employee already used by earlier process | Excluded from the later process that day | Conflict with `already assigned` | Pass |
| Different clients on different dates | No false conflicts; 8 assignments | 8, no conflicts | Pass |
| Two clients with two employees | Both staffed, no interference | 2 assignments/day, clean | Pass |

### E. Operating calendar

| Test case | Expected | Actual | Status |
| --- | --- | --- | --- |
| Mon–Fri | No weekend staffing | 22 days, all weekdays | Pass |
| Every day incl. Sunday (`sunday_operational`) | 31 days | 31 | Pass |
| `sunday_operational = false` | No Sundays | 27 days | Pass |
| Public holiday closed | Holiday skipped | 21 days | Pass |
| Public holiday operational | Holiday staffed, `is_public_holiday = true` | 22 days, flag true | Pass |
| Two processes, different calendars | 27 vs 22 days | 27 / 22 | Pass |
| Closed date | No requirement and no conflict | None | Pass |

### F. Staffing gaps

| Test case | Expected | Actual | Status |
| --- | --- | --- | --- |
| 3 required, 3 available | 66 filled, 0 unfilled | Exact | Pass |
| 3 required, 2 available | 44 filled, 22 unfilled; each conflict `(3, 2, 1)` | Exact | Pass |
| No eligible employees | `(1, 0, 1)`, explanation of exclusions | Exact | Pass |
| Zero employees at all | `no eligible employees for this process` | Exact | Pass |
| One unavailable, enough remaining | Requirement still met | 2 assigned, no conflict | Pass |
| All eligible unavailable | `(2, 0, 2)` on that date only | Exact | Pass |
| Gap must not use ineligible staff | Only the eligible employee assigned; 22 unfilled | Exact | Pass |
| Summary consistency | filled + unfilled = requirement slots | 22 + 44 = 66 | Pass |

### G. Mandatory rest / consecutive days (HC-5)

| Test case | Expected | Actual | Status |
| --- | --- | --- | --- |
| Cap of 2 with no weekly off | No run longer than 2; blocked days reported | Longest run 2, conflicts mention consecutive days | Pass |
| Weekly off Sunday | Runs never exceed 6 | Longest 6 | Pass |
| Rule without a cap | No invented limit | 31 consecutive days | Pass |

### H. Realistic dataset (32 employees, 6 clients, 7 processes, 3 pods)

The dataset contains dedicated agents, generalists, weekly offs spread across
all seven days, three leave records, multi-process clients, calendars from
Mon–Fri to all-week, a public holiday with holiday operation enabled, shared
process codes across clients, and a 3-person requirement served by fewer
employees.

| Check | Expected | Actual | Status |
| --- | --- | --- | --- |
| ≥ 30 employees | Dataset threshold | 32 | Pass |
| Every hard constraint | Validator finds no violation | No violation | Pass |
| No double-booking | One assignment per employee/date | None found | Pass |
| Gaps reported accurately | Conflict required/allocated/missing match | Match | Pass |
| Summary totals | filled + unfilled = slots | Equal | Pass |
| Every client staffed | All client IDs appear | 6/6 | Pass |
| Output structure | JSON-serialisable, required keys | Passes `json.dumps` | Pass |
| Determinism | Two runs identical | Identical assignments/conflicts/summary | Pass |

### I. Input and output validation

| Test case | Expected | Actual | Status |
| --- | --- | --- | --- |
| Non-dict input | `ValueError` | Yes | Pass |
| Missing required key | `ValueError` naming the key | Yes | Pass |
| Missing period key / invalid date / inverted range | `ValueError` | Yes | Pass |
| Non-list collections | `ValueError` | Yes | Pass |
| Empty employees + clients | Empty roster, zero slots | Yes | Pass |
| Client without processes | No requirements, no conflicts | Yes | Pass |
| Missing optional keys | Generation succeeds | Yes | Pass |
| Empty staffing requirements | Falls back to rule minimum | 44 slots | Pass |
| Malformed process JSON | `ValueError` (was silently skipped — fixed) | Yes | Pass |
| Invalid operating weekdays (9) | `ValueError` (was silently treated as closed — fixed) | Yes | Pass |
| Existing roster in input | Reported as `replaced_roster_id` | Yes | Pass |
| Final output | JSON serialisable | Yes | Pass |

### J. Helper functions

`find_operating_rule` specificity, `required_headcount` max-of-minimums,
`is_operational_day` (weekday/Sunday/holiday), `get_period_dates`
(inclusive/inverted), `process_eligibility` and `unavailability_reason` are
covered by 5 tests — all pass.

## 4. Test summary

| Suite | Tests | Passed | Failed | Skipped |
| --- | --- | --- | --- | --- |
| Alpha 1 algorithm (`roster.test_alpha1`) | 70 | 70 | 0 | 0 |
| Alpha 1 legacy suite (`roster.test_scheduling_algo`) | 18 | 18 | 0 | 0 |
| Data fetcher (`roster.tests`) | 22 | 22 | 0 | 0 |
| Django REST API (`roster.api.tests`) | 33 | 33 | 0 | 0 |
| **Backend total** | **143** | **143** | **0** | **0** |
| Frontend unit tests (Vitest) | 4 | 4 | 0 | 0 |
| Browser smoke flows | 12 | 12 | 0 | 0 |

Blocked tests: none. The approved-leave hard constraint has no table yet, so it
was tested through the documented optional `unavailability` input rather than
through the database.

`manage.py check` reports no issues; `makemigrations --check` reports no
changes (no schema drift).

## 5. API testing

33 DRF tests exercise the endpoints with real database writes and read the
responses and stored data back.

| Area | Covered |
| --- | --- |
| Authentication | Anonymous rejection, login/logout, bad password, unlinked account message, self profile scoping |
| Employees | List scoping (employee sees only self), manager create, missing fields, foreign client/pod references, company isolation, self profile/availability edits, availability window validation, deactivation instead of deletion |
| Clients | CRUD, process JSON update + operating-rule sync, invalid operating days, holidays replace/validation, agent cannot modify, dashboard and cross-company 404 |
| Pods | Create/update, lead assignment, member replacement, foreign employee rejection |
| Operating rules | Create/duplicate rejection, invalid weekdays, cross-company invisibility |
| Rosters | Generate preview (algorithm version, assignments, conflicts), save, duplicate month 400, filters by month/client, manual assignment edit, invalid client 400, delete, employee roster read, client roster rows, metadata conflict preservation |
| Dashboards | Company statistics, manager-only access, client upcoming operational dates |

Roster generation integration is verified: the endpoint calls
`get_schedule_input(company, month, year)`, passes the result to
`generate_roster`, returns summary/conflicts/assignments, and saving persists
`assignments` and `metadata.conflicts` unchanged.

## 6. Frontend testing

Browser checks were performed manually against the running Vite dev server
(`http://127.0.0.1:5173`) with the seeded demo accounts, using the Playwright
browser panel.

| Flow | Result |
| --- | --- |
| Sign in as manager; session persists across reloads | Pass |
| Employee dashboard (info, assignment, pod, roster summary, upcoming days) | Pass |
| Employee "My Roster" shows working days and weekly offs from the saved roster | Pass |
| Company employees: create employee; row appears | Pass |
| Duplicate employee code: backend error displayed in banner | Pass |
| Create client; row appears; processes page opens for that client | Pass |
| Processes: add process with headcount and operating days; save → `PUT 200`; operating rule created (verified in the database) | Pass |
| Company dashboard, pods, operating rules, client dashboard and client roster pages load with data | Pass |
| Roster generation flow (generate → summary + 9 conflicts → save → detail) — verified in the previous session | Pass |
| Manual day assignment edit → `POST …/assignment/` → cell updated and success banner | Pass |
| Navigation between Employee, Client and Company sections; Company section hidden for agent accounts | Pass |
| Sign out returns to the login page | Pass |

Frontend unit tests cover API error rendering, including DRF field errors and
the `__all__` model-wide error key.

Not exercised through the browser (covered instead by API tests): holiday
editor submit, pod create/members submit, operating-rule create, employee
edit/deactivate, agent profile and availability submit. These were not
click-through verified, only API-verified.

## 7. Bugs discovered and fixes

### 7.1 HC-5 consecutive-day cap was never enforced

- **Problem:** `OperatingRule.max_consecutive_working_days` was documented as a
  hard constraint but the allocator ignored it. With a rule capping work at 2
  days, an employee could be assigned 31 consecutive days.
- **Fix:** the allocator now tracks each employee's current streak (reset by any
  gap) and excludes a candidate whose next assignment would exceed the rule's
  cap, reporting a conflict (`would exceed N consecutive working days`).
- **Verification:** `ConsecutiveDaysTests` (3 tests) and the realistic-dataset
  validator assert no run exceeds the rule cap; the full 143-test suite passes.

### 7.2 Malformed process configuration was silently ignored

- **Problem:** a client process entry without a `code` was skipped with no
  requirement and no warning, and invalid `operating_weekdays` (e.g. `9`) made
  the client silently non-operational.
- **Fix:** `_validate_input` now rejects malformed process entries, missing
  client/employee identifiers, non-list collections and invalid weekday values
  with a clear `ValueError` (the API turns this into HTTP 400).
- **Verification:** `InputValidationTests` (malformed process, invalid weekday,
  non-list collection) pass, plus the generation endpoint test.

### 7.3 Inactive clients could be staffed from hand-built input

- **Problem:** the allocator trusted its input and would staff a client with
  `is_active = false`; HC-2 requires inactive clients never to be staffed.
  The fetcher filters them, so this only affected other callers, but the
  algorithm contract should hold on its own.
- **Fix:** inactive clients are skipped in `allocate_roster`.
- **Verification:** `test_inactive_client_is_not_staffed` (no assignments, no
  requirements, no conflicts).

### 7.4 Supabase session pooler exhaustion returned HTTP 500

- **Problem:** `CONN_MAX_AGE` defaulted to 60 seconds. The threaded development
  server keeps one connection per thread, so after a few requests Supabase's
  session pooler (`pool_size: 15`) refused new clients and requests failed with
  `EMAXCONNSESSION`.
- **Fix:** default `CONN_MAX_AGE` is now `0` (close after each request), with a
  comment explaining the pool limit. The local `.env` was updated to match.
- **Verification:** server restarted with no stale connections; `/api/auth/me/`
  answers again; subsequent client/process/roster requests return 200.

### 7.5 Raw `__all__` key leaked into form errors

- **Problem:** DRF returned model-wide validation errors under `__all__`, and the
  frontend displayed `__all__: Employee with this Company and Employee code
  already exists.`
- **Fix:** the API error formatter treats `__all__` like `non_field_errors` and
  shows only the message.
- **Verification:** new Vitest test; 4/4 frontend tests pass.

No hard constraint was weakened to make a test pass. Two initial test
expectations (weekly-off entries in the day map, and the default 6-day cap in an
"all days" fixture) were corrected because the algorithm's behaviour was right.

## 8. Known limitations

1. **Weekly off is treated as hard unavailability.** `SCHEDULING_CONSTRAINTS.md`
   SC-1 describes it as a preference and HC-5 requires a rest day in every
   seven-day window. Alpha 1 is stricter: it will report a gap rather than
   schedule an employee on their configured weekly off. This is safe (no hard
   constraint is violated) but may under-fill a client that could legally be
   covered.
2. **No leave table.** Approved leave is a hard constraint in the document but
   has no schema support; it is accepted through the optional `unavailability`
   input only, and the data fetcher does not supply it.
3. **Process eligibility is coarse.** It is derived from `current_process`
   (`role` is not interpreted). An employee with no process is a generalist; the
   current client is not used as an eligibility filter, so two clients sharing a
   process code can share staff (still one assignment per day).
4. **Rule minimum is applied per process.** A client-wide rule with
   `min_staff_per_day = 3` and two processes requires 3 staff for each process.
   Process-specific rules (as created by the UI) avoid this.
5. **No soft constraints are optimised.** No scoring, fairness, weekend spread,
   continuity or workload balancing beyond "least assigned first, then employee
   code". Per the brief this is Alpha 1 scope, not a defect.
6. **No shift model beyond one assignment per day.** Shift start/end are stored
   on the assignment and checked against availability, but overlapping-shift
   logic is not modelled.
7. **Process `required_employees` / `operating_days` in the client JSON reach
   scheduling only through the synchronised `OperatingRule`.** The API syncs
   them when the Processes page saves; direct ORM/admin edits to the client JSON
   alone would not change the generated roster.
8. **No pagination** on list endpoints; acceptable for assessment-sized data.

## 9. Conclusion

The Alpha 1 scheduler passes 88 dedicated algorithm tests (70 new + 18
existing) covering allocation, eligibility, availability/leave, double-booking,
operating calendars, staffing gaps, consecutive-day limits, a 32-employee
realistic dataset and input validation. The data fetcher, 33 API tests and the
frontend build/unit tests also pass, and the main browser flows were exercised
manually.

Genuine defects found during testing were fixed (consecutive-day enforcement,
input validation, inactive-client guard, database connection exhaustion,
frontend error formatting) and re-verified. No blocker remains for the
assessment scope; the limitations listed above are intentional Alpha 1
boundaries or documented schema gaps (leave data, soft-constraint optimisation,
per-client process eligibility).
