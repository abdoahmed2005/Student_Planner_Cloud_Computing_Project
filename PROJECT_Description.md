# Student Study Planner — Full Build Prompt

You are a senior full-stack developer and software architect. Build a complete, working web application called **Student Study Planner — Cloud-Based Academic Task & Resource System** in the current repository.

This is an implementation task, not a design exercise. Do not stop at scaffolding, mockups, or a frontend prototype. Every page, form, button, filter, and action you ship must work end to end against Flask and PostgreSQL, and every study-material file must be stored in a private Amazon S3 bucket.

You have shell access. Inspect the repository, run the application, run tests, read error output, and fix problems. Never claim something works unless you have verified it.

---

## 1. Repository context and first action

The project root is a greenfield application repository. It currently contains only:

```
Cloud_Project/
└── Docs/
    ├── MileStone_1_Proposal.pdf
    ├── MileStone-1-Proposal.pdf
    └── mermaid-diagram.png
```

Rules:

- Inspect the existing files before writing anything, as instructed below.
- Do **not** modify, delete, move, or overwrite anything inside `Docs/`. It is reference material only.
- Do not initialize a Git repository or make commits unless explicitly asked.
- Reuse anything that already works; otherwise create the project from scratch.
- Do not create fake dashboard data, placeholder statistics, or seed records. Empty states must be real empty states.

Before writing code, reply with:

1. A short summary of what exists in the repository.
2. The implementation plan for the stages in Section 14.
3. Any assumptions you are making.

After presenting the plan, continue directly with Stage 1. Do not wait for approval unless a genuinely blocking ambiguity would cause significant rework. When a minor product decision is unclear, choose the simplest option that satisfies the requirements and document it.

---

## 2. Product goal

Build a modern, responsive academic management platform where a university student can:

- Create an individual account and log in securely.
- Organize their courses.
- Create and track assignments, quizzes, projects, and study tasks.
- Track deadlines and overdue work.
- Upload lecture notes, PDFs, and documents to private cloud storage.
- View their academic progress on a personalized dashboard.
- See deadlines in a calendar view.
- Manage their profile and password.

Each student must only ever see and modify their own data. This ownership rule applies to every query, page, filter, download, and mutation.

---

## 3. Required technology stack

### Frontend

- HTML5
- CSS3
- Bootstrap 5.3
- Vanilla JavaScript
- Bootstrap Icons
- Chart.js for progress visualization
- FullCalendar for the deadline calendar

### Backend

- Python 3.12
- Flask 3.x
- Flask Blueprints
- Flask-SQLAlchemy 3.x / SQLAlchemy 2.x
- Flask-Login
- Flask-WTF `CSRFProtect`
- Werkzeug password hashing
- boto3
- Gunicorn for production serving

### Database

- PostgreSQL 16

### Cloud and deployment

- Docker
- Docker Compose
- AWS EC2 for application hosting
- AWS EBS for persistent PostgreSQL data
- AWS S3 for uploaded study materials
- AWS IAM LabRole / instance profile for S3 access
- AWS VPC with a public subnet and a documented private subnet

The application must work in both local development and AWS deployment without code changes. Behavior must be controlled by environment variables.

Suggested Python dependencies:

```text
Flask~=3.1
Flask-SQLAlchemy~=3.1
Flask-Login~=0.6
Flask-WTF~=1.2
SQLAlchemy~=2.0
psycopg[binary]~=3.2
boto3~=1.35
gunicorn~=23.0
python-dotenv~=1.0
```

Development dependencies (separate `requirements-dev.txt`):

```text
pytest~=8.3
```

Pin versions with `~=` as shown. Do not add a frontend build system, Node.js, React, or a separate SPA.

---

## 4. Architecture

### Runtime architecture

```text
Student browser
    -> Internet
    -> AWS Internet Gateway
    -> EC2 instance (public subnet)
        -> Docker Compose
            -> Flask application container (Gunicorn, port 8000)
            -> PostgreSQL container (not published; private Docker network only)
                -> EBS-mounted data directory
            -> Flask -> Amazon S3 (private bucket, via IAM LabRole)

Private subnet: created and documented, reserved for internal resources.
The Compose stack runs on the EC2 instance in the public subnet, not inside the private subnet.
```

Calls out:

- Only the Flask container publishes a host port. The PostgreSQL container must never publish `5432` to the EC2 host or the internet.
- Flask reaches PostgreSQL through the Docker service name `db` on an internal Docker network.
- PostgreSQL data is persisted to a named Docker volume locally and to an EBS-mounted directory on AWS.
- The S3 bucket is private. Users never receive public object URLs. Downloads use short-lived presigned URLs or a secure backend stream.
- boto3 must use the default AWS credential chain. On EC2 that resolves to the instance profile (IAM LabRole). Never hardcode access keys.

### Application architecture

Use an application factory and separate backend concerns:

```text
Student_Study_Planner/
├── app/
│   ├── __init__.py              # create_app(), extensions, error handlers, CLI
│   ├── config.py                # environment-driven configuration
│   ├── extensions.py            # db, login_manager, csrf
│   ├── constants.py             # priorities, statuses, allowed file types
│   ├── models/
│   │   ├── __init__.py
│   │   ├── user.py
│   │   ├── course.py
│   │   ├── task.py
│   │   └── material.py
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── auth.py
│   │   ├── dashboard.py
│   │   ├── courses.py
│   │   ├── tasks.py
│   │   ├── materials.py
│   │   ├── calendar.py
│   │   └── profile.py
│   ├── services/
│   │   ├── __init__.py
│   │   ├── s3_service.py
│   │   ├── stats_service.py
│   │   └── validation.py
│   ├── templates/
│   └── static/
│       ├── css/app.css
│       └── js/app.js, calendar.js, dashboard.js
├── deploy/                      # production env template, Nginx, systemd, Compose overlay
├── scripts/                     # database backup and post-deploy smoke checks
├── tests/
├── Dockerfile
├── compose.yaml
├── docker-entrypoint.sh
├── requirements.txt
├── requirements-dev.txt
├── .env.example
├── .dockerignore
├── .gitignore
└── README.md
```

