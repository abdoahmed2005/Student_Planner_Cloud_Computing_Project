# StudyHub — Student Study Planner

A cloud-based academic task and resource system. Each student gets a private
workspace for courses, tasks, and study materials. The app runs as a Flask +
PostgreSQL service behind Docker Compose, with study files stored in a private
Amazon S3 bucket and served only through short-lived presigned URLs.

This repository was built as a course project. The full specification and
acceptance criteria are in `PROJECT_PROMPT.md`. For a full explanation of how the
project works — architecture, data model, request lifecycle, security, and every
feature — see [`PROJECT_DOCUMENTATION.md`](PROJECT_DOCUMENTATION.md). For the
visual deployment topology with users, VPC/subnets, security groups, IAM, EBS,
S3, and numbered data flows, see [`ARCHITECTURE.md`](ARCHITECTURE.md) and its
diagram [`architecture.svg`](architecture.svg); for the container-level view
(host Nginx, Compose services, appnet bridge, EBS bind mount, local dev stack),
see [`DOCKER_ARCHITECTURE.md`](DOCKER_ARCHITECTURE.md) and
[`docker-architecture.svg`](docker-architecture.svg). For the repeatable AWS CLI
checks, expected outputs, and the CLI-vs-Console comparison, see
[`AWS_CLI_OPERATIONS.md`](AWS_CLI_OPERATIONS.md). For the assessed write-up —
requirements, trade-offs, test evidence, cost analysis, contribution table and
AI-assistance declaration — see
[`Docs/StudyHub_Technical_Report.pdf`](Docs/StudyHub_Technical_Report.pdf).
For copy-paste
instance verification commands with a plain-English explanation of each
command, see [`INSTANCE_TESTING.md`](INSTANCE_TESTING.md).

**Live deployment:** <https://studyhubs.duckdns.org>

---

## Contents

