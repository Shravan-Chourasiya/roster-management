# Demo Credentials — Smart Roster Management

Seeded demo data for **Demo Support Co** on Supabase PostgreSQL.
All passwords were reset to a known demo value for showcase use.

## Roles and credentials

| Role | Email / Username | Password | Employee / Note |
|---|---|---|---|
| Company admin (manager) | manager@demo.test | Demo@2026 | EMP-001 Maya Manager; Django `is_staff=True`; `can_manage` on every company endpoint |
| Pod lead | neha@demo.test | Demo@2026 | EMP-007 Neha Kapoor; Pod Lead of Pod Beta; assigned to Acme Retail / cs |
| Employee (agent) | agent@demo.test | Demo@2026 | EMP-002 Arun Agent; Pod Alpha; assigned to Acme Retail / cs |
| Client (Acme Retail) | — | — | client_code=ACME; id `bcd69862-6bd3-4ea5-b8b8-34fa9ed90959`; no separate login — client-facing views are reached through the manager account |

## How the client view works

There is no separate client login. Client-facing pages (client dashboard, client roster, client-safe conflicts) are reached from the manager account's **Client** nav section. The client-scoped conflict endpoint strips internal fields (employee ids, pod structure, routing metadata) so a client sees only date, client, process, counts, description, suggested action, and status.

## Company admin note

`manager@demo.test` is the only seeded admin. It carries both Django `is_staff=True` and the `manager` employee role, which together grant `can_manage` across company-scoped endpoints (employees, clients, pods, operating rules, rosters, conflicts, manual assignment edits). Django superuser is not used for role mapping — see the README note about Supabase JWT verification being a future fix.

## Full seeded snapshot (context)

- **Company:** Demo Support Co — `f49a7ea3-80c2-4fd1-bc73-a4a53a31b5c6`, ops@demo.test, Asia/Kolkata
- **Employees (11):** EMP-001 Maya Manager (manager, Pod Alpha lead, ACME/cs, Friday off), EMP-002 Arun Agent (ACME/cs, Sunday off), EMP-003 Priya Shah (senior_agent, ACME/cs, Saturday off), EMP-004 Rahul Verma (agent, ACME/acc, Monday off), EMP-005 Isha Nair (agent, NOVA/retention, Wednesday off), EMP-006 Karan Mehta (qa_analyst, NOVA/ndr, Sunday off), EMP-007 Neha Kapoor (pod_lead, Pod Beta lead, ACME/cs, Tuesday off), EMP-008 Vikram Singh (agent, ACME/cs, Thursday off), EMP-009 Ananya Iyer (agent, VERTEX/email, Saturday off, availability 14:00–18:00), EMP-010 Rohit Das (agent, EVEREST/voice, Monday off), EMP-011 Sara Khan (senior_agent, generalist, no current client, Sunday off)
- **Clients (7, 6 active):** ACME Acme Retail (D2C Retail), EVEREST Everest Travel (Travel), NOVA Nova Wellness (Health & Wellness), ORBIT Orbit Electronics (Consumer Electronics), PULSE Pulse Fitness (Fitness), VERTEX Vertex Fintech (Financial Services), DORMANT Dormant Logistics (inactive)
- **Pods:** Pod Alpha (lead Maya/EMP-001), Pod Beta (lead Neha/EMP-007)

## How to reset the passwords

If the demo passwords ever need resetting again, run from `django_hello/`:

```bash
uv run python manage.py shell -c "
from django.contrib.auth import get_user_model
User = get_user_model()
for u in User.objects.filter(email__in=['manager@demo.test','agent@demo.test','neha@demo.test']):
    u.set_password('Demo@2026')
    u.save()
    print('reset', u.email)
"
```

The two accounts used for the login-page demo are `manager@demo.test` and `agent@demo.test`; `neha@demo.test` (pod lead) is included for completeness but was not used in the recorded demo flow.