Keep routes thin:

1. Parse and validate the request.
2. Enforce authentication and ownership.
3. Call a service or model operation.
4. Commit or roll back.
5. Flash a message and redirect, or render a template with errors.

Do not put business logic in Jinja templates. Do not put every route in one file.

Use server-rendered Jinja pages with normal HTML form submissions as the primary interaction model. This is deliberately simpler and more reliable than building a separate JSON API plus a JavaScript SPA. The only JSON endpoint required is the calendar events feed. All mutations must still go through Flask and PostgreSQL.

---

## 5. Configuration and secrets

Create `.env.example` with every required variable and safe placeholder values. Create `.gitignore` that excludes `.env`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, and local database/backup files. Never commit real credentials.

Required application settings:

| Variable | Purpose | Example |
|---|---|---|
| `SECRET_KEY` | Flask session signing | long random hex |
| `FLASK_DEBUG` | Debug mode | `0` |
| `DATABASE_URL` | SQLAlchemy PostgreSQL URL | `postgresql+psycopg://studyhub:password@db:5432/studyhub` |
| `POSTGRES_USER` | DB user | `studyhub` |
| `POSTGRES_PASSWORD` | DB password | strong password |
| `POSTGRES_DB` | DB name | `studyhub` |
| `POSTGRES_DATA_PATH` | Local volume name or AWS bind path | `pgdata` / `/mnt/ebs/postgres` |
| `APP_PORT` | Host port mapped to Gunicorn | `8000` local / `80` AWS |
| `S3_BUCKET_NAME` | Private bucket | `studyhub-materials-...` |
| `AWS_REGION` | Bucket region | `us-east-1` |
| `S3_PRESIGN_EXPIRY` | Download URL lifetime in seconds | `300` |
| `MAX_UPLOAD_MB` | Upload size limit | `25` |
| `PASSWORD_MAX_AGE_DAYS` | Days before a password must be changed | `90` |
| `PASSWORD_RESET_MAX_AGE` | Reset token lifetime in seconds | `3600` |
| `MAIL_SERVER` / `MAIL_PORT` | SMTP relay; blank server logs email to the console | `smtp.example.com` / `587` |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | SMTP credentials | — |
| `MAIL_USE_TLS` | STARTTLS toggle | `1` |
| `MAIL_USE_SSL` | Implicit TLS/SMTPS toggle (port 465) | `0` |
| `MAIL_DEFAULT_SENDER` | From address for reset emails | `StudyHub <no-reply@studyhub.local>` |
| `APP_BASE_URL` | Public origin used in reset links | `https://studyhub.example.com` |
| `TEST_DATABASE_URL` | Test database only | `postgresql+psycopg://...` |

Rules:

- Fail fast with a clear error if `SECRET_KEY` or `DATABASE_URL` is missing.
- Do not use a default production secret. A development fallback is acceptable only when `FLASK_DEBUG=1`, and it must log a warning.
- The S3 bucket name may be absent at startup, but any upload attempt must fail with a clear, user-friendly configuration error rather than a stack trace.
- Keep `.env` out of the Docker image via `.dockerignore`.
- Generate the Flask secret with `python -c "import secrets; print(secrets.token_hex(32))"` and document this in the README.

---

## 6. Database design

Use PostgreSQL with SQLAlchemy models, foreign keys, indexes, and database-level constraints. All timestamps are stored in UTC. All due dates are date-only values (`DATE`), which keeps "today", "overdue", and calendar semantics simple and timezone-safe.

### users

| Column | Type | Constraints |
|---|---|---|
| `id` | integer | primary key |
| `full_name` | varchar(120) | not null |
| `email` | varchar(255) | not null, unique, stored lowercase |
| `password_hash` | varchar(255) | not null |
| `created_at` | timestamptz | not null, default UTC now |

### courses

| Column | Type | Constraints |
|---|---|---|
| `id` | integer | primary key |
| `user_id` | integer | FK `users.id`, not null, indexed |
| `course_name` | varchar(150) | not null |
| `course_code` | varchar(20) | not null, normalized uppercase |
| `description` | text | nullable |
| `instructor` | varchar(120) | nullable |
| `semester` | varchar(50) | nullable |
| `created_at` | timestamptz | not null, default UTC now |

Constraints:

- `UNIQUE (user_id, course_code)` so one student cannot create duplicate course codes, while different students may use the same code.
- Index on `user_id`.

### tasks

| Column | Type | Constraints |
|---|---|---|
| `id` | integer | primary key |
| `user_id` | integer | FK `users.id`, not null, indexed |
| `course_id` | integer | FK `courses.id`, not null, indexed |
| `title` | varchar(200) | not null |
| `description` | text | nullable |
| `due_date` | date | not null, indexed |
| `priority` | varchar(10) | not null, check in (`Low`, `Medium`, `High`) |
| `status` | varchar(20) | not null, default `Pending`, check in (`Pending`, `In Progress`, `Completed`) |
| `created_at` | timestamptz | not null, default UTC now |
| `updated_at` | timestamptz | not null, default UTC now, updated on change |

