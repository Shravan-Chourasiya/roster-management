# Smart Roster Management System — Django + Supabase

Django 6.1 project running on Supabase PostgreSQL. The `/` page is a small demo
form (`core.TestRecord`); the domain schema lives in the `roster` app.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (manages the virtualenv and dependencies)

## Environment variables

Copy `.env.example` to `.env` and fill in the values. `.env` is git-ignored.

| Variable | Required | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | yes | Django signing key (generate a fresh one for real deployments) |
| `DJANGO_DEBUG` | no | `true` for local development (default) |
| `DJANGO_ALLOWED_HOSTS` | no | Comma-separated hosts, default `127.0.0.1,localhost` |
| `DATABASE_SESSION_POOLER` | yes | Supabase session-pooler URI: `postgresql://postgres.<project-ref>:<password>@aws-1-<region>.pooler.supabase.com:5432/postgres` |
| `DATABASE_URL` | no | Direct-connection URI, used only if the pooler variable is unset |
| `DB_NAME` | no | Database name; empty uses the one in the URI. Keep `postgres` so tables appear in the Supabase dashboard |
| `DB_CONN_MAX_AGE` | no | Persistent connection lifetime in seconds (default `60`) |
| `DB_SSLMODE` | no | TLS mode (default `require`) |

The session pooler is required when the project's direct host
(`db.<ref>.supabase.co`) resolves to IPv6 only.

## First-time setup

```bash
uv sync                                   # create .venv and install dependencies
cp .env.example .env                      # then edit DATABASE_SESSION_POOLER
uv run python manage.py create_db         # creates DB_NAME if it does not exist
uv run python manage.py migrate           # applies core + roster migrations
```

## Run the server

```bash
uv run python manage.py runserver 127.0.0.1:8000
```

Open <http://127.0.0.1:8000/>. Useful checks:

```bash
uv run python manage.py check             # configuration / model checks
uv run python manage.py makemigrations    # after editing models
uv run python manage.py migrate           # apply new migrations
```

## Apps

| App | Contents |
|---|---|
| `config` | settings, root URLconf, WSGI/ASGI entry points |
| `core` | demo home page, `TestRecord` model and form |
| `roster` | domain models: `Company`, `Employee`, `Client`, `EmployeeHistory`, `ClientHistory`, `Pod`, `OperatingRule`, `Roster` |

## Notes

- The Supabase Table Editor and SQL Editor only show the default `postgres`
  database; a custom `DB_NAME` creates a separate database that is invisible
  there.
- JSON column formats are documented in the `roster/models.py` docstrings and
  validated in each model's `clean()`.

## Web application (React + Django REST Framework)

### Backend

```bash
uv run python manage.py migrate
uv run python manage.py seed_demo --manager-password <password> --agent-password <password>   # optional demo data
uv run python manage.py runserver 127.0.0.1:8000
```

The API is mounted at `/api/`. DRF uses Django session authentication (existing
`auth_user` table, no new tables or tokens); the frontend sends the session
cookie and the CSRF token from `/api/auth/csrf/`. An account is mapped to an
employee by matching the account email to `Employee.email`; manager/pod-lead
roles (or `is_staff`) can manage company data.

Limitation: this project does not yet verify Supabase Auth JWTs in Django, so
role mapping comes from the `Employee` record. The smallest compatible fix is a
custom DRF authentication class that validates the Supabase access token and
resolves the employee from its email/`sub` claim — no schema change required.

### Frontend

```bash
cd frontend
npm install
npm run dev      # http://127.0.0.1:5173, proxies /api to 127.0.0.1:8000
npm run build    # typecheck + production bundle
npm test         # vitest unit tests
```

Pages (hash routes): `#/employee/{dashboard,profile,availability,roster}`,
`#/client/{dashboard,details,processes,holidays,roster}?client=<id>`,
`#/company/{dashboard,employees,clients,pods,rules,rosters}`,
`#/company/rosters/generate`, `#/company/rosters/<id>`.

## Deploy to Render (one web service)

`render.yaml` deploys the React frontend and Django API together as one Render
web service. The build installs the frontend dependencies, builds `frontend/dist`,
runs migrations, and collects Django static files. Django then serves the
compiled React application and `/api/` from the same origin, so no CORS or
separate frontend URL is required.

1. Push this repository to GitHub, GitLab, or Bitbucket.
2. In Render, create a **Blueprint** from the repository. It creates one web
   service named `django-roster`.
3. When prompted, set `DATABASE_URL` to the PostgreSQL connection string. For
   the existing Supabase setup, use its session-pooler URI. Render generates
   `DJANGO_SECRET_KEY` automatically.
4. Deploy. The service URL is added to Django's allowed hosts and CSRF trusted
   origins automatically through Render's `RENDER_EXTERNAL_HOSTNAME` variable.

For a custom domain, add its hostname to `DJANGO_ALLOWED_HOSTS` and its full
`https://` origin to `CSRF_TRUSTED_ORIGINS` in the Render dashboard, separated
by commas. Do not add a trailing slash to an origin.

### API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/auth/csrf/` | Issue CSRF cookie |
| POST | `/api/auth/login/`, `/api/auth/logout/` | Session sign in/out |
| GET | `/api/auth/me/` | Current employee, company, permissions |
| GET/PATCH | `/api/me/profile/` | Own profile (name, phone) |
| GET/PATCH | `/api/me/availability/` | Own weekly off and hours |
| GET | `/api/me/roster/?month=&year=` | Own roster entries |
| GET/PATCH | `/api/companies/current/` | Company record |
| GET | `/api/dashboard/company/` | Company statistics |
| GET | `/api/dashboard/clients/<id>/` | Client dashboard |
| GET/POST | `/api/employees/` | List (company scope) / create |
| GET/PATCH/DELETE | `/api/employees/<id>/` | Retrieve / update / deactivate |
| GET/PATCH | `/api/employees/<id>/availability/` | Availability (self or manager) |
| GET/POST | `/api/clients/` | List / create |
| GET/PATCH/DELETE | `/api/clients/<id>/` | Retrieve / update / deactivate |
| GET/PUT | `/api/clients/<id>/processes/` | Processes JSON (+ operating rule sync) |
| GET/PUT | `/api/clients/<id>/holidays/` | Public holidays JSON |
| GET | `/api/clients/<id>/roster/?month=&year=&date=&process=` | Client roster rows |
| GET/POST | `/api/pods/`, `/api/pods/<id>/` | Pod CRUD |
| PUT | `/api/pods/<id>/members/` | Replace pod membership |
| GET/POST | `/api/operating-rules/` | List / create rules |
| GET/PATCH/DELETE | `/api/operating-rules/<id>/` | Rule CRUD |
| GET/POST | `/api/rosters/?month=&year=&client=&status=` | List / create rosters |
| GET/PATCH/DELETE | `/api/rosters/<id>/` | Retrieve / update / delete |
| POST | `/api/rosters/generate/` | Alpha-1 preview with conflicts |
| POST | `/api/rosters/<id>/assignment/` | Set or clear one employee/day |