1. [Architecture](#architecture)
2. [Feature summary](#feature-summary)
3. [Tech stack](#tech-stack)
4. [Project layout](#project-layout)
5. [Prerequisites](#prerequisites)
6. [Local startup](#local-startup)
7. [Configuration](#configuration)
8. [Database schema](#database-schema)
9. [Security model](#security-model)
10. [S3 / study materials](#s3--study-materials)
11. [Password reset and rotation](#password-reset-and-rotation)
12. [Deadline reminder emails](#deadline-reminder-emails)
13. [Sign in with Google or Microsoft](#sign-in-with-google-or-microsoft)
14. [Light and dark appearance](#light-and-dark-appearance)
15. [Testing](#testing)
16. [AWS deployment — what was done](#aws-deployment--what-was-done)
17. [Operations runbook](#operations-runbook)
18. [Troubleshooting](#troubleshooting)
19. [Teardown](#teardown)
20. [Production checklist](#production-checklist)
21. [Known limitations](#known-limitations)

---

## Architecture

![StudyHub AWS production architecture](architecture.svg)

*Interactive-quality vector diagram: [`architecture.svg`](architecture.svg) ·
PNG export: [`architecture.png`](architecture.png) · component and flow guide:
[`ARCHITECTURE.md`](ARCHITECTURE.md).*

### Docker runtime architecture

![StudyHub Docker runtime architecture](docker-architecture.svg)

*Host Nginx, the Compose services (`studyhub-app-1`, `studyhub-db-1`), the
`appnet` bridge network, EBS bind mount vs named volume, and the local
development stack. Vector source:
[`docker-architecture.svg`](docker-architecture.svg) · PNG export:
[`docker-architecture.png`](docker-architecture.png) · component and flow
guide: [`DOCKER_ARCHITECTURE.md`](DOCKER_ARCHITECTURE.md).*

- **Requests:** Browser → DuckDNS → Elastic IP → Nginx (443) → Gunicorn
  (`127.0.0.1:8000`) → Flask blueprints. Nginx is the only public process; the
  app port is bound to loopback by `deploy/compose.prod.yaml`.
- **Persistence:** PostgreSQL data lives on the mounted EBS volume at
  `/mnt/studyhub-data/postgres`, not inside the container. Uploaded files never
  touch the instance disk; they go straight to S3.
- **Mail:** the app talks to Gmail SMTP directly (`smtplib`, no extra package).
  A systemd timer runs `notify-due-tasks` once a day inside the app container.
- **Process management:** `studyhub.service` runs `docker compose up -d`;
  `studyhub-reminders.timer` fires the reminder command daily.

---

## Feature summary

| Area | What it does |
| --- | --- |
| Accounts | Register, log in, log out, update profile name, change password. Passwords are hashed with Werkzeug (PBKDF2/scrypt). |
| Password security | One-time email reset links valid for one hour, forced password changes every 90 days, and automatic sign-out of other sessions whenever the password changes. |
| Courses | Create, edit, delete courses with a unique per-user course code. Deleting a course cascades to its tasks and materials (and best-effort deletes their S3 objects). |
| Tasks | Create, edit, delete, and change status. Filter by text, status, priority, and course; sort by due date, priority, or recency; paginated 12 per page. Overdue work is highlighted. |
| Dashboard | Live counts for courses, tasks, completion percentage, overdue work, today's tasks, next seven days, priority breakdown, and per-course progress. No placeholder numbers. |
| Materials | Upload PDF/DOC/DOCX/PPT/PPTX/XLS/XLSX/TXT/MD/images up to 25 MB to a private S3 bucket. Download via a presigned URL. Delete removes the S3 object and the metadata row. |
| Calendar | Month and week/list views of all deadlines for the signed-in student, colour-coded by priority/overdue/completed. The only JSON endpoint in the app. |
| Appearance | Light/dark switch in the top bar, in Profile & Settings, and on the sign-in pages. Follows the operating system on first visit, remembers the choice in the browser, and needs no server round-trip. |
| Notifications | Daily email digest to each student listing unfinished tasks due tomorrow. Deduplicated per task and due date, with failures retried the next run. |
| Security | Flask-Login sessions, global CSRF protection, POST-only mutations, ownership checks returning 404 for other students' records, security headers, S3 private bucket with no public objects. |

---

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.12 |
| Web framework | Flask 3, Blueprints, Flask-SQLAlchemy, Flask-Login, Flask-WTF |
| Database | PostgreSQL 16 (`psycopg` 3 driver) |
| Object storage | Amazon S3 via `boto3`, presigned GET URLs |
| Mail | Direct `smtplib` (STARTTLS / implicit TLS), multipart text + HTML |
| OAuth | Authlib, OpenID Connect discovery for Google and Microsoft |
| WSGI server | Gunicorn, 2 workers, 60 s timeout |
| Frontend | Jinja2 server-rendered pages, Bootstrap 5.3, Bootstrap Icons, vanilla JS |
| Charts / calendar | Chart.js and FullCalendar 6 (CDN) |
| Infrastructure | EC2 (Amazon Linux 2023), EBS data volume, Docker Compose, Nginx, Let's Encrypt, systemd |
| Hosting values (live) | Domain `studyhubs.duckdns.org`, bucket `studyhub-materials-1`, IAM role `StudyHub-EC2-Role` |

---

## Project layout

```
Cloud_Project/
├── app/
│   ├── __init__.py            # app factory, CLI, error handlers, template filters
│   ├── config.py              # env-driven configuration
│   ├── constants.py           # status/priority values, reminder outcomes
│   ├── extensions.py          # db, login_manager, csrf, rate limiter
│   ├── models/                # User, Course, Task, StudyMaterial, TaskReminder
│   ├── routes/                # auth, dashboard, courses, tasks, materials, calendar, profile
│   ├── services/              # validation, stats, S3, email, OAuth, reminders, timezone
│   ├── templates/             # Jinja pages, email bodies, shared macros, error pages
│   └── static/                # CSS and JS (theme switch, chart, calendar)
├── tests/                     # pytest suite (PostgreSQL + mocked S3)
├── Docs/                      # course reference material (untouched)
├── deploy/
│   ├── .env.production.example
│   ├── compose.prod.yaml      # binds 8000 to 127.0.0.1, log rotation, no-new-privileges
│   ├── nginx/studyhub.conf
│   └── systemd/               # studyhub.service + reminder service/timer
├── scripts/                   # backup-db.sh, post-deploy-check.sh, aws-inventory.sh, s3-roundtrip.sh, ec2-verify.{sh,ps1}
├── Dockerfile
├── docker-entrypoint.sh       # waits for DB, runs init-db, starts Gunicorn
├── compose.yaml               # app + db
├── compose.test.yaml          # exposes db on 127.0.0.1:5433 for pytest
├── compose.mail.yaml          # optional Mailpit test inbox
├── requirements.txt
├── requirements-dev.txt
├── PROJECT_PROMPT.md
├── PROJECT_DOCUMENTATION.md   # full technical explanation
├── ARCHITECTURE.md            # AWS diagram guide: components, flows, boundaries
├── architecture.svg           # AWS architecture diagram (source of truth)
├── architecture.png           # raster export of the diagram
├── DOCKER_ARCHITECTURE.md     # Docker runtime diagram guide (containers, network, volumes)
├── docker-architecture.svg    # Docker/Compose runtime diagram (source of truth)
├── docker-architecture.png    # raster export of the Docker diagram
├── AWS_CLI_OPERATIONS.md      # AWS CLI deliverable and evidence workflow
├── TECHNICAL_REPORT.md        # assessed technical report (Markdown source)
├── TECHNICAL_REPORT.pdf       # A4 PDF export of the report (embedded figure)
├── INSTANCE_TESTING.md        # copy-paste instance tests with command explanations
├── studyhub-deploy.tar.gz     # production bundle (no .env, no tests)
└── .env.example
```

---

## Prerequisites

| Requirement | Needed for | Notes |
| --- | --- | --- |
| Docker Desktop, or Docker Engine + Compose v2 | Local startup and deployment | `docker compose version` must succeed |
| Python 3.12 | Running the app or tests on the host | `python --version` |
| PostgreSQL 16 | Database | Supplied by Compose; SQLite is not supported |
| AWS CLI v2 | S3 checks and the AWS CLI deliverable | Only for AWS work; not needed to develop the UI |
| AWS account, private S3 bucket, IAM role | Material upload/download | Optional locally; see [AWS deployment](#aws-deployment--what-was-done) |
| SMTP account (Gmail App Password) | Real email delivery | Optional; a blank `MAIL_SERVER` logs mail instead |
| Git | Cloning and version control | Optional if the files are already present |

Ports: 8000 for the app, 5433 for the test database published by
`compose.test.yaml`, and 80/443 on EC2. The app needs outbound HTTPS for CDNs,
S3, and OAuth, plus outbound SMTP for mail.

---

## Local startup

Two supported paths: everything in Docker (closest to production), or Python on
the host with PostgreSQL in Docker (fastest edit/refresh loop). Both use the
same `.env` file.

### Option A — everything in Docker

Requirements: Docker Desktop (or Docker Engine + Compose v2) and an `.env` file.

```powershell
Copy-Item .env.example .env
# edit .env and set SECRET_KEY and POSTGRES_PASSWORD to strong values
docker compose up --build -d
```

Open <http://localhost:8000>, register a student account, and create a course.
The entrypoint waits for PostgreSQL, creates tables with
`flask --app app init-db`, then starts Gunicorn on port 8000.

Stop the stack:

```powershell
docker compose down          # keeps the database volume
docker compose down -v       # deletes the database volume
```

Production uses the overlay:

```bash
docker compose -f compose.yaml -f deploy/compose.prod.yaml up -d --build
```

### Option B — Python on the host, PostgreSQL in Docker

You still need a PostgreSQL instance. The only supported database is PostgreSQL
(not SQLite), because the app relies on PostgreSQL behaviour.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

# with Docker only for the database:
docker compose -f compose.yaml -f compose.test.yaml up -d db
docker compose exec db psql -U studyhub -d postgres -c "CREATE DATABASE studyhub_test;"

# .env already points DATABASE_URL at 127.0.0.1:5433 (the port published above)
flask --app app init-db
flask --app app run --debug --port 8000
```

`flask run` defaults to port 5000; `--port 8000` matches
`APP_BASE_URL=http://127.0.0.1:8000` in `.env.example`.

### Useful commands

```powershell
flask --app app routes          # list endpoints
flask --app app check-db        # verify DB connectivity
flask --app app init-db         # create missing tables
flask --app app check-mail      # authenticate to SMTP without sending
flask --app app send-test-email you@example.com
flask --app app notify-due-tasks --dry-run   # preview tomorrow's reminders
flask --app app notify-due-tasks             # send them
```

Inside the running container, prefix with `docker compose exec app`, for
example:

```bash
sudo docker compose exec app flask --app app check-db
```

---

## Configuration

| Variable | Purpose | Local default |
| --- | --- | --- |
| `SECRET_KEY` | Flask signing key (required) | — |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | Database credentials (required) | `studyhub` / — / `studyhub` |
| `POSTGRES_DATA_PATH` | Host path for the database data directory | `pgdata` (named volume) |
| `DATABASE_URL` | SQLAlchemy URL; Compose rewrites the host to `db` | localhost URL in `.env.example` |
| `APP_PORT` | Host port mapped to Gunicorn | `8000` |
| `MAX_UPLOAD_MB` | Upload size limit | `25` |
| `PASSWORD_MAX_AGE_DAYS` | Days before a password must be changed | `90` |
| `PASSWORD_RESET_MAX_AGE` | Reset link lifetime in seconds | `3600` |
| `MAIL_SERVER` | SMTP relay; leave blank to print emails to the log | empty |
| `MAIL_PORT` | SMTP port | `587` |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | SMTP credentials | empty |
| `MAIL_USE_TLS` | Use STARTTLS (usually port 587) | `1` |
| `MAIL_USE_SSL` | Use implicit TLS/SMTPS (usually port 465) | `0` |
| `MAIL_TIMEOUT` | SMTP connection/read timeout in seconds | `15` |
| `MAIL_MAX_ATTEMPTS` | Attempts per message on transient connection failures | `2` |
| `MAIL_DEFAULT_SENDER` | From address on reset and reminder emails | `StudyHub <no-reply@studyhub.local>` |
| `REMINDER_DAYS_AHEAD` | Days ahead that counts as "due soon" (`1` = tomorrow) | `1` |
| `APP_BASE_URL` | Public origin used in links; blank derives it from the request | empty |
| `SESSION_COOKIE_SECURE` | Require HTTPS for cookies (`1` in production) | `0` |
| `TRUST_PROXY_HEADERS` | Trust one layer of `X-Forwarded-*` (only behind Nginx/ALB) | `0` |
| `ENABLE_HSTS` | Send `Strict-Transport-Security` (HTTPS deployments) | `0` |
| `APP_TIMEZONE` | IANA timezone for "today" and overdue logic | `UTC` |
| `RATELIMIT_ENABLED` | Enable login/reset throttling | `1` |
| `RATELIMIT_STORAGE_URI` | Limiter backend; `memory://` is per worker | `memory://` |
| `RATELIMIT_LOGIN` | Login POST limit per client IP | `10 per minute` |
| `RATELIMIT_FORGOT` | Forgot-password POST limit per client IP | `5 per hour` |
| `S3_BUCKET_NAME` | Private bucket for materials | empty |
| `AWS_REGION` | Bucket region | `us-east-1` |
| `S3_PRESIGN_EXPIRY` | Presigned URL lifetime in seconds | `300` |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Enable **Continue with Google** when both are set | empty (hidden) |
| `MICROSOFT_CLIENT_ID` / `MICROSOFT_CLIENT_SECRET` | Enable **Continue with Microsoft** when both are set | empty (hidden) |
| `MICROSOFT_TENANT` | Microsoft tenant: `common`, `organizations`, `consumers`, or a tenant ID | `common` |
| `BACKUP_DIR` / `RETENTION_DAYS` | Local dump directory and retention for `backup-db.sh` | `/var/backups/studyhub` / `14` |
| `BACKUP_S3_URI` | Optional off-instance copy target | empty |
| `TEST_DATABASE_URL` | Database used by pytest | `127.0.0.1:5433/studyhub_test` |

Production `.env` (placeholders — never commit real values):

```env
SECRET_KEY=<64 hex chars from secrets.token_hex(32)>
FLASK_DEBUG=0
APP_PORT=8000
APP_BASE_URL=https://studyhubs.duckdns.org
APP_TIMEZONE=Africa/Cairo

POSTGRES_USER=studyhub
POSTGRES_PASSWORD=<url-safe: letters, digits, - and _ only>
POSTGRES_DB=studyhub
POSTGRES_DATA_PATH=/mnt/studyhub-data/postgres

SESSION_COOKIE_SECURE=1
TRUST_PROXY_HEADERS=1
ENABLE_HSTS=1

S3_BUCKET_NAME=studyhub-materials-1
AWS_REGION=<bucket region>

MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
MAIL_USE_TLS=1
MAIL_USE_SSL=0
MAIL_USERNAME=<gmail address>
MAIL_PASSWORD=<16-character Google App Password>
MAIL_DEFAULT_SENDER=StudyHub <gmail address>
REMINDER_DAYS_AHEAD=1

GOOGLE_CLIENT_ID=<id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<secret>

BACKUP_DIR=/var/backups/studyhub
RETENTION_DAYS=14
BACKUP_S3_URI=
```

Never commit the real `.env`; it is already ignored by `.gitignore`. In debug
mode `.env` overrides inherited environment variables; in production the real
environment takes precedence. After editing `.env` on EC2, recreate the
containers (`docker compose ... up -d`); Flask's reloader does not watch `.env`.

### Rate limiting, proxies, and timezone

- `POST /auth/login` is limited to `RATELIMIT_LOGIN` per client IP (default
  10 per minute) and `POST /auth/forgot-password` to `RATELIMIT_FORGOT`
  (default 5 per hour). Exceeding a limit returns a styled 429 page.
- `RATELIMIT_STORAGE_URI=memory://` keeps counters inside each Gunicorn
  worker, so two workers allow roughly twice the limit. Use a shared store
  (`redis://host:6379/0`) if you run multiple instances.
- `TRUST_PROXY_HEADERS=1` enables `ProxyFix` so `request.scheme`,
  `request.host`, and the client IP come from `X-Forwarded-*`. Turn it on
  **only** behind Nginx or an ALB; otherwise clients can spoof their IP and
  bypass the limits.
- `ENABLE_HSTS=1` adds `Strict-Transport-Security` for one year. Enable it
  after HTTPS works, not before.
- `APP_TIMEZONE` (e.g. `Africa/Cairo`) drives "today", dashboard counts, task
  filters, and overdue badges. The server itself can stay in UTC.

---

## Database schema

```
users
  id, full_name, email (unique, lower-cased), password_hash (nullable for OAuth),
  auth_provider, provider_sub, password_changed_at, created_at

courses
  id, user_id -> users.id (cascade), course_name, course_code, instructor,
  semester, description, created_at, updated_at
  UNIQUE (user_id, course_code)

tasks
  id, user_id -> users.id (cascade), course_id -> courses.id (cascade),
  title, description, due_date (date), priority, status, created_at, updated_at

study_materials
  id, user_id -> users.id (cascade), course_id -> courses.id (cascade),
  title, description, original_filename, s3_key (unique), file_type,
  file_size, uploaded_at

task_reminders
  id, task_id -> tasks.id (cascade), user_id -> users.id (cascade),
  due_date, email, status (sent/console/failed), detail, created_at
  UNIQUE (task_id, due_date)
```

There is no migration framework. `flask --app app init-db` runs
`db.create_all()` plus a small idempotent compatibility fix that adds columns
`create_all()` cannot add (`password_changed_at`, `auth_provider`,
`provider_sub`, nullable `password_hash`). It runs automatically at container
start.

---

## Security model

- **Ownership is enforced in every query.** A record that belongs to another
  student returns **404**, not 403, so the app never confirms it exists.
- **CSRF everywhere.** Flask-WTF protects every form; all mutations are POST.
  A failed token renders the styled 400 page.
- **Sessions.** Flask-Login signed cookies (`HttpOnly`, `SameSite=Lax`,
  `Secure` in production, 7-day lifetime). Changing a password invalidates
  other sessions and outstanding reset links.
- **Password hashing.** Werkzeug `generate_password_hash` (scrypt by default).
- **Rate limiting.** Login and forgot-password are throttled per client IP;
  429 page on excess.
- **Uploads.** Type allow-list, 25 MB cap, S3 keys namespaced per user and
  course, private bucket, presigned GET for 5 minutes.
- **Headers.** `X-Content-Type-Options`, `X-Frame-Options`,
  `Referrer-Policy`, optional HSTS. `ProxyFix` is opt-in behind the proxy.
- **Secrets.** Only in `.env` (mode 600 on EC2); excluded from the Docker
  image and the deploy archive. No AWS access keys anywhere — the instance
  role provides credentials.

---

## S3 / study materials

Materials are stored under keys shaped like
`materials/user-<id>/course-<id>/<uuid>.<ext>`. The bucket stays private.

1. Create a private bucket with Block Public Access on (live:
   `studyhub-materials-1`).
2. Give the EC2 instance profile permission for `s3:PutObject`,
   `s3:GetObject`, `s3:DeleteObject`, and `s3:ListBucket` on the bucket
   (live role: `StudyHub-EC2-Role`).
3. Set `S3_BUCKET_NAME` and `AWS_REGION` in `.env`.
4. Never put access keys in code or images.

If `S3_BUCKET_NAME` is empty, the rest of the app still runs; uploads and
downloads report a clear storage error. Upload order is: upload to S3 first,
then commit metadata. If the database commit fails, the uploaded object is
deleted again so no orphan files remain.

---

## Password reset and rotation

**Forgot-password flow**

1. A student opens **Forgot password?** on the login page and submits their
   email.
2. If the address belongs to an account, StudyHub emails a signed link to
   `/auth/reset-password/<token>`. The page always shows the same generic
   message, so it never reveals whether an account exists.
3. The token is signed with `SECRET_KEY`, expires after
   `PASSWORD_RESET_MAX_AGE` (default one hour), and contains a fingerprint of
   the current password hash. It becomes invalid as soon as the password
   changes, so it is effectively single-use.
4. Submitting a new password updates the hash and the change timestamp. Other
   active sessions are signed out on their next request.

**How delivery works**

The email service (`app/services/email_service.py`) talks to any SMTP relay
directly and needs no extra Python package:

- `MAIL_SERVER` blank → **console mode**: the full message, including the reset
  link, is written to the server log. With Flask debug on, the forgot-password
  page also shows the link. This shortcut disappears when debug is off.
- STARTTLS (usually port 587) or implicit TLS/SMTPS (usually port 465).
- Multipart messages: a plain-text body plus a branded HTML version.
- AUTH PLAIN/LOGIN is sent once, explicitly, so a rejected credential returns
  the provider's real `535` reply instead of a generic disconnect.
- One retry on a transient connection failure. Authentication errors are final
  because retrying a wrong password only makes the provider throttle harder.
- In production set `APP_BASE_URL` so reset links use the public HTTPS origin.

> **`.env` vs real environment variables.** During local development
> (`FLASK_DEBUG=1`), `.env` is authoritative even if an IDE or agent launcher
> preloaded the file into the process environment. In production, real
> environment variables win. If a change still seems ignored, restart the app;
> Flask's reloader does not watch `.env`.

| Provider | `MAIL_SERVER` | Port | Mode | Credentials |
| --- | --- | --- | --- | --- |
| Gmail / Google Workspace | `smtp.gmail.com` | 587 | STARTTLS | Full address + 16-character **App Password** (requires 2-Step Verification) |
| Microsoft 365 / Outlook | `smtp.office365.com` | 587 | STARTTLS | Full address + password; SMTP AUTH must be enabled for the mailbox |
| SendGrid | `smtp.sendgrid.net` | 587 | STARTTLS | Username `apikey`, password = API key |
| Brevo | `smtp-relay.brevo.com` | 587 | STARTTLS | Account login + SMTP key |
| Mailgun | `smtp.mailgun.org` | 587 | STARTTLS | SMTP user + password from the domain settings |
| Amazon SES | `email-smtp.<region>.amazonaws.com` | 587 | STARTTLS | SES SMTP username + password |

**Gmail setup (used in production here)**

1. Turn on **2-Step Verification** for the Google account.
2. Open <https://myaccount.google.com/apppasswords>; the page must belong to
   the same address as `MAIL_USERNAME`.
3. Create an App Password named `StudyHub` and copy it with the copy icon.
4. Paste it after `MAIL_PASSWORD=` with no quotes, then restart the app.
5. Deleting an App Password in Google revokes it immediately.

Gmail's free tier allows roughly 500 messages per day. For larger classes,
switch to Amazon SES; only the `MAIL_*` values change.

**Local test inbox (Mailpit)**

```powershell
docker compose -f compose.yaml -f compose.mail.yaml up -d mailpit
```

Point `.env` at `127.0.0.1:1025` with TLS disabled and no credentials, request
a reset, then read it at <http://127.0.0.1:8025>. Never use Mailpit in
production.

**90-day rotation**

- Every account stores `password_changed_at`. When the password is 90 days old
  (`PASSWORD_MAX_AGE_DAYS`), any request other than logging out or resetting
  the password is redirected to `/auth/password-expired`.
- The page requires the current password plus the new one, then resets the
  clock. The profile page shows the last change date and the next required
  change date.

---

## Deadline reminder emails

StudyHub emails each student a daily digest of tasks that are about to fall
due. A task is included when it is **not completed** and its `due_date` equals
tomorrow in `APP_TIMEZONE`. Change `REMINDER_DAYS_AHEAD` for a longer
look-ahead.

```bash
flask --app app notify-due-tasks --dry-run    # preview counts, send nothing
flask --app app notify-due-tasks              # send tomorrow's reminders
flask --app app notify-due-tasks --date 2026-12-15
flask --app app notify-due-tasks --force      # resend after a dry run
```

- **One email per student**, even when several tasks are due.
- **Completed tasks are ignored.** A changed due date gets a fresh reminder.
- Every attempt is stored in `task_reminders`. A `(task_id, due_date)` pair
  counts as delivered once the relay accepts the message, so running the job
  twice does not spam anyone. Failed deliveries retry on the next run.
- The job uses the same SMTP settings as password resets. With `MAIL_SERVER`
  blank it logs the message instead of sending.

### Schedule it

Production uses the provided systemd timer (08:00 server time):

```bash
sudo cp deploy/systemd/studyhub-reminders.service \
        deploy/systemd/studyhub-reminders.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now studyhub-reminders.timer
systemctl list-timers studyhub-reminders.timer
journalctl -u studyhub-reminders.service -n 50
```

`APP_TIMEZONE` decides which calendar date counts as "tomorrow"; the timer only
decides the delivery hour. 08:00 UTC on EC2 is 10:00 in `Africa/Cairo`; set
`OnCalendar` to `06:00:00` or change the server timezone for an 08:00 local
delivery.

---

## Sign in with Google or Microsoft

StudyHub supports OpenID Connect sign-in through Authlib. The buttons are
hidden until a provider's client ID **and** secret are set.

**How accounts are resolved**

1. Match an existing account by provider subject (`provider_sub`) first.
2. Otherwise match by the verified email address and link the provider to that
   account.
3. Otherwise create a new student account. OAuth-created accounts have no local
   password until the student sets one from **Profile**.

Only identities with a verified email are accepted.

**Register the redirect URIs**

The redirect URI must match exactly what the app sends:

```
https://studyhubs.duckdns.org/auth/oauth/google/callback
https://studyhubs.duckdns.org/auth/oauth/microsoft/callback
```

For local testing, `http://localhost:8000` works. For Google, the
**authorized JavaScript origin** is `https://studyhubs.duckdns.org`.

**Google (Google Cloud Console)**

1. Create or select a project.
2. **APIs & Services → OAuth consent screen**: choose *External*, fill the app
   name and support email, and add test users while the app is in testing.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   type *Web application*.
4. Add the authorized JavaScript origin and the redirect URI above.
5. Copy the client ID and secret into `.env`:

```env
GOOGLE_CLIENT_ID=<id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<secret>
```

**Microsoft (Microsoft Entra admin center)**

1. **App registrations → New registration**.
2. Supported account types: *Accounts in any organizational directory and
   personal Microsoft accounts* for `MICROSOFT_TENANT=common`.
3. **Authentication → Add a platform → Web** and add the redirect URI above.
4. **Certificates & secrets → New client secret**, then copy the value.

Restart the app after editing `.env`. The production template
`deploy/.env.production.example` has the same keys.

> **Seen `Error 400: redirect_uri_mismatch`?** The URI sent by the app is
> `APP_BASE_URL` + `/auth/oauth/google/callback`. Add that exact string to the
> Google client (no trailing slash, `https`, matching host) and wait a minute.

---

## Light and dark appearance

- Moon/sun button in the top bar, Light/Dark buttons in **Profile & Settings**,
  and a floating toggle on the sign-in and error pages.
- The choice is stored in `localStorage` (`studyhub-theme`) and applied by an
  inline script before CSS loads, so there is no flash.
- First visit follows `prefers-color-scheme`; OS changes are followed until the
  student picks a theme. Open tabs stay in sync.
- The dashboard chart re-renders with theme-aware colours; Google's sign-in
  button keeps its required white branding in both themes.

---

## Testing

The suite runs against PostgreSQL and mocks S3, so no AWS credentials are
needed.

```powershell
# start the database exposed on 127.0.0.1:5433
docker compose -f compose.yaml -f compose.test.yaml up -d db
docker compose exec db psql -U studyhub -d postgres -c "CREATE DATABASE studyhub_test;"

$env:TEST_DATABASE_URL='postgresql+psycopg://studyhub:studyhub_dev_password@127.0.0.1:5433/studyhub_test'
.\.venv\Scripts\python.exe -m pytest -q
```

Current state: **82 passing tests**. Coverage includes registration/login/logout,
CSRF, course CRUD and duplicate codes, task CRUD/validation/filters, dashboard
statistics, material validation and S3 failures, presigned downloads, deletes,
cross-user ownership (404), profile updates, calendar isolation, password reset
tokens, forced rotation, session invalidation, rate limiting, proxy headers,
HSTS, timezone handling, OAuth account resolution, reminders (digest, dedupe,
force, retry, console, dry run, CLI), and the theme markup/assets.

---

## AWS deployment — what was done

Everything below was executed on the live instance. Values in angle brackets
are secrets and are **not** recorded here.

For the read-only inventory, the S3 round-trip check, expected outputs, and
copy-paste evidence capture, see [`AWS_CLI_OPERATIONS.md`](AWS_CLI_OPERATIONS.md).

### Resources created

| Resource | Value / setting |
| --- | --- |
| EC2 instance | Amazon Linux 2023, public subnet, Elastic IP |
| Security group | 22 from admin IP, 80/443 from anywhere, PostgreSQL never exposed |
| Data volume | 30 GB EBS (`/dev/nvme1n1`), ext4, mounted at `/mnt/studyhub-data` |
| Volume UUID | `cc947631-448c-4726-b598-1840dfe565ef` (in `/etc/fstab`, `nofail`) |
| S3 bucket | `studyhub-materials-1`, private, Block Public Access on |
| IAM role | `StudyHub-EC2-Role` attached to the instance (no access keys) |
| Domain | `studyhubs.duckdns.org` → Elastic IP (DuckDNS) |
| TLS | Let's Encrypt certificate, valid until **March 10, 2027**, auto-renew tested |
| Mail | Gmail SMTP with a Google App Password |
| App directory | `/opt/studyhub` (owned by `ec2-user`) |

### 1. Install and check Docker

```bash
sudo dnf install -y docker
sudo systemctl start docker
sudo systemctl enable docker
sudo systemctl enable --now docker
docker --version
sudo docker info
groups
```

Running `docker` without `sudo` initially failed with a permission error. The
user was added to the `docker` group and reconnected so the membership applied.
If `docker ps` still asks for permission, log out and back in (or run
`newgrp docker`).

### 2. Install Docker Compose and Buildx

`sudo dnf install docker-compose-plugin` was not available in the enabled
repositories, and the preinstalled Buildx was 0.12.2 while the project needs
≥ 0.17.0. Both were installed manually:

```bash
# Compose v2 plugin
sudo mkdir -p /usr/local/lib/docker/cli-plugins
sudo curl -SL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 \
  -o /usr/local/lib/docker/cli-plugins/docker-compose
sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
docker compose version

# Buildx 0.17.1 (an earlier "latest" download was invalid; inspect with `file`)
sudo curl -fL https://github.com/docker/buildx/releases/download/v0.17.1/buildx-v0.17.1.linux-amd64 \
  -o /usr/local/lib/docker/cli-plugins/docker-buildx
sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-buildx
docker buildx version
docker buildx ls
docker ps
```

Checks used while diagnosing the invalid download:

```bash
sudo docker buildx version
sudo ls -lh /usr/local/lib/docker/cli-plugins/
sudo file /usr/local/lib/docker/cli-plugins/docker-buildx
sudo rm -f /usr/local/lib/docker/cli-plugins/docker-buildx
```

Verified: **Docker Buildx v0.17.1**.

### 3. Attach, format, and mount the EBS volume

```bash
lsblk                       # /dev/nvme0n1 = 25 GB root, /dev/nvme1n1 = 30 GB data
sudo file -s /dev/nvme1n1   # "data" = no filesystem yet
sudo mkfs -t ext4 /dev/nvme1n1

sudo mkdir -p /mnt/studyhub-data
sudo mount /dev/nvme1n1 /mnt/studyhub-data
df -h /mnt/studyhub-data
sudo blkid /dev/nvme1n1     # UUID=cc947631-448c-4726-b598-1840dfe565ef
```

Persist the mount:

```bash
sudo nano /etc/fstab
# UUID=cc947631-448c-4726-b598-1840dfe565ef /mnt/studyhub-data ext4 defaults,nofail 0 2

sudo mount -a
findmnt /mnt/studyhub-data
```

`nofail` lets the instance boot even if the volume is missing; `0 2` disables
dump and puts the check after the root filesystem.

### 4. Prepare PostgreSQL storage on the volume

```bash
sudo mkdir -p /mnt/studyhub-data/postgres
sudo chown -R 70:70 /mnt/studyhub-data/postgres   # postgres:16-alpine runs as uid/gid 70
ls -ld /mnt/studyhub-data/postgres
# drwxr-xr-x. 2 70 70 4096 Dec 10 13:58 /mnt/studyhub-data/postgres
```

Using 999 here (the Debian image's UID) makes the Alpine container crash-loop
with permission errors. Verify with
`docker run --rm postgres:16-alpine id postgres` → `uid=70(postgres)`.

### 5. Deploy the application

```bash
sudo mkdir -p /opt/studyhub
sudo chown -R ec2-user:ec2-user /opt/studyhub
ls -ld /opt/studyhub
```

From Windows:

```powershell
scp -i StudyHub-Key.pem studyhub-deploy.tar.gz ec2-user@<ELASTIC_IP>:/tmp/
```

On EC2:

```bash
cd /opt/studyhub
tar -xzf /tmp/studyhub-deploy.tar.gz
sudo find /opt/studyhub -type d -exec chmod 755 {} \;
sudo find /opt/studyhub -type f -exec chmod 644 {} \;
sudo chmod 755 /opt/studyhub/docker-entrypoint.sh
sudo chmod +x /opt/studyhub/scripts/*.sh
sudo chmod 600 /opt/studyhub/.env
```

Create `.env` before starting:

```bash
cd /opt/studyhub
cp deploy/.env.production.example .env
python3 -c "import secrets; print(secrets.token_hex(32))"   # SECRET_KEY
nano .env
chmod 600 .env
```

The production `.env` must contain
`POSTGRES_DATA_PATH=/mnt/studyhub-data/postgres`,
`APP_BASE_URL=https://studyhubs.duckdns.org`, `SESSION_COOKIE_SECURE=1`,
`TRUST_PROXY_HEADERS=1`, and `ENABLE_HSTS=1`; confirm all five after HTTPS is
working.

### 6. Validate and start the containers

```bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml config -q
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml up -d --build
sudo docker compose ps
sudo docker compose logs -f app
```

Containers:

- `studyhub-app-1` — Flask via Gunicorn, bound to `127.0.0.1:8000`
- `studyhub-db-1` — PostgreSQL 16, data on the EBS volume

Both reached a healthy state. On start, the entrypoint waits for the database,
runs `flask --app app init-db`, then launches Gunicorn.

### 7. Configure Nginx

```bash
sudo dnf install -y nginx certbot python3-certbot-nginx
sudo systemctl enable --now nginx

sudo cp deploy/nginx/studyhub.conf /etc/nginx/sites-available/studyhub.conf
sudo ln -s /etc/nginx/sites-available/studyhub.conf /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nano /etc/nginx/sites-available/studyhub.conf   # server_name studyhubs.duckdns.org
sudo nginx -t && sudo systemctl reload nginx
```

Nginx proxies to `127.0.0.1:8000` and passes `X-Forwarded-*`, which is why
`TRUST_PROXY_HEADERS=1` is required in production. If your Nginx build does not
include `sites-enabled`, place the file in `/etc/nginx/conf.d/studyhub.conf`
instead.

### 8. Test the app and HTTPS

```bash
curl -fsS http://127.0.0.1:8000/healthz          # {"status":"ok"}
curl -I http://studyhubs.duckdns.org             # 301 to https
curl -i https://studyhubs.duckdns.org/healthz    # HTTP/1.1 200 OK
```

### 9. Install the TLS certificate

```bash
sudo certbot --nginx -d studyhubs.duckdns.org
sudo certbot renew --dry-run
```

Certificate valid until **March 10, 2027**; renewal is automatic. Certbot edited
the Nginx server block in place, so the copy in `deploy/nginx/studyhub.conf`
remains the HTTP-first template.

### 10. Configure and test S3

```bash
aws sts get-caller-identity                       # confirms StudyHub-EC2-Role
aws s3api head-bucket --bucket studyhub-materials-1
aws s3 ls s3://studyhub-materials-1/

echo "StudyHub S3 integration test" > /tmp/studyhub-s3-test.txt
aws s3 cp /tmp/studyhub-s3-test.txt s3://studyhub-materials-1/diagnostics/studyhub-s3-test.txt
aws s3 cp s3://studyhub-materials-1/diagnostics/studyhub-s3-test.txt /tmp/studyhub-s3-downloaded.txt
diff /tmp/studyhub-s3-test.txt /tmp/studyhub-s3-downloaded.txt
aws s3 rm s3://studyhub-materials-1/diagnostics/studyhub-s3-test.txt
```

All AWS CLI checks passed. This proves the CLI and role; it does not prove the
website's upload/download path — do that with a real browser session.

### 11. Test Gmail and reminders

```bash
sudo docker compose exec app flask --app app check-mail
sudo docker compose exec app flask --app app send-test-email <your address>
sudo docker compose exec app flask --app app notify-due-tasks --dry-run
```

The test email was delivered. The reminder dry run completed; there were no
matching tasks at the time.

### 12. Diagnose Google OAuth

Google returned `Error 400: redirect_uri_mismatch`. The investigation:

```bash
grep -RniE 'redirect_uri|google.*callback|callback.*google|GOOGLE_CLIENT' app/
```

Relevant code:

```
app/config.py:117   # <APP_BASE_URL>/auth/oauth/google/callback
app/config.py:119   GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
app/config.py:120   GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
app/routes/auth.py:234  redirect_uri = url_for("auth.oauth_callback", provider=provider, _external=True)
app/routes/auth.py:236  return client.authorize_redirect(redirect_uri)
```

The app therefore sends:

```
https://studyhubs.duckdns.org/auth/oauth/google/callback
```

Add that exact URI, plus the authorized JavaScript origin
`https://studyhubs.duckdns.org`, in Google Cloud Console → Credentials → your
OAuth client. No code change is needed.

---

## Operations runbook

### Daily checks

```bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml ps
curl -fsS https://studyhubs.duckdns.org/healthz
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml logs --tail=100 app
```

### Restart / stop

```bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml restart app
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml down      # keeps EBS data
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml down -v   # DANGER: deletes the named volume only
```

PostgreSQL data lives outside the containers, so `down` and `up` are safe.

### Redeploy a new build

```powershell
# on Windows, rebuild the bundle (excludes .env, tests, caches)
tar -czf studyhub-deploy.tar.gz --exclude=__pycache__ --exclude=*.pyc --exclude=.env `
  Dockerfile docker-entrypoint.sh requirements.txt compose.yaml .dockerignore `
  app deploy scripts README.md PROJECT_DOCUMENTATION.md ARCHITECTURE.md architecture.svg architecture.png `
  DOCKER_ARCHITECTURE.md docker-architecture.svg docker-architecture.png `
  AWS_CLI_OPERATIONS.md INSTANCE_TESTING.md .env.example
scp -i StudyHub-Key.pem studyhub-deploy.tar.gz ec2-user@<ELASTIC_IP>:/tmp/
```

```bash
cd /opt/studyhub
tar -xzf /tmp/studyhub-deploy.tar.gz       # .env is not in the archive, so it is preserved
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml up -d --build
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml ps
```

`init-db` runs on container start and adds any new tables/columns.

### Start on boot

```bash
sudo cp deploy/systemd/studyhub.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now studyhub
```

### Database shell

```bash
sudo docker compose exec db psql -U studyhub -d studyhub
```

### Backups

```bash
sudo mkdir -p /var/backups/studyhub
sudo crontab -e
# 15 2 * * * /opt/studyhub/scripts/backup-db.sh >> /var/log/studyhub-backup.log 2>&1
sudo ./scripts/backup-db.sh
```

Restore (test this on a scratch database before relying on it):

```bash
gunzip -c /var/backups/studyhub/studyhub-<timestamp>.dump.gz \
  | sudo docker compose exec -T db pg_restore -U studyhub -d studyhub --clean --if-exists
```

Set `BACKUP_S3_URI` to copy dumps off the instance; also schedule EBS
snapshots (AWS Backup or `aws ec2 create-snapshot`).

### Certificate renewal

Certbot installs its own timer. Check it with:

```bash
sudo systemctl list-timers | grep certbot
sudo certbot renew --dry-run
```

### Reminder timer

```bash
sudo systemctl enable --now studyhub-reminders.timer
sudo systemctl status studyhub-reminders.timer
sudo journalctl -u studyhub-reminders.service -n 50
```

### Change configuration

```bash
sudo nano /opt/studyhub/.env
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml up -d
```

Changing `SECRET_KEY` logs everyone out and invalidates outstanding reset links.

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `Error 400: redirect_uri_mismatch` | Redirect URI absent/mismatched in Google console | Add `https://studyhubs.duckdns.org/auth/oauth/google/callback` and the JS origin |
| `permission denied ... docker.sock` | User not in `docker` group yet | Log out/in, or `newgrp docker` |
| `docker compose` missing | Plugin not installed | Install to `/usr/local/lib/docker/cli-plugins/docker-compose` |
| `buildx` too old | Preinstalled 0.12.2 | Install Buildx ≥ 0.17.1 |
| `studyhub-db-1` crash-loop, permission denied | EBS dir owned by wrong UID | `chown -R 70:70 /mnt/studyhub-data/postgres` |
| 502 from Nginx | App container down or unhealthy | `docker compose ps`, `logs app`, `curl 127.0.0.1:8000/healthz` |
| `curl http://IP:8000` times out | Expected: prod overlay binds loopback | Use Nginx/HTTPS or an SSH tunnel |
| Login "works" but session does not stick | `SESSION_COOKIE_SECURE=1` without HTTPS | Use HTTPS first, then enable the flag |
| Email `535 BadCredentials` | Wrong/revoked App Password, or wrong Google account | Regenerate the App Password, match `MAIL_USERNAME` |
| Reminder email says localhost link | `APP_BASE_URL` wrong | Set `https://studyhubs.duckdns.org`, restart |
| Cert renewal fails | Port 80 blocked or DNS changed | Open 80, verify the DuckDNS A record, rerun `certbot renew` |
| Uploads fail | Missing bucket/role/config | Check `S3_BUCKET_NAME`, `AWS_REGION`, `aws sts get-caller-identity` |
| Disk full | Logs or old images | `docker system df`, prune unused images, check `/var/log` |

---

## Teardown

Teardown is irreversible once the database volume and bucket are deleted. Take
a backup first if there is any chance you will need the data.

### Local

```powershell
docker compose down        # stop app + db (same project for every overlay), keep volumes
docker compose down -v     # also delete the local PostgreSQL volume
```

Remove `.venv` and `.pytest_cache` by hand if you want a clean checkout. The
`.env` file is ignored by Git; delete it separately if it holds real secrets.

### Production (AWS)

Run these on EC2 unless marked otherwise. Start by running
`./scripts/aws-inventory.sh` to confirm exactly which resources exist.

**1. Stop the schedules and containers.**

```bash
sudo systemctl disable --now studyhub-reminders.timer studyhub-reminders.service
sudo systemctl disable --now studyhub.service
cd /opt/studyhub
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml down
```

Do **not** add `-v` here: it deletes named volumes, and the database data lives
on the EBS volume, not in a named volume.

**2. Final backup (optional).**

```bash
sudo ./scripts/backup-db.sh
sudo ls -lh /var/backups/studyhub
```

Copy any dump off the instance before deleting the volume.

**3. Empty S3 (only if the study materials are no longer needed).**

```bash
aws s3 rm s3://studyhub-materials-1 --recursive
aws s3 ls  s3://studyhub-materials-1          # must list nothing
```

**4. Terminate compute and delete storage.** Run steps 4–7 from a workstation
with a profile (or with the role's credentials), not from inside the instance
you are terminating.

```bash
aws ec2 terminate-instances --instance-ids <instance-id>
aws ec2 wait instance-terminated --instance-ids <instance-id>

# the data volume has DeleteOnTermination=false, so it survives termination
aws ec2 describe-volumes \
  --filters Name=status,Values=available \
  --query 'Volumes[].{ID:VolumeId,Size:Size,AZ:AvailabilityZone,Name:Tags[?Key==`Name`]|[0].Value}' \
  --output table
aws ec2 delete-volume --volume-id <data-volume-id>
```

- Delete any snapshots you created (`aws ec2 describe-snapshots --owner-ids self`
  then `aws ec2 delete-snapshot --snapshot-id <id>`).
- Release the Elastic IP (`aws ec2 release-address --allocation-id <id>`);
  unassociated Elastic IPs are billed.
- Delete the security group once no instance uses it.
- Delete the key pair (`aws ec2 delete-key-pair --key-name <name>`) and remove
  `StudyHub-Key.pem` from the workstation.

**5. IAM role.**

Remove the role from the instance profile, remove the profile from the role,
detach any managed policies, delete the profile, then delete the role:

```bash
aws iam remove-role-from-instance-profile \
  --instance-profile-name <profile-name> --role-name StudyHub-EC2-Role
aws iam delete-instance-profile --instance-profile-name <profile-name>
aws iam list-attached-role-policies  --role-name StudyHub-EC2-Role
aws iam list-role-policies           --role-name StudyHub-EC2-Role
aws iam detach-role-policy --role-name StudyHub-EC2-Role --policy-arn <arn>
aws iam delete-role-policy --role-name StudyHub-EC2-Role --policy-name <name>
aws iam delete-role --role-name StudyHub-EC2-Role
```

**6. Bucket and DNS.**

```bash
aws s3api delete-bucket --bucket studyhub-materials-1 --region <region>
```

In the AWS Console check that the bucket is gone, then delete the
`studyhubs` record in DuckDNS. Remove the OAuth client and revoke the Gmail
App Password (Google Account → Security → App passwords) so no credentials
remain valid.

**7. Final check.**

From a workstation, confirm the account is clean:

```bash
aws ec2 describe-instances --query 'Reservations[].Instances[].InstanceId' --output text
aws ec2 describe-volumes   --query 'Volumes[].VolumeId' --output text
aws s3 ls s3://studyhub-materials-1      # should report the bucket does not exist
```

Check the Billing → Cost Explorer page a day later: volume, snapshot, and
unassociated Elastic IP charges can continue after the instance is gone.

> **Just pausing instead of tearing down?** `aws ec2 stop-instances` stops
> compute billing but keeps the EBS volume, snapshots, Elastic IP, and bucket,
> and the site stays offline. Start it again later with `aws ec2
> start-instances`, then `sudo docker compose ... up -d` and
> `sudo systemctl start nginx studyhub-reminders.timer`.

---

## Production checklist

Verified on the live instance:

- [x] Docker, Compose v2, and Buildx ≥ 0.17 installed
- [x] EBS volume formatted, mounted, and persisted in `/etc/fstab`
- [x] PostgreSQL directory owned by `70:70`
- [x] Containers built and healthy (`studyhub-app-1`, `studyhub-db-1`)
- [x] Nginx + Let's Encrypt certificate, HTTP → HTTPS redirect
- [x] Certificate renewal dry run passes
- [x] S3 bucket + instance role, CLI round-trip verified
- [x] Gmail SMTP authentication and real test email
- [x] `notify-due-tasks --dry-run` executes in the container
- [x] Public `https://studyhubs.duckdns.org/healthz` returns 200

Still to do / confirm:

- [ ] Google Cloud Console: production redirect URI + JS origin (currently `redirect_uri_mismatch`)
- [ ] Publish the OAuth consent screen (otherwise only test users can sign in)
- [ ] Install/enable `studyhub.service` and `studyhub-reminders.timer`
- [ ] Verify `SESSION_COOKIE_SECURE=1`, `TRUST_PROXY_HEADERS=1`, `ENABLE_HSTS=1`
- [ ] Upload/download a material through the website (not just the AWS CLI)
- [ ] Schedule `backup-db.sh`, set `BACKUP_S3_URI`, and test a restore
- [ ] EBS snapshot schedule (AWS Backup)
- [ ] CloudWatch alarms + budget alert
- [ ] Replace Gmail with Amazon SES before the class grows
- [ ] Rebuild `studyhub-deploy.tar.gz` after code changes

---

## Known limitations

- Email addresses cannot be changed from the profile page.
- Local registration does not verify email ownership; see the note below.
- Email is sent synchronously in the request; a slow SMTP server slows the
  request that triggered it.
- No background job queue. The reminder job is a scheduled CLI command.
- Rate limits use per-worker memory (`memory://`), so two Gunicorn workers allow
  roughly twice the configured limit. Use Redis to share counters.
- A single EC2 instance is a single point of failure; there is no horizontal
  scaling or load balancer.
- Database migrations are handled with `db.create_all()` plus small
  compatibility fixes; there is no Alembic history.
- Gmail's ~500 messages/day limit is the practical ceiling until SES is enabled.
- The site depends on CDNs for Bootstrap, Bootstrap Icons, fonts, Chart.js, and
  FullCalendar.

> **Security note for a public launch:** local sign-up accepts any email address
> without verification. Someone can register using an address they do not own,
> and if the real owner later signs in with Google, the account is linked by
> email while the original password still works. Before opening registration to
> the public, either add email verification or make the app OAuth-only.
