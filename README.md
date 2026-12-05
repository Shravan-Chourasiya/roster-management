# Smart Roster Management System

A React and Django REST Framework application for generating and reviewing
monthly support rosters. Here, a **brand** is represented by a `Client`. The
design answers below describe the current implementation and its known limits.

## Design questions and answers

### 1. How did you model employees, brands, processes, pods and their relationships?

`Company` is the tenant boundary. It has employees, clients (brands), pods,
operating rules and monthly rosters. A client stores its processes, holidays
and staffing settings as validated JSON. An employee belongs to a company, may
belong to one pod, and records availability, weekly off, a current
client/process, and client-process assignments. A pod groups employees and may
have an employee lead. Operating rules apply company-wide or to a client and
process; roster assignments are stored by employee and date. Employee and
client history models record changes.

Process eligibility is currently coarse: the scheduler checks an employee's
`current_process` (or allows any process if it is blank); it does not use the
stored assignment list as an eligibility map.

### 2. How does your system generate a roster and determine whether it satisfies the required constraints?

The API gathers a company-month snapshot, then the deterministic scheduler
iterates operating dates, clients and processes. It calculates each process's
required headcount from its configured minimum and operating rule, then filters
out ineligible or inactive employees, weekly offs, shifts outside availability,
same-day assignments and employees over the consecutive-day limit. Optional
date-specific unavailability is also supported by the scheduler.

Candidates are ranked by current workload, weekend/holiday workload,
client/process continuity, current work streak, and employee code. A second
pass validates assignments; invalid ones are removed and reported in structured
conflicts. The API returns a preview, which a manager can review and save as a
draft.

### 3. How did you handle the difference between single-resource brands and brands with multiple employees?

There is no separate brand type. A requirement of one uses the same allocation
logic as a larger per-process requirement: the scheduler assigns up to the
configured number of distinct eligible employees. An employee can receive
only one assignment per date. If the requirement cannot be filled, the gap is
reported rather than bypassing a constraint.

### 4. What happens when an employee manages all processes for a brand but is unavailable on a required working day?

The scheduler leaves the position unfilled and reports a conflict with
required, allocated and missing counts and a suggested action. It will not
break availability, weekly-off, eligibility or assignment rules to fill the
slot. Managers can arrange backup coverage or change the requirement.

**Known limitation:** the scheduler accepts date-specific unavailability, but
normal roster generation does not convert saved `Employee.planned_leaves` into
that input. The revalidation endpoint records a leave and attempts validation;
connecting saved leave to generation remains unfinished.

### 5. How does your system handle conflicting requirements or insufficient staffing?

Hard constraints take precedence over coverage targets and preferences. Any
unfilled positions and configuration conflicts are returned as structured,
deduplicated conflicts with details such as date, client/process, severity,
counts, cause and suggested action. Resolving a conflict changes its status; it
does not automatically reallocate staff.

### 6. Which parts of the process did you automate, and which did you leave under human control? Why?

The system automates candidate selection, roster preview generation,
constraint validation and conflict reporting. Managers set up processes,
staffing and operating rules; they review previews, make manual changes and
decide how to address conflicts. Generation does not publish a roster
automatically: the interface saves reviewed output as a draft.

### 7. If the company doubled its team and brand count, what would you change about your solution?

The fetcher already uses a fixed, small set of queries per company-month, but
allocation runs in memory. I would first normalize employee-to-client/process
assignments into an indexed table, move generation to background jobs with
progress and retries, and add performance monitoring. Roster versioning and
more advanced global optimization could follow if operational needs justify
them.

### 8. If you had one additional week to work on this, what would you improve first?

I would complete the leave workflow: translate approved `planned_leaves` into
scheduler unavailability, revalidate affected assignments after leave or
manual edits, and suggest replacements only when they pass the same checks.
This closes the gap between saved leave data and roster generation before
adding more complex optimization.

## Run locally

Requirements: Python 3.12+, `uv`, Node.js and a PostgreSQL connection. Copy
`.env.example` to `.env` and set `DATABASE_SESSION_POOLER` (or `DATABASE_URL`)
and `DJANGO_SECRET_KEY`.

```powershell
uv sync
uv run python manage.py migrate
uv run python manage.py seed_demo --manager-password <password> --agent-password <password>
uv run python manage.py runserver 127.0.0.1:8000
```

In another terminal:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open <http://127.0.0.1:5173/>. Vite proxies `/api/` to Django. For deployment,
see [render.yaml](./render.yaml).