Constraints and indexes:

- Composite indexes on `(user_id, due_date)` and `(user_id, status)`.
- Check constraints for priority and status.
- A task must reference a course owned by the same user. Enforce this in application logic before insert/update; the database foreign key alone cannot express it.

### study_materials

| Column | Type | Constraints |
|---|---|---|
| `id` | integer | primary key |
| `user_id` | integer | FK `users.id`, not null, indexed |
| `course_id` | integer | FK `courses.id`, not null, indexed |
| `title` | varchar(200) | not null |
| `description` | text | nullable |
| `original_filename` | varchar(255) | not null |
| `s3_key` | varchar(512) | not null, unique |
| `file_type` | varchar(100) | not null |
| `file_size` | bigint | not null, check > 0 |
| `uploaded_at` | timestamptz | not null, default UTC now |

### Relationships

- User 1:N courses.
- User 1:N tasks.
- User 1:N study materials.
- Course 1:N tasks.
- Course 1:N study materials.

Use `ondelete="CASCADE"` on course-owned rows. When a course is deleted, its tasks and materials are removed. The materials service must delete the corresponding S3 objects after the database commit, best effort, and log any failures. The delete-confirmation UI must show the number of tasks and materials that will be removed.

User deletion is not a feature of this application.

### Schema creation

Provide a `flask --app app init-db` CLI command that runs `db.create_all()`. The Docker entrypoint runs it before starting Gunicorn. It must be idempotent and safe to run on every start. Do not add Alembic migrations for this scope; document that a schema change during development requires recreating the volume or adding migrations later.

---

## 7. Authentication and authorization

### Registration

- Fields: full name, email, password, confirm password.
- Normalize: trim strings, lowercase email, uppercase course codes where relevant.
- Validate full name (2-120 characters), a reasonable email format, and password strength.
- Password: minimum 8 characters, containing at least one letter and one digit.
- Confirm password must match.
- Reject duplicate email case-insensitively with a clear field error.
- Hash the password with Werkzeug (`generate_password_hash`). Never store or log plaintext passwords.
- On success, log the user in and redirect to the dashboard with a success message.
- Preserve submitted non-password values when re-rendering validation errors.

### Login

- Email and password fields.
- Normalize email before lookup.
- Use `check_password_hash`.
- On failure, show a generic message such as "Invalid email or password" (do not reveal whether the account exists).
- Support a safe `next` redirect only for local relative paths; reject external URLs.
- On success, redirect to the dashboard or the safe `next` target.
- Show clear validation errors for empty or malformed input.

### Sessions and logout

- Flask-Login with `login_required` on every application route except auth pages, static assets, and `/healthz`.
- Set `login_manager.session_protection = "strong"`.
- Configure `SESSION_COOKIE_HTTPONLY=True` and `SESSION_COOKIE_SAMESITE="Lax"`.
- `SESSION_COOKIE_SECURE=True` only when served over HTTPS; the Learner Lab demo may run over HTTP, so drive this from an environment variable.
- Logout must be a POST request protected by CSRF, then clear the session and redirect to login.

### Password reset by email

- Provide `GET, POST /auth/forgot-password` and `GET, POST /auth/reset-password/<token>`.
- The request form accepts an email address and always shows the same generic confirmation, whether or not the account exists.
- Only send an email when the account exists. Email is sent through SMTP when `MAIL_SERVER` is configured; otherwise write the message to the application log (development "console mode"). Support STARTTLS (port 587) and implicit TLS/SMTPS (port 465) via `MAIL_USE_TLS` / `MAIL_USE_SSL`.
- Sign the reset token with `SECRET_KEY` using `itsdangerous`. Include a fingerprint of the current password hash so the token becomes invalid after any password change (effectively single-use). Expire tokens after `PASSWORD_RESET_MAX_AGE` (default 3600 seconds).
- The reset form requires the same password strength rules and rejects reuse of the current password. On success, update `password_changed_at`, show a success message, and redirect to login.
- Never reveal whether an email is registered. Do not log plaintext passwords or tokens in production.
- Build reset links from `APP_BASE_URL` when set; otherwise derive them from the request host.

### Password rotation

- Store `password_changed_at` on every user (set at registration, reset, and password change).
- Require a password change every `PASSWORD_MAX_AGE_DAYS` (default 90). While expired, every request except logout, login, static assets, `/healthz`, and the reset/expiry pages redirects to `/auth/password-expired`.
- The expiry page requires the current password and a new password, enforces the same strength rules, rejects the current password, and updates the timestamp on success.
- Changing or resetting a password must invalidate other active sessions. Store a fingerprint of the password hash in the session at login and compare it on each request; sign out mismatches.

### Ownership enforcement

Every user-owned query must include the authenticated user ID:

```python
course = db.session.scalar(
    db.select(Course).where(
        Course.id == course_id,
        Course.user_id == current_user.id,
    )
)
if course is None:
    abort(404)
```

Apply the same pattern to tasks and materials. Return `404` rather than `403` for records owned by another user so you do not reveal that the record exists. Never trust a hidden form field or URL parameter for `user_id`; always take it from `current_user`.

Validate that a task's or material's `course_id` belongs to the current user before saving. A user must not be able to attach records to another user's course by editing the HTML.

### CSRF

Enable `CSRFProtect` globally. Include `{{ csrf_token() }}` in every form and send the token in the `X-CSRFToken` header for any JavaScript `fetch`/`POST` request. Add `<meta name="csrf-token" content="{{ csrf_token() }}">` to the base layout.

---

## 8. Backend routes

