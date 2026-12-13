# StudyHub — Project Documentation

**A cloud-based student study planner**

Live deployment: <https://studyhubs.duckdns.org>

| Item | Value |
| --- | --- |
| Application | StudyHub — courses, tasks, materials, calendar, reminders |
| Backend | Python 3.12, Flask 3, SQLAlchemy, Flask-Login, Flask-WTF, Authlib |
| Database | PostgreSQL 16 |
| File storage | Amazon S3 (private bucket, presigned downloads) |
| Email | SMTP (Gmail in the live deployment) |
| Hosting | Amazon EC2, Docker Compose, Nginx, Let's Encrypt, systemd |
| Repository | `Cloud_Project/` with `README.md` for setup commands |

This document explains **what the project does, how each part works, and why it
was built this way**. The `README.md` is the operational companion: commands,
environment variables, deployment steps. This file focuses on understanding.

---

## Table of contents

1. [What StudyHub is](#1-what-studyhub-is)
2. [Requirements the design satisfies](#2-requirements-the-design-satisfies)
3. [System architecture](#3-system-architecture)
4. [Technology choices and why](#4-technology-choices-and-why)
5. [Data model](#5-data-model)
6. [Code structure and request lifecycle](#6-code-structure-and-request-lifecycle)
7. [Accounts, login, and sessions](#7-accounts-login-and-sessions)
8. [Password reset and 90-day rotation](#8-password-reset-and-90-day-rotation)
9. [Google and Microsoft sign-in (OAuth/OIDC)](#9-google-and-microsoft-sign-in-oauthoidc)
10. [Courses](#10-courses)
11. [Tasks](#11-tasks)
12. [Dashboard and statistics](#12-dashboard-and-statistics)
13. [Study materials and S3](#13-study-materials-and-s3)
14. [Calendar](#14-calendar)
15. [Deadline reminder emails](#15-deadline-reminder-emails)
16. [The email subsystem](#16-the-email-subsystem)
17. [Light and dark appearance](#17-light-and-dark-appearance)
18. [Security model](#18-security-model)
19. [Database lifecycle](#19-database-lifecycle)
20. [Configuration](#20-configuration)
21. [Production deployment on AWS](#21-production-deployment-on-aws)
22. [Operations and maintenance](#22-operations-and-maintenance)
23. [Testing](#23-testing)
24. [Error handling and user experience](#24-error-handling-and-user-experience)
25. [Limitations, risks, and future work](#25-limitations-risks-and-future-work)
26. [Glossary](#26-glossary)
27. [Appendix A — Route map](#appendix-a--route-map)
28. [Appendix B — File-by-file tour](#appendix-b--file-by-file-tour)

---

## 1. What StudyHub is

StudyHub is a multi-user web application where each student gets a **private
workspace**. A student signs up, creates courses, adds tasks with due dates and
priorities, uploads study files, and views everything on a dashboard and a
calendar. The system sends two kinds of email: password-reset links and a daily
digest of tasks due tomorrow.

Every piece of data is scoped to the signed-in account. There is no shared or
public content, no seed data, and no admin panel. A record that belongs to
another student is treated as if it does not exist.

A typical day:

1. The student opens the site and is either remembered by the session cookie or
   signs in with a password, Google, or Microsoft.
2. The dashboard shows real counts and today's work.
3. The student adds a task, changes a status from a dropdown, or uploads a PDF.
4. At 08:00 the reminder job checks for unfinished work due tomorrow and emails
   one digest per affected student.
5. If the student forgets a password, a one-hour signed link restores access.

---

## 2. Requirements the design satisfies

The project specification lives in `PROJECT_PROMPT.md`. The implementation
delivers these behaviours:

| Requirement area | How it is met |
| --- | --- |
| Multiple students, isolated data | Every query filters by `current_user.id`; foreign records return 404 |
| PostgreSQL only | SQLAlchemy + psycopg 3; no SQLite fallback; tests use PostgreSQL |
| No fake data | Dashboard aggregates real rows; empty states instead of placeholders |
| Real file storage | Files uploaded to a private S3 bucket, never stored on the container |
| Email workflows | Password reset + automatic deadline reminders through SMTP |
| Secure mutations | POST-only writes, global CSRF, ownership checks, rate limits |
| Cloud deployment | EC2 + EBS + S3 + Nginx + TLS + systemd, all reproducible |
| Testability | 82 automated tests; SMTP can run in console mode; S3 is mocked in tests |
| Course documentation untouched | `Docs/` is never modified |

---

## 3. System architecture

### 3.1 Deployment topology

```
Browser
  │  HTTPS 443
  ▼
Nginx (EC2 host)
  │  proxy_pass 127.0.0.1:8000
  ▼
Gunicorn (Docker container "studyhub-app-1")
  │
  ├──► PostgreSQL 16 (container "studyhub-db-1")
  │       data on EBS /mnt/studyhub-data/postgres
  │
  ├──► Amazon S3 bucket "studyhub-materials-1"
  │       presigned GET URLs, private objects
  │
  └──► SMTP smtp.gmail.com:587
          password resets + deadline reminders

systemd timer ──► docker compose exec app flask --app app notify-due-tasks
```

### 3.2 Component responsibilities

| Component | Responsibility |
| --- | --- |
| Nginx | Terminates TLS, redirects HTTP→HTTPS, adds proxy headers, enforces body size |
| Gunicorn | Runs two Flask worker processes, restarts crashed workers |
| Flask app | Routing, authentication, validation, rendering, business logic |
| PostgreSQL | Durable relational data with foreign keys and constraints |
| S3 | Durable file storage; the app only ever holds short-lived signed URLs |
| systemd | Starts the stack on boot and runs the daily reminder job |
| Let's Encrypt / Certbot | Issues and renews the TLS certificate automatically |

### 3.3 Request lifecycle

1. A browser request reaches Nginx on 443.
2. Nginx forwards it to Gunicorn on `127.0.0.1:8000`, adding `X-Forwarded-For`,
   `X-Forwarded-Proto`, `X-Forwarded-Host`, and `X-Forwarded-Port`.
3. `ProxyFix` (enabled by `TRUST_PROXY_HEADERS=1`) makes Flask trust exactly one
   proxy layer, so `request.scheme` is `https`, the client IP is real, and
   generated URLs use the public host.
4. Flask matches the URL to a blueprint route. `@login_required` ensures a
   session; a `before_app_request` hook enforces password freshness.
5. The route validates input, runs a query scoped to the user, mutates state if
   the request is a POST (CSRF already checked by Flask-WTF), and renders a
   Jinja template or redirects.
6. An `after_request` hook adds security headers.
7. The response travels back through Nginx to the browser.

### 3.4 Why a single server is enough

The workload is a class-sized planner: a few hundred students, small pages,
occasional uploads. A single `t3.medium`-class instance with Docker Compose
keeps operations simple and cheap. The design stays stateless at the web tier
(sessions are signed cookies, uploads are in S3), so horizontal scaling is
possible later by moving the database out and adding a shared rate-limit store.

---

## 4. Technology choices and why

| Choice | Reason |
| --- | --- |
| **Flask** | Small, explicit, easy to read; ideal for a course project with clear separation of routes/services |
| **Server-rendered Jinja** | No SPA build step, works without JavaScript for core flows, simpler CSRF and session handling |
| **PostgreSQL** | Real relational constraints (unique course codes, cascades, check constraints) and production-grade behaviour |
| **SQLAlchemy 2 style** | Parameterised queries (no SQL injection), explicit `select()` statements, easy ownership filters |
| **Docker Compose** | Reproducible app + database pair; the same files run locally and on EC2 |
| **S3 + presigned URLs** | Offloads file storage, keeps the container stateless, avoids serving user files through Flask |
| **Direct `smtplib`** | No vendor lock-in; works with Gmail, SES, SendGrid, Mailpit; supports console mode for development |
| **Authlib** | Standards-based OpenID Connect with discovery, so Google and Microsoft share one implementation |
| **Nginx + Certbot** | Mature TLS termination and free automatic certificates |
| **systemd timer** | Simple, dependency-free daily scheduling on the host |

---

## 5. Data model

### 5.1 Relationships

```
users 1 ──── * courses 1 ──── * tasks
  │              │                 │
  │              └──── * study_materials
  │                                │
  └────────────────────────────────┴── * task_reminders ──► tasks
```

- A **user** owns courses, tasks, and materials directly (every table has
  `user_id`), and indirectly through courses.
- A **course** belongs to one user and groups tasks and materials.
- A **task** belongs to one user and one course.
- A **material** belongs to one user, one course, and one S3 object.
- A **task reminder** records one delivery attempt for one task and one due
  date.

All foreign keys use `ON DELETE CASCADE`, so deleting a user or course cleans
up dependent rows in the database.

### 5.2 `users`

| Column | Notes |
| --- | --- |
| `id` | Primary key |
| `full_name` | 120 chars, shown in the UI and emails |
| `email` | Unique, indexed, stored lower-case; used for login and mail |
| `password_hash` | Nullable — OAuth-only accounts have no local password |
| `auth_provider` | `google` or `microsoft` when linked |
| `provider_sub` | Stable provider subject (`sub`/`oid`), indexed |
| `created_at` | Account age |
| `password_changed_at` | Drives the 90-day rotation policy |

### 5.3 `courses`

| Column | Notes |
| --- | --- |
| `id` | Primary key |
| `user_id` | Owner, cascade delete |
| `course_name`, `course_code` | Code is short (e.g. `CSE301`) |
| `instructor`, `semester`, `description` | Optional metadata |
| `created_at` | Creation time |

Constraint `UNIQUE (user_id, course_code)` allows two students to use the same
code while preventing duplicates inside one account.

### 5.4 `tasks`

| Column | Notes |
| --- | --- |
| `id`, `user_id`, `course_id` | Identity and ownership |
| `title` | Required, ≤ 200 chars |
| `description` | Optional, ≤ 4000 chars |
| `due_date` | **Date only** — a task is due on a day, not at a time |
| `priority` | `Low`, `Medium`, `High` (CHECK constraint) |
| `status` | `Pending`, `In Progress`, `Completed` (CHECK constraint) |
| `created_at`, `updated_at` | Timestamps; `updated_at` changes automatically |

Indexes: `(user_id, due_date)`, `(user_id, status)`, `course_id`.

### 5.5 `study_materials`

| Column | Notes |
| --- | --- |
| `id`, `user_id`, `course_id` | Identity and ownership |
| `title`, `description` | Display metadata |
| `original_filename` | Sanitised name used in the download |
| `s3_key` | Unique object key inside the bucket |
| `file_type` | MIME type detected at upload |
| `file_size` | Bytes, CHECK `> 0` |
| `uploaded_at` | Sort key for the library |

### 5.6 `task_reminders`

| Column | Notes |
| --- | --- |
| `id`, `task_id`, `user_id` | Identity |
| `due_date` | The date the reminder was about |
| `email` | Recipient snapshot |
| `status` | `sent`, `console`, or `failed` |
| `detail` | Provider response or error text (≤ 2000 chars) |
| `created_at` | Attempt time |

Constraint `UNIQUE (task_id, due_date)` is the duplicate guard: one task can be
reminded about a given deadline at most once. A later due date produces a new
reminder.

---

## 6. Code structure and request lifecycle

### 6.1 Layers

```
app/
├── __init__.py     application factory, CLI, error handlers, headers, filters
├── config.py       reads every setting from environment variables
├── constants.py    priorities, statuses, filters, upload allow-lists, reminder states
├── extensions.py   db, login_manager, csrf, limiter
├── models/         ORM classes and constraints
├── routes/         one blueprint per feature area
├── services/       reusable business logic, no request objects where possible
├── templates/      Jinja pages, email bodies, macros, error pages
└── static/         CSS, JS (theme, chart, calendar)
```

The rule is: **routes orchestrate, services compute, models describe data**.
For example, the task route validates a form and renders a page; the statistics
service builds dashboard aggregates; the model owns constraints and the
`is_overdue` property.

### 6.2 Application factory

`create_app()` in `app/__init__.py`:

1. Loads `Config` and refuses to start without `SECRET_KEY` or
   `SQLALCHEMY_DATABASE_URI`.
2. Initialises extensions (`db`, `login_manager`, `csrf`, `limiter`).
3. Registers OAuth clients for any configured provider.
4. Optionally wraps the app in `ProxyFix`.
5. Imports models so metadata is complete, registers blueprints, CLI commands,
   error handlers, template helpers, and security headers.
6. Exposes `GET /healthz`, which runs `SELECT 1` and returns 200 or 503.

The factory pattern lets tests build app instances with a different config
object without touching global state.

### 6.3 Global hooks

| Hook | Behaviour |
| --- | --- |
| `auth.enforce_password_policy` (`before_app_request`) | Signs out sessions whose password changed and redirects expired passwords to the change page |
| `register_security_headers` (`after_request`) | Adds `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, optional HSTS |
| CSRF error handler | Renders a friendly 400 page instead of a raw Flask error |
| `404`, `403`, `413`, `429`, `500` handlers | Styled pages; 500 also rolls back the database session |

### 6.4 Template helpers and filters

- `current_year`, `today`, and `oauth_providers` are injected globally so every
  page can show the footer, date-aware UI, and only configured sign-in buttons.
- `datefmt`, `datetimefmt`, and `filesize` format values consistently.
- `macros.html` keeps priority/status badges and CSRF fields in one place.

### 6.5 CLI commands

| Command | Purpose |
| --- | --- |
| `flask --app app init-db` | Create tables and apply compatibility fixes |
| `flask --app app check-db` | Verify connectivity |
| `flask --app app check-mail` | Authenticate to SMTP without sending |
| `flask --app app send-test-email <to>` | Send a diagnostic message |
| `flask --app app notify-due-tasks` | Send deadline reminders (`--dry-run`, `--force`, `--date`, `--days-ahead`) |

---

## 7. Accounts, login, and sessions

### 7.1 Registration

`POST /auth/register` validates:

- full name length (2–120),
- email format and uniqueness (case-insensitive),
- password at least 8 characters with a letter and a digit,
- confirmation match.

The password is hashed with Werkzeug (`generate_password_hash`, scrypt by
default) and the user is immediately signed in. Duplicate emails are caught by
both a pre-check and the database unique constraint, so a race cannot create
two accounts.

Local registration deliberately does **not** verify email ownership; see
[Limitations](#25-limitations-risks-and-future-work).

### 7.2 Login and logout

`POST /auth/login`:

1. Looks up the user by lower-cased email.
2. Rejects OAuth-only accounts (no password hash) with a clear message.
3. `check_password_hash` compares the password.
4. `_start_session` sets `session.permanent = True`, stores a **password stamp**
   in the session, and calls `login_user`.
5. If the user came from a protected page, a safe `next` URL is honoured.

Logout is POST-only with CSRF, clears the session, and returns to the login page.

### 7.3 Session details

- Signed cookie, `HttpOnly`, `SameSite=Lax`, 7-day lifetime, `Secure` in
  production.
- Flask-Login `session_protection = "strong"` detects identifier changes.
- The stored **password stamp** is a 20-character hash fingerprint of the
  password hash (or of the provider identity for OAuth-only accounts). Every
  request compares it with the database value. If it differs, the session is
  destroyed — this is how a password change signs out other browsers without a
  session table.

### 7.4 Forced password rotation

`password_changed_at` starts at account creation and updates on every password
change/reset. When `now >= password_changed_at + PASSWORD_MAX_AGE_DAYS`
(default 90), the global hook redirects every page except logout, login,
forgot-password, reset-password, the expiry page itself, static files, and
`/healthz` to `/auth/password-expired`. The page requires the current password
plus a new one and resets the clock. OAuth-only users are exempt until they set
a local password.

---

## 8. Password reset and 90-day rotation

### 8.1 Requesting a reset

`POST /auth/forgot-password` always shows the same generic message, whether or
not the address exists. For an existing account it:

1. Generates a token with `itsdangerous.URLSafeTimedSerializer`, salted with
   `studyhub-password-reset-v1`.
2. Puts `{uid, stamp}` in the token, where `stamp` is the password fingerprint.
3. Builds an absolute URL from `APP_BASE_URL` and emails it with a text and an
   HTML body.

### 8.2 Token properties

| Property | Mechanism |
| --- | --- |
| Tamper-proof | Signed with `SECRET_KEY` |
| Expires | `PASSWORD_RESET_MAX_AGE` seconds (default 3600) |
| Single use | The stamp changes when the password changes, so the token fails afterwards |
| Account-independent | The token contains only the user id and fingerprint, never the password |
| Safe against enumeration | The page response is identical for unknown emails |

`GET/POST /auth/reset-password/<token>` loads the token, verifies its age and
stamp, then accepts a new password that follows the same policy. On success,
`password_changed_at` is updated, sessions with the old stamp are signed out,
and the user is redirected to login.

### 8.3 Email failure handling

If SMTP fails, the request still completes; the error is logged and shown to
the user where appropriate. In console mode (no `MAIL_SERVER`) the message,
including the link, goes to the log so development works offline.

---

## 9. Google and Microsoft sign-in (OAuth/OIDC)

### 9.1 What it is (and is not)

This is **not Firebase**. StudyHub implements the OAuth 2.0 Authorization Code
flow with OpenID Connect using Authlib. The client secret stays on the server;
no Google JavaScript SDK is loaded.

### 9.2 Registration and discovery

`init_oauth(app)` registers a provider only when both its client id and secret
are configured. Endpoints and keys come from the provider's discovery document:

- Google: `https://accounts.google.com/.well-known/openid-configuration`
- Microsoft: `https://login.microsoftonline.com/<tenant>/v2.0/.well-known/openid-configuration`

Scopes are `openid email profile`. Unconfigured providers are hidden from the
login page.

### 9.3 Flow

1. The student clicks **Sign in with Google** → `GET /auth/oauth/google`.
2. The route validates the optional `next` URL, stores it in the session, and
   asks Authlib to build the authorization redirect (state + nonce included).
3. Google authenticates the student and redirects back to
   `/auth/oauth/google/callback?code=...&state=...`.
4. `authorize_access_token()` verifies `state`, exchanges the code at Google's
   token endpoint using the client secret, validates the ID token signature,
   and returns claims.
5. `resolve_oauth_user()` maps the identity to a local account.

### 9.4 Account resolution rules

1. Match `(auth_provider, provider_sub)` first — the stable identity.
2. Otherwise match the verified email and link the provider to that account.
3. Otherwise create a passwordless account with the provider name and subject.

Only identities with a usable email and a stable subject are accepted; an
explicit `email_verified: false` is rejected. A linked student can later set a
local password from **Profile & Settings**, after which normal password login
and the 90-day rotation apply.

### 9.5 Redirect URI requirements

The app builds the callback from the incoming request host (`_external=True`),
so production must send:

```
https://studyhubs.duckdns.org/auth/oauth/google/callback
```

and the console must list the same string exactly, plus the JavaScript origin
`https://studyhubs.duckdns.org` for Google. A mismatch produces Google's
`Error 400: redirect_uri_mismatch` before the app is ever reached.

---

## 10. Courses

Routes: `/courses/` (list + create), `/courses/<id>` (detail),
`/courses/<id>/edit`, `/courses/<id>/delete`.

- Creating requires a name and a code; the pair `(user_id, course_code)` is
  unique, so a student cannot create `CSE301` twice.
- The detail page shows the course's tasks (with status/progress) and its
  materials.
- Editing allows name, code, instructor, semester, and description.
- Deleting removes the course, its tasks, and its material rows through
  cascades, then asks S3 to delete the associated objects. S3 deletion is
  best-effort: if it fails, the database rows are still gone and the UI warns
  that cloud files may remain.

All lookups include `user_id == current_user.id`, and a missing or foreign id
returns 404.

---

## 11. Tasks

Routes: list/create `/tasks/`, edit `/tasks/<id>/edit`, status
`/tasks/<id>/status`, delete `/tasks/<id>/delete`.

### 11.1 Validation

- Title required, ≤ 200 characters.
- Description optional, ≤ 4000 characters.
- Due date must parse as ISO `YYYY-MM-DD`.
- Priority must be one of `Low|Medium|High`.
- Status must be one of `Pending|In Progress|Completed`.
- The selected course must belong to the current user.

On error, the modal reopens with the submitted values and field messages; nothing
is written.

### 11.2 Listing, filters, and sorting

| Feature | Behaviour |
| --- | --- |
| Text search | Case-insensitive match on title and description |
| Status filter | All, Pending, In Progress, Completed, **Overdue** |
| Priority filter | All, Low, Medium, High |
| Course filter | One of the student's courses |
| Sort | Due date ascending/descending, priority, newest |
| Pagination | 12 per page, query parameters preserved across pages |

**Overdue** means `status != Completed AND due_date < today`, where today is
computed in `APP_TIMEZONE`. Because `due_date` has no time component, a task is
overdue only after the local calendar day ends.

### 11.3 Status changes

The list uses a small POST form with a select. Changing it updates only the
status (and `updated_at`). Completing a task stops it from appearing as overdue
and excludes it from reminders.

### 11.4 Ownership

`_owned_task()` selects by id **and** user id; anything else aborts with 404.
This applies to edit, status, and delete, so URL guessing reveals nothing.

---

## 12. Dashboard and statistics

`dashboard_data(user_id)` computes everything in a handful of aggregate
queries, all scoped to the student:

| Value | Query logic |
| --- | --- |
| Total courses | `COUNT(courses)` for the user |
| Total tasks | Sum of task counts grouped by status |
| Pending / In progress / Completed | Status grouped counts |
| Overdue | Unfinished tasks with `due_date < today` |
| Completion % | `completed / total`, rounded, 0 when empty |
| Today's tasks | Unfinished tasks due exactly today, ordered by priority then title |
| Upcoming | Unfinished tasks from today through today + 7 days, limit 5 |
| Recent | Last 8 updated tasks |
| Per-course progress | One grouped query by `(course_id, status)`, converted to total/completed/percent |

The priority ordering uses a SQL `CASE` (`High=0`, `Medium=1`, else 2) so it
sorts logically rather than alphabetically. The doughnut chart receives these
counts as JSON in the page and is rendered by Chart.js; it re-renders when the
theme changes.

Because everything comes from the database, a new account sees zeros and empty
states, never fabricated numbers.

---

## 13. Study materials and S3

### 13.1 Upload pipeline

`POST /materials/upload`:

1. **Validate metadata:** title required (≤ 200), description ≤ 2000, course
   owned by the user.
2. **Validate the file:** a file is present, extension is in the allow-list
   (PDF, Word, PowerPoint, Excel, text/Markdown, PNG/JPEG), size > 0 and
   ≤ `MAX_UPLOAD_MB` (25 MB), MIME type allowed or an image.
3. **Build the key:** `materials/user-<id>/course-<id>/<uuid><ext>` — unique,
   namespaced, and free of user-supplied path parts.
4. **Upload to S3** with the detected content type.
5. **Insert the row** with the sanitised filename, key, type, and size.
6. **Compensate on failure:** if the database commit fails, the newly uploaded
   object is deleted so no orphan file remains.

Any storage error is shown inside the upload modal with the rest of the form
intact.

### 13.2 Download

`GET /materials/<id>/download` checks ownership, then generates a presigned GET
URL valid for `S3_PRESIGN_EXPIRY` seconds (300 by default) and redirects the
browser to it. The file bytes never pass through Flask, and the bucket remains
private.

### 13.3 Delete

The row is deleted first, then the S3 object. If S3 fails, the library entry is
still removed and the student sees a warning rather than an error, because the
database is the source of truth for what is listed.

### 13.4 Configuration and failure mode

If `S3_BUCKET_NAME` is empty, the rest of the app works; uploads and downloads
report a clear storage error. In production the instance role
(`StudyHub-EC2-Role`) supplies credentials, so no keys exist in `.env` or the
image.

---

## 14. Calendar

- `/calendar` renders a FullCalendar page (month and list views).
- `/calendar/events.json` returns the student's tasks as JSON events. This is
  the **only JSON endpoint**, required by the calendar widget; every other
  interaction is a normal form POST.
- Each event is all-day, starts at `due_date`, links to the task list with a
  `focus` parameter, and carries a CSS class:
  - `fc-event-overdue` for unfinished past tasks,
  - `fc-event-completed` for completed tasks,
  - `fc-event-<priority>` otherwise.
- The payload includes status, priority, and course code for tooltips.
- The query is scoped to `current_user.id`, so one student's calendar can never
  show another's deadlines.

---

## 15. Deadline reminder emails

### 15.1 Purpose

Students forget deadlines. The job sends a **single digest per student** listing
every unfinished task due on the target date, instead of one email per task.
That is friendlier and stays within provider sending limits.

### 15.2 Selection

`send_due_task_reminders()`:

1. Resolves the target date: explicit `--date`, or today plus
   `REMINDER_DAYS_AHEAD` (default 1 = tomorrow) in `APP_TIMEZONE`.
2. Selects tasks with `due_date == target` and `status != Completed`, eagerly
   loading the user and course.
3. Groups them by `user_id`.
4. Drops tasks already delivered for that date unless `--force` is set.
5. Sends one email per student with tasks ordered High → Medium → Low.

### 15.3 Deduplication and retries

Each attempt writes one `task_reminders` row per task with status:

- `sent` — relay accepted the message,
- `console` — no relay configured; written to the log,
- `failed` — delivery error, kept for diagnostics.

`sent` and `console` count as delivered. On the next run, delivered tasks are
skipped. Failed rows are deleted just before retrying so the unique
`(task_id, due_date)` constraint stays free. If the due date changes, the pair
changes and a new reminder is allowed.

### 15.4 CLI

```
flask --app app notify-due-tasks [--date YYYY-MM-DD] [--days-ahead N]
                                 [--dry-run] [--force]
```

- `--dry-run` reports students/tasks/skipped and writes nothing.
- `--force` ignores prior deliveries (useful for a live inbox test).
- The command exits non-zero if any delivery failed, so systemd marks the unit
  failed and `journalctl` shows the reason.
- With no `MAIL_SERVER`, the run succeeds in console mode and records
  `console` rows.

### 15.5 Scheduling

The repository ships `studyhub-reminders.service` and `.timer`. The timer fires
daily at 08:00 server time, runs the CLI inside the app container, and uses
`Persistent=true` to catch up after downtime. `APP_TIMEZONE` decides which date
is "tomorrow"; the timer only decides the hour. A cron alternative is documented
in `README.md`.

---

## 16. The email subsystem

### 16.1 Modes

| Condition | Behaviour |
| --- | --- |
| `MAIL_SERVER` blank | **Console mode**: full text body logged, including reset links |
| `MAIL_USE_SSL=1` | Implicit TLS (`SMTP_SSL`, usually port 465) |
| `MAIL_USE_TLS=1` | STARTTLS upgrade (usually port 587) |
| Both set | Implicit TLS wins, with a warning |
| Username set, password blank | Immediate error, no connection attempt |

### 16.2 Authentication

The service performs an explicit `AUTH PLAIN` or `AUTH LOGIN` exchange rather
than `smtplib.login`, because `login()` can mask a bad credential as a generic
disconnect. This surfaces the provider's real `535` response and lets
`check-mail` give precise advice (wrong password, revoked App Password, wrong
Google account).

### 16.3 Reliability

- One retry on transient failures (`SMTPServerDisconnected`, connect errors,
  timeouts, OS errors), with a short backoff.
- Authentication errors are never retried.
- Each message contains `Date` and `Message-ID` to look legitimate to filters.
- Multipart: a plain-text part plus an HTML alternative.
- Every send logs the provider acceptance at INFO and failures at ERROR.

### 16.4 Templates

| Template | Used by |
| --- | --- |
| `email/password_reset.txt/html` | Forgot-password flow |
| `email/task_reminder.txt/html` | Daily digest |
| `email/test_message.txt/html` | `send-test-email` diagnostic |

### 16.5 Gmail specifics (live setup)

Gmail requires 2-Step Verification and an **App Password** (16 characters,
spaces ignored). Free Gmail allows roughly 500 messages per day, which is the
practical ceiling for reminders. The service normalises pasted spaces and
non-breaking spaces so a copied App Password works.

---

## 17. Light and dark appearance

- `_theme_init.html` runs inline in `<head>`, before stylesheets, reads
  `localStorage["studyhub-theme"]`, falls back to `prefers-color-scheme`, and
  sets `data-bs-theme` plus `color-scheme` on `<html>`. This prevents a flash of
  the wrong theme.
- `app.js` handles the toggle buttons on the top bar, the profile page, and the
  auth pages; persists the choice; listens for OS changes until the student
  chooses; and syncs other open tabs via the `storage` event.
- A `studyhub:themechange` event lets the dashboard chart rebuild itself with
  theme-aware colours and tooltip styling.
- CSS defines all colours as variables in `:root` and overrides them under
  `[data-bs-theme="dark"]`, covering surfaces, forms, tables, badges, calendar,
  modals, toasts, and auth cards.
- Google's sign-in button intentionally keeps its official white branding in
  both themes, per Google's guidelines.

---

## 18. Security model

| Threat | Mitigation |
| --- | --- |
| Cross-site request forgery | Flask-WTF CSRF token on every form; POST-only mutations; styled 400 on failure |
| Broken access control | Every query filters by `current_user.id`; foreign records return 404 |
| SQL injection | SQLAlchemy expression language with bound parameters |
| XSS | Jinja autoescaping; no user HTML rendered raw; filenames sanitised |
| Open redirect | `is_safe_redirect()` only accepts same-host targets |
| Password theft | scrypt hashing; no plaintext storage or logs |
| Session hijacking | `HttpOnly`, `SameSite=Lax`, `Secure` in production, strong session protection, password stamp invalidation |
| Brute force | Per-IP limits on login (10/min) and forgot-password (5/hour) |
| Password reset abuse | Signed, expiring, single-use tokens; generic response for unknown emails |
| Spoofed proxy headers | `ProxyFix` enabled only behind Nginx (`TRUST_PROXY_HEADERS=1`) |
| Clickjacking / MIME sniffing | `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`; optional HSTS |
| Malicious uploads | Extension + MIME allow-list, size cap, server-generated keys, private bucket |
| Secret leakage | `.env` excluded from image and archive, mode 600 on EC2; no AWS keys in code |
| Enumeration of accounts | Login and reset messages do not reveal whether an account exists |

**Known gap:** local registration does not verify email ownership. This is
discussed in [section 25](#25-limitations-risks-and-future-work).

---

## 19. Database lifecycle

There is intentionally no migration framework. On every container start:

1. `docker-entrypoint.sh` retries `flask --app app init-db` until PostgreSQL is
   reachable (up to 15 attempts), then execs Gunicorn.
2. `init-db` runs `db.create_all()` — creating any missing tables, including
   `task_reminders` on older databases.
3. `_ensure_schema()` inspects `users` and adds columns that `create_all()`
   cannot add to an existing table: `password_changed_at`, `auth_provider`,
   `provider_sub`, and makes `password_hash` nullable. It is idempotent.

Implication: brand-new deployments and additive changes are safe. Altering or
dropping an existing column in the future would need a manual statement or the
introduction of Alembic. This is documented as a limitation rather than hidden.

---

## 20. Configuration

All settings come from environment variables (`app/config.py`). Two behaviours
matter:

- **Debug mode** (`FLASK_DEBUG=1`): `.env` is authoritative even if a launcher
  preloaded variables, so editing the file takes effect after a restart.
- **Production**: real environment variables win over `.env`; Compose passes
  `.env` into the container via `env_file`.

Key groups:

| Group | Variables |
| --- | --- |
| Core | `SECRET_KEY`, `DATABASE_URL` / `POSTGRES_*`, `APP_PORT`, `APP_BASE_URL` |
| Security | `SESSION_COOKIE_SECURE`, `TRUST_PROXY_HEADERS`, `ENABLE_HSTS`, rate limits |
| Mail | `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USE_TLS`, `MAIL_USE_SSL`, credentials, sender, timeout, attempts |
| Reminders | `REMINDER_DAYS_AHEAD` |
| Storage | `S3_BUCKET_NAME`, `AWS_REGION`, `S3_PRESIGN_EXPIRY`, `MAX_UPLOAD_MB` |
| OAuth | `GOOGLE_*`, `MICROSOFT_*`, `MICROSOFT_TENANT` |
| Policy | `PASSWORD_MAX_AGE_DAYS`, `PASSWORD_RESET_MAX_AGE`, `APP_TIMEZONE` |
| Backups | `BACKUP_DIR`, `RETENTION_DAYS`, `BACKUP_S3_URI` |

`README.md` has the full table with defaults and the production template.

---

## 21. Production deployment on AWS

### 21.1 Resources

| Resource | Configuration |
| --- | --- |
| EC2 instance | Amazon Linux 2023, public subnet, Elastic IP `44.196.208.78` |
| Security group | SSH from admin IP; 80/443 from anywhere; database never exposed |
| EBS data volume | 30 GB, ext4, mounted at `/mnt/studyhub-data`, persisted in `/etc/fstab` |
| S3 bucket | `studyhub-materials-1`, private, Block Public Access |
| IAM role | `StudyHub-EC2-Role` with Put/Get/Delete/List on the bucket |
| DNS | DuckDNS `studyhubs.duckdns.org` → Elastic IP |
| TLS | Let's Encrypt via Certbot, valid to March 10, 2027, auto-renew tested |
| Mail | Gmail SMTP with an App Password |
| App location | `/opt/studyhub`, `.env` mode 600 |

### 21.2 Why each resource exists

- **Elastic IP:** a stable public address so DNS, the certificate, and the OAuth
  redirect URI never change.
- **Separate EBS volume:** database files survive replacing or rebuilding the
  instance, and can be snapshotted independently of the root disk.
- **Instance role:** temporary AWS credentials are injected by the instance
  metadata service; no long-lived keys are stored anywhere.
- **Private bucket:** objects are reachable only through signed URLs generated
  after an ownership check.
- **Nginx on the host, app on loopback:** only two well-understood ports face
  the internet; the application port is not exposed.

### 21.3 Runtime layout

- `compose.yaml` defines the app and database.
- `deploy/compose.prod.yaml` overrides the app port to
  `127.0.0.1:${APP_PORT}:8000`, adds log rotation (10 MB × 5), and sets
  `no-new-privileges`.
- The app container runs as a non-root user, built from `python:3.12-slim`.
- PostgreSQL runs in `postgres:16-alpine` as uid/gid **70**, which is why the
  host directory is `chown 70:70`.
- `studyhub.service` runs `docker compose up -d` on boot;
  `studyhub-reminders.timer` runs the daily job.

### 21.4 Traffic and ports

| Layer | Port | Exposure |
| --- | --- | --- |
| Flask dev server (local only) | 8000 | local machine |
| Gunicorn in container | 8000 | container network |
| Docker publish (production) | 127.0.0.1:8000 | loopback only |
| Nginx | 80 / 443 | public |

### 21.5 Backup design

`scripts/backup-db.sh` runs `pg_dump -Fc` inside the database container, gzips
the dump, optionally copies it to `BACKUP_S3_URI`, and prunes files older than
`RETENTION_DAYS`. The README documents a restore command using `pg_restore`.
EBS snapshots are the second layer for the whole volume.

---

## 22. Operations and maintenance

| Task | Command (on EC2) |
| --- | --- |
| Check health | `curl -fsS https://studyhubs.duckdns.org/healthz` |
| Container state | `docker compose -f compose.yaml -f deploy/compose.prod.yaml ps` |
| Follow logs | `docker compose ... logs -f app` |
| Restart app | `docker compose ... restart app` |
| Redeploy | upload archive, extract, `docker compose ... up -d --build` |
| Database shell | `docker compose exec db psql -U studyhub -d studyhub` |
| Reminder preview | `docker compose exec app flask --app app notify-due-tasks --dry-run` |
| Reminder log | `journalctl -u studyhub-reminders.service -n 50` |
| Certificate renewal | automatic; verify with `certbot renew --dry-run` |
| Backup now | `sudo ./scripts/backup-db.sh` |

Restarting is cheap because Postgres data lives on the volume and the app is
stateless. Sessions survive restarts (signed cookies), although changing
`SECRET_KEY` signs everyone out.

---

## 23. Testing

- Framework: `pytest`, configured through fixtures in `tests/conftest.py`.
- Database: a real PostgreSQL database from `TEST_DATABASE_URL`
  (`studyhub_test`), because constraints and date behaviour matter.
- S3: mocked, so tests need no AWS credentials.
- Mail: console mode or mocked results; no real email is sent.
- Config: `TestConfig` blanks OAuth credentials and uses the test database, so
  a developer's real `.env` cannot leak into tests.

Coverage includes registration/login/logout, CSRF enforcement, course CRUD and
duplicate codes, task CRUD/validation/filters, dashboard aggregates, material
validation and storage failures, presigned download, deletes, cross-user
ownership returning 404, profile updates, calendar isolation, reset tokens
(single use, expiry, unknown-account privacy), forced rotation, session
invalidation after a password change, rate limiting, proxy headers, HSTS,
timezone handling, OAuth account resolution, reminder digest/dedupe/force/retry/
console/dry-run/CLI, and theme markup/assets.

Current state: **82 tests passing**.

---

## 24. Error handling and user experience

- **Flash messages** become Bootstrap toasts (success, info, warning, danger),
  auto-dismissing faster for success than for errors.
- **Forms** keep submitted values and show per-field messages; the relevant
  modal reopens automatically using `data-open-modal` on `<body>`.
- **HTTP errors** have dedicated pages: 400 (CSRF/session), 403, 404, 413
  (upload too large), 429 (rate limit), 500 (with a database rollback).
- **Empty states** explain what to do next instead of showing blank tables.
- **Accessibility:** labels on inputs, `aria-live` toast container, focus styles,
  `aria-pressed` and labels on theme controls, keyboard-closable sidebar.
- **Responsive layout:** the sidebar becomes a drawer under 992 px; filters and
  action buttons wrap on small screens.

---

## 25. Limitations, risks, and future work

| Limitation | Impact | Suggested improvement |
| --- | --- | --- |
| No email verification on local sign-up | Someone can claim another person's address; if the real owner later uses Google, the account is linked while the original password still works | Send a confirmation link or require OAuth sign-in |
| Synchronous email | A slow relay delays the request that triggered it | Queue email in a background worker |
| Single EC2 instance | Any instance failure takes the site down | Add a load balancer and a second instance, move PostgreSQL to RDS |
| In-memory rate limits | Two Gunicorn workers allow roughly double the limit; limits reset on restart | Use Redis as the limiter store |
| No Alembic | Future column changes on live data need manual SQL | Introduce Flask-Migrate |
| Gmail ~500 messages/day | Bounds the number of reminders per day | Switch to Amazon SES with a verified domain |
| CDN dependencies | Bootstrap, icons, fonts, Chart.js, FullCalendar need internet | Self-host the assets |
| No admin interface | Support tasks require SQL | Add a read-only admin blueprint |
| Email address cannot be changed | Mistyped addresses are stuck | Add a verified email-change flow |
| No password history | An old password can be reused | Store password hashes history |
| Reminder timer is host-level | Requires access to the instance | Move to EventBridge + ECS/Lambda for managed scheduling |

---

## 26. Glossary

| Term | Meaning |
| --- | --- |
| **Blueprint** | Flask's way to group routes by feature (`auth`, `tasks`, …) |
| **CSRF** | Cross-Site Request Forgery; prevented with a per-session token on forms |
| **Cascade** | Database behaviour that deletes dependent rows with their parent |
| **EBS** | Elastic Block Store; network disk attached to an EC2 instance |
| **Gunicorn** | Production WSGI server that runs the Flask app |
| **HSTS** | Header telling browsers to use HTTPS only for this site |
| **OIDC** | OpenID Connect; identity layer on top of OAuth 2.0 |
| **Presigned URL** | Time-limited signed S3 link that grants temporary access |
| **ProxyFix** | Werkzeug middleware that trusts `X-Forwarded-*` from one proxy |
| **psycopg** | PostgreSQL driver used by SQLAlchemy |
| **WSGI** | Standard interface between Python web apps and servers |

---

## Appendix A — Route map

| Method | Path | Purpose |
| --- | --- | --- |
| GET/POST | `/auth/register` | Create an account |
| GET/POST | `/auth/login` | Password login |
| POST | `/auth/logout` | End the session |
| GET/POST | `/auth/forgot-password` | Request a reset link |
| GET/POST | `/auth/reset-password/<token>` | Set a new password |
| GET/POST | `/auth/password-expired` | Forced rotation |
| GET | `/auth/oauth/<provider>` | Start Google/Microsoft sign-in |
| GET | `/auth/oauth/<provider>/callback` | Finish sign-in |
| GET | `/` | Dashboard |
| GET | `/courses/` | Course list (and create modal) |
| POST | `/courses/` | Create a course |
| GET | `/courses/<id>` | Course detail |
| POST | `/courses/<id>/edit` | Edit a course |
| POST | `/courses/<id>/delete` | Delete a course and its data |
| GET | `/tasks/` | Task list with filters |
| POST | `/tasks/` | Create a task |
| POST | `/tasks/<id>/edit` | Edit a task |
| POST | `/tasks/<id>/status` | Quick status change |
| POST | `/tasks/<id>/delete` | Delete a task |
| GET | `/materials/` | Material library |
| POST | `/materials/upload` | Upload a file to S3 |
| GET | `/materials/<id>/download` | Redirect to a presigned URL |
| POST | `/materials/<id>/delete` | Delete the row and object |
| GET | `/calendar` | Calendar page |
| GET | `/calendar/events.json` | Calendar feed (the only JSON endpoint) |
| GET | `/profile` | Profile and settings |
| POST | `/profile` | Update name |
| POST | `/profile/password` | Change or set a password |
| GET | `/healthz` | Health check (DB ping) |

---

## Appendix B — File-by-file tour

| File | Responsibility |
| --- | --- |
| `app/__init__.py` | App factory, blueprints, CLI, error handlers, filters, security headers |
| `app/config.py` | Environment parsing, `.env` rules, defaults |
| `app/constants.py` | Shared enums and allow-lists |
| `app/extensions.py` | `db`, `login_manager`, `csrf`, `limiter` instances |
| `app/models/user.py` | User columns, relationships, password/provider fields |
| `app/models/course.py` | Course, per-user unique code, cascades |
| `app/models/task.py` | Task, checks, indexes, `is_overdue` |
| `app/models/material.py` | Material metadata and S3 key |
| `app/models/task_reminder.py` | Delivery log and dedupe constraint |
| `app/routes/auth.py` | Register/login/logout, reset, expiry, OAuth endpoints |
| `app/routes/dashboard.py` | Dashboard page and data |
| `app/routes/courses.py` | Course CRUD and S3 cleanup |
| `app/routes/tasks.py` | Task CRUD, filters, status updates |
| `app/routes/materials.py` | Upload, download, delete |
| `app/routes/calendar.py` | Calendar page and JSON feed |
| `app/routes/profile.py` | Name and password updates |
| `app/services/validation.py` | Email/password/date/upload/redirect helpers |
| `app/services/security.py` | Password policy, reset tokens, session stamp |
| `app/services/stats_service.py` | Dashboard aggregates |
| `app/services/timeutil.py` | Timezone-aware today/now |
| `app/services/s3_service.py` | Bucket checks, upload, presign, delete |
| `app/services/email_service.py` | SMTP delivery, templates, diagnostics |
| `app/services/reminder_service.py` | Reminder selection, digests, dedupe, retries |
| `app/services/oauth_service.py` | Provider registration and identity mapping |
| `app/templates/` | Pages, macros, error pages, email bodies, theme partials |
| `app/static/css/app.css` | Design system, layout, dark theme |
| `app/static/js/app.js` | Toasts, sidebar, theme switch, modal helpers |
| `app/static/js/dashboard.js` | Doughnut chart with theme awareness |
| `app/static/js/calendar.js` | FullCalendar initialisation |
| `docker-entrypoint.sh` | Wait for DB, `init-db`, start Gunicorn |
| `compose.yaml` / `deploy/compose.prod.yaml` | Local and production container definitions |
| `deploy/nginx/studyhub.conf` | TLS proxy configuration |
| `deploy/systemd/*` | Boot service and reminder timer |
| `scripts/backup-db.sh` | Dump, gzip, optional S3 copy, retention |
| `scripts/post-deploy-check.sh` | Smoke checks for HTTPS/health |
| `tests/` | 82 pytest tests |

---

*End of document.*
