# Project Resource & Timesheet Management System

A small web application for a consulting firm. Administrators manage consultants and
projects, Project Managers assign consultants and approve timesheets, and Consultants
record and submit their weekly hours.

It is built with Django 5.2 and has two separate interfaces:

- **Server-rendered web pages** (Django templates + Bootstrap 5) for people.
- **A versioned REST integration API** (Django REST Framework) for external systems.

Both interfaces call the same service layer, so business rules and authorization are
defined once and behave identically wherever they are used.

> This is an assessment project, not a production build. Limitations and the changes I
> would make for production are listed at the end.

## Contents

- [Features by role](#features-by-role)
- [Architecture](#architecture)
- [Getting started](#getting-started)
- [Sample accounts](#sample-accounts)
- [Running the tests](#running-the-tests)
- [REST integration API](#rest-integration-api)
- [Business rules and assumptions](#business-rules-and-assumptions)
- [Design decisions](#design-decisions)
- [Security and logging](#security-and-logging)
- [Known limitations](#known-limitations)
- [Production improvements](#production-improvements)

## Features by role

| Role | Where | What they can do |
|---|---|---|
| **Consultant** | Web pages, API | View assigned projects; record hours per day for a week; save a draft or submit for approval; see status and rejection reasons; correct and resubmit rejected timesheets. |
| **Project Manager** | Web pages, API | View the projects they manage; assign consultants; view submitted timesheets for their projects; approve, or reject with a reason. |
| **Administrator** | Django admin | Create and edit consultant and PM accounts; manage projects and assignments; view timesheets read-only; issue API tokens. |
| **Superuser** | Django admin | Full technical access, including administrator accounts. Intended as a break-glass account. |

Administrators and superusers cannot log time or approve timesheets. Those are
Consultant and Project Manager responsibilities.

## Architecture

![Architecture diagram](docs/architecture.svg)

The one-page diagram is in [`docs/architecture.svg`](docs/architecture.svg), with a PNG
copy in [`docs/architecture.png`](docs/architecture.png).

| Layer | Location | Responsibility |
|---|---|---|
| Template UI | `timesheets/views.py`, `forms.py`, `templates/` | Pages for Consultants and PMs. Forms validate input shape only. |
| REST API | `api/` | Token-authenticated JSON endpoints under `/api/v1/`. Serializers validate input shape only. |
| Django admin | `accounts/admin.py`, `timesheets/admin.py`, `accounts/backends.py` | Back-office management for Administrators and superusers. |
| Business layer | `timesheets/services.py`, `timesheets/exceptions.py` | All workflow rules: who may act, valid status transitions, cross-record checks. |
| Record scoping | `visible_to(user)` in `timesheets/models.py` | Which projects and timesheets each user may see. |
| Data | `accounts/models.py`, `timesheets/models.py` | Models plus database constraints for single-row invariants. |

```text
accounts/     Custom User model (email login, roles), admin, permission backend, login URLs
timesheets/   Projects, assignments, timesheets: models, services, web views, admin, seed command
api/          REST integration API: views, serializers, permissions, error handler
templates/    Bootstrap templates for the web pages
config/       Settings and root URLs
tests/        pytest suite
docs/         Architecture diagram
```

### Data model

```mermaid
erDiagram
    User ||--o{ Project : "manages (PM)"
    User ||--o{ ProjectAssignment : "is assigned (Consultant)"
    User |o--o{ ProjectAssignment : "assigned by"
    Project ||--o{ ProjectAssignment : "has"
    User ||--o{ Timesheet : "owns (Consultant)"
    User |o--o{ Timesheet : "reviews (PM)"
    Project ||--o{ Timesheet : "has"
    Timesheet ||--o{ TimesheetEntry : "contains"
    User ||--o| Token : "has API token"

    User {
        bigint id PK
        varchar email UK "stored lowercased"
        varchar password "hashed"
        varchar first_name
        varchar last_name
        varchar role "ADMIN, PM or CONSULTANT"
        bool is_active
        bool is_staff "derived from role"
        bool is_superuser
    }
    Project {
        bigint id PK
        varchar code UK
        varchar name
        varchar client
        text description
        bigint manager_id FK "PROTECT"
        date start_date
        date end_date "nullable, on or after start_date"
        bool is_active
        timestamp created_at
        timestamp updated_at
    }
    ProjectAssignment {
        bigint id PK
        bigint project_id FK "CASCADE; unique with consultant_id"
        bigint consultant_id FK "PROTECT"
        bigint assigned_by_id FK "nullable, SET NULL"
        timestamp assigned_at
        bool is_active "deactivated, never deleted"
    }
    Timesheet {
        bigint id PK
        bigint consultant_id FK "PROTECT; unique with project_id, week_start"
        bigint project_id FK "PROTECT"
        date week_start "always a Monday"
        varchar status "DRAFT, SUBMITTED, APPROVED, REJECTED"
        timestamp submitted_at "set once submitted"
        bigint reviewed_by_id FK "nullable, PROTECT"
        timestamp reviewed_at
        text rejection_reason "required when REJECTED"
        timestamp created_at
        timestamp updated_at
    }
    TimesheetEntry {
        bigint id PK
        bigint timesheet_id FK "CASCADE; unique with date"
        date date "within the timesheet week"
        decimal hours "greater than 0, at most 24"
        varchar description
    }
    Token {
        varchar key PK
        bigint user_id FK "one per user"
        timestamp created
    }
```

Most rules noted in the diagram (uniqueness, Monday weeks, hour limits, project dates
and the status requirements) are database constraints as well as model validation.
The rule that an entry's date falls within its timesheet week is checked by model
validation only. `Token` is Django REST Framework's API token table.

- **User**: email login (no username), required first and last name, one role:
  `ADMIN`, `PM` or `CONSULTANT`.
- **Project**: unique code, one manager, start and optional end date, active flag.
- **ProjectAssignment**: consultant on a project. It is deactivated rather than deleted,
  to keep history.
- **Timesheet**: one consultant, one project, one week (starting Monday), and a status of
  `DRAFT`, `SUBMITTED`, `APPROVED` or `REJECTED`. It records who reviewed it and when,
  and the rejection reason.
- **TimesheetEntry**: hours for one day, with an optional note.

## Getting started

### Prerequisites

- Python 3.12
- Docker (for PostgreSQL). Alternatively, SQLite works without Docker for a quick demo.

### Setup

```sh
git clone <repository-url>
cd kpmg-resource-timesheet-system

python3.12 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

cp .env.example .env                 # Development defaults; see comments in the file
```

**Database: pick one.**

```sh
# PostgreSQL (recommended, matches CI)
docker compose up -d db

# or SQLite: edit .env and set
# DATABASE_URL=sqlite:///db.sqlite3
```

```sh
python manage.py migrate
python manage.py seed_demo           # Sample users, projects and timesheets
python manage.py runserver
```

Open <http://127.0.0.1:8000/> for the web pages and <http://127.0.0.1:8000/admin/> for
the admin site.

`seed_demo` can be run again safely. Use `python manage.py seed_demo --reset` to recreate
the demo data. Timesheet weeks are relative to today, so the demo always shows recent
activity. The command refuses to run when `DEBUG` is off unless `--force` is given.

> If you migrated a database before the custom user model was introduced, reset it
> (`docker compose down -v`, then `docker compose up -d db`). Django cannot switch the
> user model on an existing database.

## Sample accounts

All accounts created by `seed_demo` use the password **`demo-pass-2026`** (override with
`DEMO_PASSWORD` or `--password`). These are demo credentials for local use only.

| Role | Email | Try this |
|---|---|---|
| Superuser | `superuser@example.com` | Admin site with full access |
| Administrator | `admin@example.com` | Admin site: manage consultants, PMs, projects and assignments, and issue API tokens |
| Project Manager | `aisha.rahman@example.com` | Review queue: approve or reject; assign consultants on ACME-ERP and NOVA-AUDIT |
| Project Manager | `daniel.tan@example.com` | Manages ORBIT-CLOUD |
| Consultant | `farah.lim@example.com` | Timesheets in every status, including a rejected one to correct and resubmit |
| Consultant | `ravi.kumar@example.com` | Approved and submitted timesheets |
| Consultant | `mei.wong@example.com` | A rejected and a submitted timesheet |
| Consultant | `adam.hassan@example.com` | A draft timesheet |

## Running the tests

```sh
pytest                 # Uses DATABASE_URL from .env (PostgreSQL or SQLite)
pytest -q tests/test_services.py    # Business rules only
ruff check .           # Lint, import order and docstring style
```

The suite has about 135 tests, grouped by what they protect:

| File | Covers |
|---|---|
| `test_services.py` | Business rules: assignment, submission, approval and rejection, 24-hour daily cap, locking, logging without personal data |
| `test_visibility.py` | Record-level authorization for each role |
| `test_views.py` | Web pages: login required, 403 and 404 behaviour, full submit/reject/resubmit/approve flow |
| `test_api.py` | API: 401/403/404/400/409/429/500 responses, validation details, token issuing, routing (optional trailing slash, JSON 404 for unknown paths) |
| `test_admin_permissions.py` | What Administrators and superusers can and cannot do in the admin |
| `test_timesheet_models.py`, `test_user_model.py` | Database constraints and model validation |
| `test_seed_demo.py` | Demo data command |

**CI** (`.github/workflows/ci.yml`, GitHub Actions) runs on every push to `develop` and
`master`. It checks out the code, installs dependencies, runs `ruff`, checks for missing
migrations, and runs the full test suite against PostgreSQL 16.

## REST integration API

The API lets other systems use selected business capabilities: for example a mobile
app, an automation script, or a time-capture tool submitting timesheets. It is separate
from the web pages, which do not call it.

### Authentication

Every request except token issuing needs an `Authorization: Token <key>` header. To get
a token, use either of these:

- **Administrator**: Admin site → *Tokens* → *Add*. This is the intended route for
  integrations.
- **Self-service**: `POST /api/v1/auth/token/` with an email and password. This is rate
  limited to 10 attempts per minute.

```sh
curl -s -X POST http://127.0.0.1:8000/api/v1/auth/token/ \
  -H "Content-Type: application/json" \
  -d '{"email": "farah.lim@example.com", "password": "demo-pass-2026"}'
# {"token": "<40-character token>"}
```

### Endpoints

| Method | Path | Role | Purpose |
|---|---|---|---|
| `POST` | `/api/v1/auth/token/` | Anyone | Exchange email and password for a token |
| `GET` | `/api/v1/projects/assigned/` | Consultant | Active projects assigned to the caller (paginated) |
| `POST` | `/api/v1/timesheets/` | Consultant | Create or replace a week's timesheet and submit it (`"submit": false` saves a draft). Returns 201 when created, 200 when updated. |
| `POST` | `/api/v1/timesheets/{id}/review/` | Project Manager | Approve or reject a submitted timesheet |
| `GET` | `/api/v1/projects/{id}/timesheets/?status=SUBMITTED` | PM or Consultant | Timesheets of a project that the caller may see. `status` is optional: `DRAFT`, `SUBMITTED`, `APPROVED` or `REJECTED`. |

Paths work with or without the trailing slash. A review body is `{"decision": "approve"}`
or `{"decision": "reject", "reason": "..."}`; the reason is required when rejecting.

```sh
TOKEN=<token>

curl -s http://127.0.0.1:8000/api/v1/projects/assigned/ -H "Authorization: Token $TOKEN"

curl -s -X POST http://127.0.0.1:8000/api/v1/timesheets/ \
  -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{
        "project": 1,
        "week_start": "2026-11-23",
        "entries": [
          {"date": "2026-11-23", "hours": "8.00", "description": "Workshop"},
          {"date": "2026-11-24", "hours": "7.50"}
        ],
        "submit": true
      }'

curl -s -X POST http://127.0.0.1:8000/api/v1/timesheets/42/review/ \
  -H "Authorization: Token $PM_TOKEN" -H "Content-Type: application/json" \
  -d '{"decision": "reject", "reason": "Please split Wednesday by activity."}'
```

### Errors

Every error uses the same structure:

```json
{
  "error": {
    "code": "business_rule_violation",
    "message": "Total hours on 2026-11-24 across all projects would exceed 24.",
    "details": {"entries": ["Total hours on 2026-11-24 across all projects would exceed 24."]}
  }
}
```

| Status | `code` | When |
|---|---|---|
| 400 | `validation_error` | Malformed request; `details` lists each invalid field |
| 400 | `business_rule_violation` | Valid shape, but it breaks a rule (hours, dates, missing reason, and so on) |
| 401 | `not_authenticated`, `authentication_failed` | Missing or invalid token |
| 403 | `permission_denied`, `not_allowed` | Wrong role for the endpoint or the action |
| 404 | `not_found` | The record does not exist or is outside the caller's scope, or no API endpoint matches the path |
| 409 | `invalid_transition` | Wrong status, for example reviewing an approved timesheet |
| 429 | `throttled` | Rate limit exceeded; see the `Retry-After` header |
| 500 | `server_error` | Unexpected error. It is logged with a traceback; no internal details are returned. |

## Business rules and assumptions

1. Each user has exactly one role. Users sign in with their email address, which is
   case-insensitive.
2. Administrators manage consultants, PMs, projects and assignments in the Django admin.
3. A project has exactly one Project Manager.
4. A consultant can record time only on projects they are **actively** assigned to, and
   only within the project's dates.
5. There is one timesheet per consultant, per project, per week. Weeks start on Monday.
6. Daily hours must be more than 0 and at most 24, with at most two decimal places. Hours
   cannot be recorded for future dates.
7. A consultant's total hours on one day, **across all projects**, cannot exceed 24.
8. Status flow: `DRAFT → SUBMITTED → APPROVED | REJECTED`. A rejected timesheet can be
   edited and resubmitted. An approved timesheet is locked.
9. Only the project's Project Manager can approve or reject, and rejecting needs a
   reason. Administrators and superusers cannot approve (separation of duties).
10. Project Managers do not see draft timesheets; drafts are private until submitted.
11. Users and projects with timesheets are deactivated, not deleted, to keep history.

## Design decisions

- **One service layer for both interfaces.** `timesheets/services.py` holds every
  workflow rule. Web views and API views are thin adapters: they validate input shape,
  call a service, and present the result. Services raise domain errors
  (`NotAllowed`, `InvalidTransition`, `BusinessRuleViolation`), which the web pages show
  as form errors and the API maps to 403, 409 and 400.
- **Rules at the right level.**
  - Single-row invariants are database constraints, so they hold even for bulk writes.
    Examples: hours between 0 and 24, Monday week start, one timesheet per week, a
    rejection always has a reason.
  - Rules that span rows or depend on the caller are in the services. Examples: the
    daily cap across projects, assignment checks, who may approve.
- **Authorization in layers.**
  - `LoginRequiredMiddleware` makes every page require login unless it opts out.
  - Role checks (`RoleRequiredMixin`, DRF permission classes) return 403.
  - `visible_to(user)` querysets scope every lookup, so other people's records return
    404 and their existence is not revealed.
  - Services re-check permissions on every change.
- **Concurrency.** Approve, reject and save lock the timesheet row
  (`select_for_update`) inside a transaction. Two simultaneous reviews cannot both
  succeed.
- **Separate API with token authentication.** The API uses tokens, not session cookies,
  so CSRF does not apply and API clients cannot reuse a browser session. It is versioned
  under `/api/v1/`, returns JSON only, is rate limited, and returns one consistent error
  format.
- **Django admin for Administrators.** Administrator work is back-office data
  management, and the Django admin is a secure, tested and responsive tool for it. That
  left more of the time budget for the Consultant and PM workflows and the API.
  - Administrators get least-privilege permissions from their role through
    `RolePermissionBackend`, with no groups to keep in sync.
  - Timesheets are read-only in the admin, so the approval rules cannot be bypassed.
- **Weekly timesheets with daily entries.** This matches how firms approve time (once a
  week per project) while keeping daily detail.
- **Email login with a custom user model.** It was set up before the first migration.
  Admin-site access (`is_staff`) is derived from the role on every save, so demoting an
  administrator also revokes their access.

## Security and logging

- Passwords are hashed by Django and checked by its password validators. No secrets are
  committed; configuration comes from environment variables (`.env.example` documents
  them).
- CSRF protection is on for all web forms. Sign-out uses POST.
- Users cannot see records outside their scope (404) or act outside their role (403), in
  both interfaces.
- The API is rate limited, with a stricter limit on the token endpoint. Unexpected
  errors return a generic message without internal details.
- Logs go to stdout. The level is set with `LOG_LEVEL`. State changes and denied actions
  are logged with **IDs only**, never emails or names, and a test checks this. Example:
  `Timesheet 12 approved by user_id=3`.

## Known limitations

- **No audit history.** When a rejected timesheet is resubmitted, the previous rejection
  reason is cleared. Only the current state is stored.
- **No unassign action for PMs.** PMs can assign consultants on the web pages, but
  unassigning is done in the admin (by deactivating the assignment).
- **Admin edits skip some service rules.** Assignments created in the admin pass model
  validation (for example, the consultant role), but skip the service-only rule that
  blocks assigning to an inactive project.
- **Simple API tokens.** DRF tokens do not expire and have no scopes. They are not
  suitable for third-party integrations as they are.
- **No notifications.** Nothing is sent when a timesheet is submitted, approved or
  rejected.
- **Throttling uses the local-memory cache.** Rate limits are per process and are not
  shared across servers.
- **Not deployment-ready.** There is no static file serving configuration, no HTTPS
  settings, and no container image for the app (only PostgreSQL runs in Docker).
- **No internationalisation.** Dates and hours are shown in a single locale and time
  zone (Asia/Kuala_Lumpur).

## Production improvements

- **API security:**
  - Replace static tokens with OAuth2 client credentials or short-lived JWTs with scopes
    (for example `timesheets:submit`, `timesheets:review`).
  - Rotate secrets and put an API gateway in front for per-client limits.
- **API versioning:**
  - Keep additive changes in `v1`.
  - Introduce `/api/v2/` for breaking changes, with a published deprecation window.
  - Publish an OpenAPI schema (for example with `drf-spectacular`).
- **Reliability:**
  - Add idempotency keys to `POST /timesheets/`.
  - Use a shared Redis cache for throttling.
  - Keep the database in transactions and add retry and back-off guidance for clients.
- **Scalability:**
  - Run stateless app containers behind a load balancer.
  - Use a managed PostgreSQL with read replicas.
  - Cache read-heavy endpoints and add indexes driven by query metrics.
  - Move notifications and exports to Celery.
- **Auditing:** store an append-only history of every state change (who, when, previous
  and new values, reason).
- **Observability:**
  - Structured JSON logs with request IDs.
  - Error tracking (for example Sentry).
  - Metrics and alerts on error rates and latency.
- **Deployment:**
  - Production settings: HTTPS, HSTS, secure cookies and `ALLOWED_HOSTS`.
  - Serve static files with WhiteNoise or a CDN, behind Gunicorn.
  - A container image, and CI/CD with deploy and rollback stages.
- **Product:**
  - PM unassignment and project reports.
  - Email notifications.
  - Timesheet period locking for payroll.
  - Bulk approval.