Implement these routes with Flask Blueprints. All application routes require login unless noted.

### Authentication — `/auth`

| Method | Path | Purpose |
|---|---|---|
| GET, POST | `/auth/register` | Registration form and submission |
| GET, POST | `/auth/login` | Login form and submission |
| POST | `/auth/logout` | Log out |
| GET, POST | `/auth/forgot-password` | Request a password reset link |
| GET, POST | `/auth/reset-password/<token>` | Choose a new password from a reset link |
| GET, POST | `/auth/password-expired` | Forced password change after 90 days |

### Dashboard — `/`

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Personalized dashboard |

### Courses — `/courses`

| Method | Path | Purpose |
|---|---|---|
| GET | `/courses` | List all courses owned by the user |
| POST | `/courses` | Create a course |
| GET | `/courses/<int:course_id>` | Course detail with its tasks and materials |
| POST | `/courses/<int:course_id>/edit` | Update a course |
| POST | `/courses/<int:course_id>/delete` | Delete a course and its related records |

### Tasks — `/tasks`

| Method | Path | Purpose |
|---|---|---|
| GET | `/tasks` | List, search, filter, sort, paginate |
| POST | `/tasks` | Create a task |
| POST | `/tasks/<int:task_id>/edit` | Update a task |
| POST | `/tasks/<int:task_id>/status` | Quick status change / mark complete |
| POST | `/tasks/<int:task_id>/delete` | Delete a task |

Task list query parameters:

- `q` — search in title and description (max 100 characters).
- `status` — `all`, `Pending`, `In Progress`, `Completed`, `Overdue`.
- `priority` — `all`, `Low`, `Medium`, `High`.
- `course` — course ID.
- `sort` — `due_asc` (default), `due_desc`, `priority`, `created_desc`.
- `page` — pagination, 12 tasks per page.

Tasks in "Overdue" are those with `due_date < today` and `status != "Completed"`. Preserve the current filters in pagination links and redirects.

### Study materials — `/materials`

| Method | Path | Purpose |
|---|---|---|
| GET | `/materials` | List materials with course filter and search |
| POST | `/materials/upload` | Validate and upload a file to S3 |
| GET | `/materials/<int:material_id>/download` | Ownership check, then redirect to presigned URL |
| POST | `/materials/<int:material_id>/delete` | Delete metadata and S3 object |

### Calendar — `/calendar`

| Method | Path | Purpose |
|---|---|---|
| GET | `/calendar` | Calendar page |
| GET | `/calendar/events.json` | Authenticated JSON feed of the user's tasks |

### Profile — `/profile`

| Method | Path | Purpose |
|---|---|---|
| GET | `/profile` | Account information and settings |
| POST | `/profile` | Update full name |
| POST | `/profile/password` | Change password (requires current password) |

### Health — `/healthz`

| Method | Path | Purpose |
|---|---|---|
| GET | `/healthz` | Unauthenticated health check; verify DB connectivity with `SELECT 1`; return 200 or 503 |

The health endpoint must not expose configuration, credentials, or stack traces.

Use POST for all mutations. Never mutate state on GET. Use clear flash messages with categories `success`, `danger`, `warning`, and `info`.

---

## 9. Feature behavior

### 9.1 Dashboard

The dashboard must be computed from PostgreSQL on every request, not hardcoded. Show summary cards for:

- Total courses.
- Total tasks.
- Pending tasks.
- In-progress tasks.
- Completed tasks.
- Overdue tasks.

Additional sections:

1. **Upcoming Deadlines** — incomplete tasks due from today through the next 7 days, ordered by due date, limited to 5.
2. **Today's Tasks** — incomplete tasks with `due_date == today`.
3. **Recent Activity** — the 8 most recently updated tasks, labeled honestly (for example, "Task updated" or "Task completed"). Do not invent a separate audit table for this scope.
4. **Study Progress** — overall completion percentage `completed / total * 100` (0% when there are no tasks), shown as a doughnut chart and a progress bar, plus per-course completion bars.
5. **Quick Actions** — links to create a course, create a task, and upload a material. Use deep links such as `/courses?new=1`, `/tasks?new=1`, `/materials?upload=1` that automatically open the relevant modal.

Compute statistics with SQL aggregate queries, not by loading every task into Python. Use the authenticated user's ID in every aggregate.

### 9.2 Courses

- List as responsive cards or a clean table with name, code, instructor, semester, task count, material count, and progress.
- Create, edit, and delete through modals or focused forms.
- Validate required name and code; trim values; uppercase course codes.
- Reject duplicate `(user_id, course_code)` with a friendly error.
- Course detail page shows course information, its tasks (with status/priority badges), and its materials (with download/delete actions).
- Delete requires a confirmation modal that names the course and shows how many tasks and materials will be deleted.
- Empty state: "No courses yet" with a clear add-course action.

### 9.3 Tasks

- Fields: title, description, course, due date, priority, status.
- Creation date is set by the backend; never accept it from the form.
- Validate title (1-200 characters), due date (valid date), priority, status, and course ownership.
- Past due dates are allowed so users can record already-overdue work.
- Provide quick actions to change status and mark complete.
- Provide search, filters, and sorting as described in Section 8.
- Visual indicators:
  - High priority: red badge.
  - Medium priority: amber badge.
  - Low priority: green or slate badge.
  - Pending: slate badge.
  - In Progress: blue badge.
  - Completed: green badge.
  - Overdue: red outline or red row accent, regardless of priority badge.
- Show empty states for no tasks and for no results matching filters.
- Support opening a task directly with `/tasks?focus=<id>` (for calendar links), which opens its edit modal.

