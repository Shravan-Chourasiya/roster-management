# Git commands — Smart Roster Management System

Repository root: `django_hello/` (the folder that contains `manage.py`).

Run every command from that folder:

```bash
cd django_hello
```

## 0. Identity (only if not already configured)

Do not copy someone else's identity. Use your own name and email, or the same
values already configured globally.

```bash
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

Check what is configured:

```bash
git config --global user.name
git config --global user.email
```

## 1. Initialise the repository (only if `.git` does not exist)

The repository was **not** present before this task; it was initialised with:

```bash
git init -b main
```

If you are starting from this prepared state, skip this step — do not run
`git init` again inside an existing repository.

## 2. Verify `.gitignore` before the first commit

`.gitignore` excludes `.env`, `.venv/`, `__pycache__/`, `*.pyc`, `*.log`,
`staticfiles/`, `frontend/node_modules/`, `frontend/dist/`, IDE folders and
local database files. `.env.example` is intentionally tracked (placeholders
only).

```bash
git status --short
git check-ignore -v .env frontend/node_modules .venv
```

Confirm `.env` appears in the ignored output and **not** in `git status`.

## 3. Stage and commit each deliverable separately

### Commit 1 — Django models and database migrations

```bash
git add .gitignore .env.example manage.py pyproject.toml uv.lock \
  config/__init__.py config/asgi.py config/settings.py config/wsgi.py \
  core/ roster/__init__.py roster/apps.py roster/admin.py roster/models.py \
  roster/migrations/ roster/views.py \
  static/ templates/ README.md
git commit -m "feat(db): add roster management schema"
```

### Commit 2 — Scheduling constraints documentation

```bash
git add SCHEDULING_CONSTRAINTS.md
git commit -m "docs: define scheduling constraints"
```

### Commit 3 — Scheduling data fetcher

```bash
git add roster/services/__init__.py roster/services/data_fetcher.py
git commit -m "feat(scheduler): add scheduling data fetcher"
```

### Commit 4 — Alpha 1 scheduling algorithm

```bash
git add roster/services/scheduling_algo.py
git commit -m "feat(scheduler): add alpha roster generator"
```

### Commit 5 — Website pages and Django APIs

```bash
git add config/urls.py roster/api/ \
  roster/management/commands/seed_demo.py \
  frontend/index.html frontend/package.json frontend/package-lock.json \
  frontend/tsconfig.json frontend/vite.config.ts frontend/src/
git commit -m "feat(web): add employee client and company views"
```

### Commit 6 — Tests and testing report

```bash
git add roster/tests.py roster/test_scheduling_algo.py roster/test_alpha1.py \
  roster/api/tests.py frontend/src/api.test.ts \
  TESTING_REPORT.md GIT_COMMANDS.md
git commit -m "test: add scheduling tests and testing report"
```

The commands above were executed and all six commits exist on `main`.

## 4. Verify the result

```bash
git status
git log --oneline --decorate --stat -6
git ls-files | head -40
git ls-files | grep -E "^\.env$|node_modules|\.venv|dist/"   # must print nothing
```

Optional checks:

```bash
git show --stat HEAD
git diff --stat HEAD~6..HEAD
```

## 5. Notes

- Never commit `.env`, Supabase keys or database dumps.
- No remote was configured and nothing was pushed. Publish only with explicit
  authorisation, then:
  ```bash
  git remote add origin <your-repository-url>
  git push -u origin main
  ```
- Do not rewrite history or force-push an existing repository.