### 9.4 Study materials

Supported file types (extension allowlist):

```text
.pdf .doc .docx .ppt .pptx .txt .md .xls .xlsx .png .jpg .jpeg
```

Limits and validation:

- Maximum 25 MB per file, configurable with `MAX_UPLOAD_MB`.
- Reject empty files, missing filenames, and disallowed extensions.
- Validate both extension and detected/supplied MIME type. Accept `application/octet-stream` only when the extension is on the allowlist.
- Use `werkzeug.utils.secure_filename` for display/download filename sanitization, but generate the S3 key independently with a UUID so collisions and path traversal are impossible.
- Set Flask `MAX_CONTENT_LENGTH` and handle `413` with a friendly page/toast.

S3 object key format:

```text
materials/user-{user_id}/course-{course_id}/{uuid4_hex}{extension}
```

Upload workflow:

1. Validate form fields, file, extension, and size.
2. Verify the course belongs to the current user.
3. Upload to the private bucket with `put_object` (or `upload_fileobj`) and the correct `ContentType`.
4. Insert the metadata row and commit.
5. If the database commit fails, delete the just-uploaded S3 object (best effort) and roll back so no orphaned metadata or misleading success message remains.
6. Show a success toast with the material title.

Download workflow:

1. Look up the material by ID **and** `user_id=current_user.id`; otherwise `404`.
2. Generate a presigned GET URL with `S3_PRESIGN_EXPIRY` seconds (default 300).
3. Set a safe `ResponseContentDisposition` attachment filename.
4. Redirect to the URL. Do not stream file bytes through Flask unless presigning is impossible.

Delete workflow:

1. Delete the metadata row and commit.
2. Delete the S3 object best effort; log failures.
3. Show success or a warning that storage cleanup will be retried.

Never store uploaded files on the application container filesystem. Never make the bucket public. Never expose AWS credentials to the browser.

### 9.5 Calendar

- Use FullCalendar 6 via CDN, with month and week/list views appropriate for deadlines.
- Fetch `/calendar/events.json`.
- Return only the current user's tasks, with `id`, `title`, `start` (ISO date), `allDay: true`, a link to `/tasks?focus=<id>`, and class names derived from priority/status.
- Overdue tasks must be visually distinct.
- Clicking an event opens the task edit view.
- Include a legend and an empty state.
- The calendar must remain usable on mobile.

### 9.6 Profile and settings

- Display full name, email (read-only), account creation date, course count, and task count.
- Update full name with validation.
- Change password: current password, new password, confirm new password. Verify the current password, enforce the same strength rules, reject reuse of the current password, hash, save, and show success.
- Provide a secure logout button (POST with CSRF).
- Do not allow email changes in this scope.

---

## 10. Frontend and UX specification

### Overall layout

- Fixed sidebar on desktop, collapsing into a Bootstrap offcanvas menu on tablet/mobile.
- Top navigation bar with the current page title, a mobile menu toggle, and a user menu showing initials and logout.
- Sidebar links: Dashboard, Courses, Tasks, Study Materials, Calendar, Profile.
- Active navigation state.
- Consistent page headers with title, short subtitle, and primary action button.

### Visual design

- Modern, student-focused, professional, uncluttered.
- Suggested palette:
  - Primary: `#4F46E5` indigo.
  - Accent: `#0EA5E9` sky.
  - Background: `#F8FAFC`.
  - Dark text: `#0F172A`.
  - Success: `#16A34A`.
  - Warning: `#F59E0B`.
  - Danger: `#DC2626`.
- White cards, 12-16px radii, subtle shadows, generous spacing.
- Sidebar in dark slate/indigo with light text and a clear active pill.
- Typography: Inter with a system-font fallback.
- Icon chips for summary cards using Bootstrap Icons.
- Do not use loud gradients, emojis as UI icons, or inconsistent one-off styles.

### Components and interactions

- Dashboard summary cards with icon, label, value, and contextual secondary text.
- Progress bars and Chart.js doughnut chart.
- Responsive tables inside `.table-responsive`.
- Status and priority badges.
- Bootstrap modals for add/edit forms, uploads, and delete confirmations.
- Flash messages rendered as Bootstrap toasts (top-right), auto-dismissing after 4 seconds for success and remaining longer for errors. Provide an accessible `aria-live` region.
- Confirmation modal before every destructive action; never use bare `window.confirm()`.
- Submit buttons show a spinner and become disabled during submission to prevent double submits.
- Inline field-level validation errors; preserve entered values after a failed submit; reopen the relevant modal automatically when it contained errors.
- Pagination and filter state preserved in URLs.
- Empty states with a short explanation and a call to action.
- Loading indicators for calendar/chart initialization where appropriate.
- Keyboard-accessible controls, visible focus styles, proper labels, and sufficient color contrast.

### Pages to build

- Login.
- Register.
- Dashboard.
- Courses list.
- Course detail.
- Tasks list.
- Study materials list.
- Calendar.
- Profile.
- Error pages: 403, 404, 413, 500.

Authentication pages should feel part of the same product: a branded card on a subtle background, clear field labels, validation messages, and links between login and registration.

### Frontend rules

- All numbers, names, badges, and lists come from the backend. No hardcoded sample data.
- Use Jinja autoescaping; never render user input with `|safe` unless it is trusted, sanitized HTML.
- Keep JavaScript in static files, not inline blocks, except for passing serialized chart/calendar data via `tojson`.
- Use data attributes and event delegation rather than scattered inline handlers.
- Use Bootstrap 5.3's JS bundle. CDN links are acceptable because the EC2 instance has internet access. If offline demo reliability is a concern, vendor the minified assets under `app/static/vendor/`; do not mix both approaches.
- Test the layout at 375px, 768px, and 1280px widths.
- Every navigation link, button, form, filter, and modal must work. No dead links or placeholder actions.

---

## 11. Validation, transactions, and error handling

Centralize allowed values and lengths in `constants.py` / validation helpers. Validate on the server even when the browser also validates.

Required validation examples:

- Email format and uniqueness.
- Password strength and confirmation.
- Course name/code required, max lengths, duplicate code per user.
- Task title required, due date valid, priority/status exact allowed values.
- Task/material course must belong to the authenticated user.
- Upload extension, MIME type, size, and non-empty file.
- Search length and pagination bounds.
- Numeric IDs parsed by Flask converters; missing records return 404.

Transactions:

- Wrap multi-step mutations in `try/except` with `db.session.rollback()` on failure.
- Upload compensation: S3 object is removed if the DB commit fails.
- Course deletion: capture material keys before deleting, commit the cascade, then delete S3 objects best effort.
- Never leave half-written related records.

Error handling:

- Friendly HTML error pages for 403, 404, 413, and 500.
- 413 explains the maximum size.
- 500 logs the traceback server-side and shows no internals to the user.
- Flash messages for expected failures (validation, duplicate, S3 failure).
- Log S3 and unexpected errors with enough context to debug, but never log passwords, session cookies, or AWS credentials.

---

## 12. Security checklist

Before finishing, verify all of these:

- [ ] Passwords are hashed with Werkzeug; no plaintext password is stored or logged.
- [ ] All application routes require authentication except login, register, static assets, and `/healthz`.
- [ ] Every query for courses, tasks, and materials filters by `current_user.id`.
- [ ] Cross-user IDOR attempts (guessing another student's record IDs) return 404 and cannot mutate data.
- [ ] Task/material `course_id` ownership is validated on create and update.
- [ ] CSRF protection is enabled for all forms and fetch mutations.
- [ ] Session cookie flags are configured; `next` redirects are validated against open redirects.
- [ ] Uploaded filenames are sanitized; generated S3 keys cannot traverse paths.
- [ ] File type and size are validated server-side.
- [ ] The S3 bucket is private with Block Public Access enabled; no public ACLs.
- [ ] No AWS access keys, secrets, or database passwords appear in source, templates, JavaScript, Dockerfiles, or Git history.
- [ ] PostgreSQL is not published to the host or allowed through the EC2 security group.
- [ ] Error responses do not leak stack traces or credentials.
- [ ] SQL is parameterized through SQLAlchemy; no raw string interpolation of user input.
- [ ] Logout uses POST and clears the session.

---

## 13. Docker and AWS deployment

### Dockerfile

- Base: `python:3.12-slim`.
- Set `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1`, `PIP_NO_CACHE_DIR=1`.
- Install dependencies from `requirements.txt`.
- Copy application code; do not copy `.env`, tests, or local artifacts (use `.dockerignore`).
- Run as a non-root user.
- Expose `8000`.
- Start with Gunicorn, for example:
  `gunicorn --workers 2 --bind 0.0.0.0:8000 --timeout 60 "app:create_app()"`.
- Include a container health check that requests `http://127.0.0.1:8000/healthz`.
- Ensure `docker-entrypoint.sh` uses LF line endings and is executable.

### compose.yaml

Two services on an internal Docker network:

**db**

- Image: `postgres:16-alpine`.
- Environment from `.env` (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`).
- `PGDATA=/var/lib/postgresql/data/pgdata`.
- Volume source controlled by `${POSTGRES_DATA_PATH:-pgdata}` mounted at `/var/lib/postgresql/data/pgdata`.
  - Local default `pgdata` is a named volume.
  - AWS sets `POSTGRES_DATA_PATH=/mnt/ebs/postgres`, which Compose treats as a bind mount.
- Health check: `pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"` with sensible interval/retries.
- `restart: unless-stopped`.
- **No `ports:` mapping.**

**app**

- Build from the local Dockerfile.
- `env_file: .env`.
- `DATABASE_URL` constructed to use the `db` service host.
- `depends_on: db` with `condition: service_healthy`.
- `ports: "${APP_PORT:-8000}:8000"`.
- `restart: unless-stopped`.
- Health check against `/healthz`.
- Entrypoint runs `flask --app app init-db` (idempotent), then starts Gunicorn.

Top-level named volume `pgdata`. Do not bake secrets into the image. Ensure `docker compose config` succeeds with a sample `.env`.

Because the volume source and host port are environment-driven, the same `compose.yaml` works locally and on AWS. This avoids a fragile duplicate override file.

### Local development

Document:

```bash
cp .env.example .env          # then fill in values
docker compose up --build
# open http://localhost:8000
```

For host-run Flask development, document how to point `DATABASE_URL` at `localhost` and run the app with the virtual environment. Do not require this for the basic demo.

### AWS deployment runbook (document in README)

1. **VPC**
   - VPC `10.0.0.0/16`.
   - Public subnet `10.0.1.0/24` with route `0.0.0.0/0` to the Internet Gateway.
   - Private subnet `10.0.2.0/24` with no Internet Gateway route, documented and reserved. It does not host the Compose stack.
2. **Security group**
   - Inbound 22 from the administrator's IP only.
   - Inbound 80 from `0.0.0.0/0` for the demo (and 443 if TLS is added).
   - No inbound rule for 5432.
   - Outbound as required for package installs and S3.
3. **EC2**
   - Ubuntu 24.04 LTS, `t3.small`, in the public subnet.
   - Attach the pre-provisioned **LabInstanceProfile** (AWS Academy LabRole). Do not create access keys.
   - Install Docker Engine and the Docker Compose plugin.
4. **EBS**
   - Create a 20 GB `gp3` volume in the same Availability Zone and attach it.
   - Identify the device with `lsblk` (often `/dev/nvme1n1`).
   - Format once with `mkfs.ext4`, mount at `/mnt/ebs`, and persist with the filesystem UUID in `/etc/fstab`.
   - Create `/mnt/ebs/postgres`.
   - Determine the `postgres` UID inside the container (`docker compose exec db id postgres`) and `chown` the directory accordingly (commonly 70 for Alpine, 999 for Debian).
   - Warn that formatting destroys data; never format an existing data volume.
5. **IAM and S3**
   - Confirm the instance role is active:
     `curl http://169.254.169.254/latest/meta-data/iam/security-credentials/`.
   - Create a private S3 bucket in the same region with Block Public Access enabled.
   - Do not create or store access keys. boto3 uses the instance profile via the default credential chain.
   - If S3 access is denied, check bucket name/region and the LabRole permissions; do not work around it with keys.
6. **Application**
   - Clone the repository to `/opt/student-study-planner` (or similar).
   - Create `.env` with `APP_PORT=80`, `POSTGRES_DATA_PATH=/mnt/ebs/postgres`, strong values for `SECRET_KEY` and `POSTGRES_PASSWORD`, and the real bucket name/region.
   - Run `docker compose up -d --build`.
   - Verify `docker compose ps`, both health checks, `curl http://localhost/healthz`, registration, course/task creation, upload, presigned download, and deletion.
7. **Persistence test**
   - Create a course and task.
   - Run `docker compose restart`.
   - Reboot the instance (or stop/start it).
   - Confirm the data still loads from the EBS-backed database.
8. **Operations**
   - Learner Lab sessions expire; document restart steps and the changing public IP.
   - Stop the instance when idle to conserve credits.
   - Document `docker compose logs -f`, health checks, and a basic backup command such as `pg_dump`.

Do not claim the AWS deployment is complete unless you actually had access to an AWS account and verified it. If you do not, deliver the complete runbook and mark it as unverified in your final report.

---

## 14. Development order and reporting

Follow this exact order. Finish and verify each stage before starting the next.

### Stage 0 — Inspection and plan

- Inspect the repository and `Docs/` (read-only).
- Present the plan, assumptions, and file map.
- Do not write code before the plan.

### Stage 1 — Foundation and authentication

- Project skeleton, app factory, configuration, extensions, models, database connection.
- `init-db` command, health endpoint.
- Registration, login, logout, session protection.
- Styled authentication pages and base layout.
- Tests for registration, password hashing, login, logout, and protected-route redirects.

### Stage 2 — Courses, tasks, and dashboard statistics

- Course CRUD and course detail.
- Task CRUD, status changes, search/filter/sort/pagination, overdue logic.
- Dashboard aggregates, upcoming deadlines, today's tasks, recent activity, progress.
- Functional templates for courses, tasks, and dashboard.
- Database constraints and ownership checks.
- Tests for CRUD, validation, constraints, statistics, and IDOR.

### Stage 3 — Study materials and S3

- S3 service module using boto3's default credential chain.
- Upload validation, metadata persistence, compensation on DB failure.
- Presigned download, ownership checks, S3 deletion.
- Materials page and upload modal.
- Tests with S3 mocked; no real AWS calls in automated tests.

### Stage 4 — Frontend integration and polish

- Wire every page, button, form, filter, modal, toast, and confirmation.
- Calendar page and events JSON.
- Profile and password change.
- Responsive behavior, empty states, loading states, accessibility.
- Verify there are no dead links, hardcoded statistics, or console errors.

### Stage 5 — Docker and AWS deployment preparation

- Dockerfile, `.dockerignore`, entrypoint, Compose, health checks, restart policies.
- EBS/local persistence switch, README runbook, `.env.example`.
- Validate `docker compose config`; run the stack locally if Docker is available.
- Ensure PostgreSQL is not published.

### Stage 6 — Testing, security, and documentation

- Full automated test pass.
- Manual acceptance walkthrough.
- Security checklist.
- README with local setup, AWS deployment, architecture, troubleshooting, and limitations.
- Final cleanup: remove dead code, debug prints, and unused files.

### Reporting protocol for every stage

After each stage, report:

1. Files created or modified.
2. How the implemented feature works (briefly).
3. Exact commands run and test results.
4. Known limitations or anything not verified.
5. Confirmation that previously working functionality still works.

If tests fail, fix them before moving on. Do not silently skip a failure. Do not break earlier stages.

---

## 15. Testing requirements

Use pytest. Tests must run against PostgreSQL, not SQLite, because check constraints and date behavior matter. Provide one documented way to run them, for example a test override that exposes PostgreSQL on `127.0.0.1:5433` only for development, or a dedicated test container. Never publish port 5432 in the production compose configuration.

Required automated coverage:

1. Registration succeeds, password is hashed, and plaintext is not stored.
2. Duplicate email is rejected case-insensitively.
3. Login succeeds with valid credentials; fails with a wrong password or unknown email; error is generic.
4. Protected routes redirect anonymous users to login.
5. User B cannot view, edit, or delete User A's course, task, or material (404).
6. Course CRUD works and duplicate course codes per user are rejected.
7. Task CRUD works; invalid priority/status and foreign course IDs are rejected.
8. Dashboard counts, overdue logic, today's tasks, upcoming deadlines, and completion percentage are correct for controlled dates.
9. Marking a task completed updates the dashboard immediately.
10. Valid upload creates an S3 object (mocked) and a metadata row.
11. Invalid extension, empty file, oversize file, and S3 failure produce errors without bad DB rows.
12. Presigned download enforces ownership; delete removes the metadata and calls S3 deletion.
13. Profile update and password change work; wrong current password is rejected.
14. `/healthz` returns 200 when the DB is reachable.
15. CSRF is enabled in production configuration (may be disabled in most tests, but verify the setting).
16. Forgot-password sends a link only for existing accounts and always shows a generic message.
17. A reset token changes the password, cannot be reused, expires, and rejects weak or reused passwords.
18. An expired password (older than `PASSWORD_MAX_AGE_DAYS`) redirects to the change page until a new password is set; changing the password signs out other sessions.

Mock S3 with `botocore.stub.Stubber` or `monkeypatch`; never use real AWS credentials in tests.

Run the application and smoke-test key flows with HTTP requests or a browser. "All tests pass" is not enough if the UI is broken.

### Manual acceptance scenarios

Verify all of these before declaring the project done:

1. Register, attempt duplicate registration, log out, log in with a wrong password, then log in correctly; the dashboard shows real empty states.
2. Create two courses; verify duplicate course code is blocked; edit and view each course.
3. Create tasks for today, the future, and the past with all priorities/statuses; verify filters, search, sorting, pagination, overdue highlighting, and quick status changes.
4. Complete a task and confirm the dashboard counts and progress change.
5. Upload a PDF to a course; verify the metadata row and S3 key, download through a presigned URL, then delete and confirm both DB row and S3 object are gone.
6. View the calendar in month and week/list modes; click an event and edit the task.
7. Change full name and password; log out and log back in with the new password.
8. Log in as a second user and confirm that direct URLs to the first user's course/task/material IDs return 404.
9. Run `docker compose up --build` from a clean state; verify the app and database start with healthy checks.
10. Restart the stack and confirm data persists.
11. Request a password reset; open the emailed link (or the console-mode link), set a new password, and confirm the old password no longer works and the link cannot be reused.
12. Set a user's `password_changed_at` to more than 90 days ago; confirm any page redirects to the expiry page, change the password there, and confirm normal access resumes.

---

## 16. Out of scope

Do not add these features; they increase complexity without satisfying the requirements:

- Email verification of new accounts (password reset emails are in scope and implemented).
- OAuth/social login.
- Admin, instructor, or multi-role accounts.
- Sharing, collaboration, or public profiles.
- Push/email notifications.
- Payments, AI features, or recommendations.
- Native mobile apps.
- WebSockets or real-time updates.
- File versioning, previews, or virus scanning.
- Audit/activity tables (derive recent activity from tasks).
- A separate REST API for every resource or a JavaScript SPA.
- Kubernetes, Terraform, or CI/CD pipelines.
- TLS/domain setup (document it as a production hardening step; HTTP is acceptable for the Learner Lab demo).

If a requirement seems to conflict with the simplest implementation, choose the simplest option that still meets the stated requirements and explain the decision.

---

## 17. Assumptions

Use these unless the user says otherwise:

- One role: individual student.
- One task belongs to exactly one course.
- `due_date` is a date with no time component.
- Timestamps are UTC and displayed consistently.
- Course deletion cascades to its tasks and materials after explicit confirmation.
- Default pagination: 12 tasks per page.
- Maximum upload: 25 MB.
- One private S3 bucket, with a per-user/per-course key prefix.
- Server-rendered Jinja plus small vanilla JS enhancements.
- CDN assets are acceptable; vendor them only if reliability requires it.
- AWS Academy LabRole is available and has S3 permissions at deployment time.
- The demo may run over HTTP; HTTPS is a documented hardening step.

---

## 18. Definition of done

The project is done only when all of the following are true:

- [ ] A new clone can be configured from `.env.example` and started with `docker compose up --build`.
- [ ] The Flask app and PostgreSQL container both become healthy.
- [ ] Registration, login, logout, and session protection work.
- [ ] Every page and action is connected to Flask and PostgreSQL; there are no fake records or hardcoded dashboard numbers.
- [ ] Courses, tasks, and materials support full create/read/update/delete within the owner's account.
- [ ] Search, filters, sorting, pagination, status changes, and overdue detection work.
- [ ] The dashboard, calendar, and progress views use live data.
- [ ] Uploads go to private S3; downloads use short-lived presigned URLs; deletes remove metadata and objects.
- [ ] Cross-user access is blocked with 404s on every resource.
- [ ] The UI is responsive, consistent, accessible, and uses the specified visual system.
- [ ] PostgreSQL is not exposed publicly or to the EC2 host.
- [ ] No secrets are committed or baked into images.
- [ ] Tests pass against PostgreSQL, and the manual acceptance scenarios pass.
- [ ] The README documents local setup, tests, AWS deployment, EBS persistence, IAM/S3 configuration, troubleshooting, and limitations.
- [ ] `Docs/` remains unchanged.

---

## 19. Final response

When the implementation is complete, provide:

1. A concise summary of the finished application.
2. The final file tree.
3. How to run it locally, including environment setup and test commands.
4. How to deploy it to AWS, including EBS, IAM LabRole, S3, security groups, and verification.
5. Test results with exact commands and outcomes.
6. Anything that could not be verified in the current environment.
7. Known limitations and recommended next steps.

Be honest about what works, what was tested, and what was not.

Begin by inspecting the repository and presenting your plan.
