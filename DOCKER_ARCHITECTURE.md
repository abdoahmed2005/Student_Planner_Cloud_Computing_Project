# StudyHub — Docker Runtime Architecture Diagram

![StudyHub Docker runtime architecture](docker-architecture.svg)

- Vector source: [`docker-architecture.svg`](docker-architecture.svg) (standalone, no external assets)
- Raster export: [`docker-architecture.png`](docker-architecture.png) (2700 × 2378)
- Production stack: <https://studyhubs.duckdns.org>

This is the container-level companion to the AWS topology in
[`ARCHITECTURE.md`](ARCHITECTURE.md). Where that diagram shows users, VPC,
security groups, IAM, EBS and S3 at the infrastructure level, this one zooms
into the EC2 instance: host Nginx and systemd, the Docker Engine running the
`studyhub` Compose project, the two containers, the `appnet` bridge network,
the PostgreSQL data mount, and the local development stack used on a
workstation.

---

## 1. Components in the diagram

| Layer | Component | Deployment detail shown |
| --- | --- | --- |
| Host (public entry) | Nginx (`nginx.service`) | Listens on 80/443 on the host network namespace; HTTP 80 → 301 HTTPS; TLS 1.2/1.3 with Let's Encrypt certificates renewed by certbot; `proxy_pass` to `127.0.0.1:8000` with `X-Forwarded-*` headers; `client_max_body_size 26m` |
| Host (orchestration) | systemd units | `studyhub.service` (oneshot, `Requires=docker.service`) runs `docker compose -f compose.yaml -f deploy/compose.prod.yaml up -d --remove-orphans`; `studyhub-reminders.timer` fires daily at 08:00 (`Persistent=true`, ≤ 300 s delay) and runs `exec -T app flask --app app notify-due-tasks` |
| Host (files) | `/opt/studyhub` | `compose.yaml` (base services and named volume), `deploy/compose.prod.yaml` (overlay), `.env` (Compose interpolation + `env_file` for app only), `Dockerfile`, `docker-entrypoint.sh`, app code; TLS certificates under `/etc/letsencrypt` |
| Host (backups) | `scripts/backup-db.sh` | `docker compose exec -T db pg_dump -U studyhub -d studyhub -Fc` → gzip → `/var/backups/studyhub/studyhub-<UTC>.dump.gz`; prunes dumps older than 14 days; optional `aws s3 cp` when `BACKUP_S3_URI` is set |
| Runtime | Docker Engine | Runs the Compose project `studyhub` as two containers on a user-defined bridge network; images are built locally on the host, no registry push |
| Container `app` | `studyhub-app-1` | Image built from `Dockerfile` (`python:3.12-slim`, non-root `USER app`, `EXPOSE 8000`); entrypoint waits for PostgreSQL (`flask --app app init-db`, 15 attempts × 2 s) then `exec gunicorn --workers 2 --bind 0.0.0.0:8000 --timeout 60 "app:create_app()"`; environment from `env_file: .env` plus injected `DATABASE_URL` pointing at `db:5432/studyhub`; healthcheck `GET /healthz` every 15 s (5 s timeout, 5 retries, 25 s start period); published on `127.0.0.1:${APP_PORT:-8000}:8000` by the production overlay; JSON log driver, 10 MB × 5 files; `no-new-privileges`; `depends_on: db` with `condition: service_healthy` |
| Container `db` | `studyhub-db-1` | `postgres:16-alpine`; `POSTGRES_USER=studyhub`, `POSTGRES_DB=studyhub`, password from `.env`; `PGDATA=/var/lib/postgresql/data/pgdata`; healthcheck `pg_isready -U studyhub -d studyhub` every 5 s; no published ports; mount `${POSTGRES_DATA_PATH:-pgdata}:/var/lib/postgresql/data/pgdata`; JSON log driver, 10 MB × 5 files; `restart: unless-stopped` |
| Network | `appnet` (Compose network `studyhub_appnet`) | User-defined bridge; both containers attach; embedded DNS resolves service names `app` and `db`; only published port is the loopback `127.0.0.1:8000` |
| Volume (production) | EBS bind mount | `.env` sets `POSTGRES_DATA_PATH=/mnt/studyhub-data/postgres`, so PostgreSQL data lives on the 30 GB ext4 EBS volume (UID/GID 70:70), outside the container layer; survives stop/start, redeploys and `compose down/up` |
| Volume (default) | Named volume `pgdata` | Docker-managed volume stored under `/var/lib/docker/volumes`; used when `POSTGRES_DATA_PATH` is unset (local development); removed by `docker compose down -v` |
| Image build | `Dockerfile` | `FROM python:3.12-slim`; `pip install --no-cache-dir -r requirements.txt`; `COPY . .`; `USER app`; `ENTRYPOINT ["/app/docker-entrypoint.sh"]`; `.dockerignore` keeps `.env`, `*.pem`, `client_secret_*.json`, `.venv`, `tests`, `Docs`, `deploy`, `scripts` out of the build context and image |
| External | S3, Gmail SMTP, OAuth, IMDSv2/STS | The app container reaches these through the EC2 host network, Internet Gateway and Elastic IP; S3 credentials come from the instance role via IMDSv2 → STS, never from baked-in keys |
| Local stack | Host Flask + `cloud_project-db-1` | Browser → Flask debug server in the host `.venv` on `127.0.0.1:8000` → `compose.yaml` + `compose.test.yaml` PostgreSQL container published on `127.0.0.1:5433` with the named volume `pgdata` |

---

## 2. Numbered flows (match the badges in the diagram)

| # | Flow | Path and protocol | Notes |
| --- | --- | --- | --- |
| 1 | Student request | Browser → DuckDNS → Elastic IP → Nginx `:443` | TLS terminated by Nginx with the Let's Encrypt certificate; HTTP `:80` returns 301 to HTTPS |
| 2 | Reverse proxy to app | Nginx → `127.0.0.1:8000` → published container port → `studyhub-app-1:8000` | Production overlay binds the publish to loopback only (`!override` replaces the base `0.0.0.0` publish); Gunicorn ×2 hands requests to Flask 3 with `ProxyFix` enabled by `TRUST_PROXY_HEADERS=1` |
| 3 | App ↔ database | `studyhub-app-1` ⇄ `studyhub-db-1` on `appnet` | SQLAlchemy 2 + psycopg 3 connect to `db:5432` by Docker embedded DNS; `5432` is never published to the host |
| 4 | Database ↔ storage | `studyhub-db-1` → `/var/lib/postgresql/data/pgdata` | Production: bind mount to `/mnt/studyhub-data/postgres` on EBS (ext4). Fallback: Docker named volume `pgdata` when `POSTGRES_DATA_PATH` is unset |
| 5 | App ↔ external services | App container → EC2 host network → Internet Gateway | Amazon S3 over HTTPS (SigV4, presigned downloads), Gmail SMTP `smtp.gmail.com:587` STARTTLS, optional OAuth/OIDC; role credentials via IMDSv2 → STS |
| 6 | systemd → Docker Engine | `studyhub.service` and `studyhub-reminders.timer` → Docker Engine / app container | Boot: `compose up -d --remove-orphans`; 08:00 daily: `exec -T app flask --app app notify-due-tasks` (one digest per student, deduplicated in `task_reminders`) |

---

## 3. Trust boundaries and security controls

- **Host → container:** only Nginx binds public ports 80/443. The app publish is
  `127.0.0.1:${APP_PORT:-8000}` in production; PostgreSQL has no publish at all.
- **Container → container:** both services sit on the user-defined `appnet`
  bridge, so they resolve each other by service name without exposing ports.
- **Container → secrets:** `.env` is read by Compose for interpolation and
  injected into the app at runtime via `env_file`; it is excluded from images
  and the build context by `.dockerignore` (`.env`, `*.pem`,
  `client_secret_*.json`). TLS private keys stay on the host under
  `/etc/letsencrypt`.
- **Container privilege:** the app image creates and switches to a non-root
  `app` user; the production overlay adds `security_opt:
  no-new-privileges:true`; neither service is privileged or mounts the Docker
  socket.
- **Cloud credentials:** no long-lived AWS keys exist in the image, `.env`, or
  Compose files; the app obtains S3 access from the EC2 instance profile via
  IMDSv2.
- **Data durability:** PostgreSQL data is a bind mount onto the EBS volume in
  production, so replacing or rebuilding containers does not touch it. The
  `down -v` form is reserved for disposable local volumes only.

---

## 4. Deliberate simplifications

- The diagram shows the production stack and the local workstation stack side
  by side; it does not repeat the VPC, subnet and security-group layers already
  drawn in [`architecture.svg`](architecture.svg).
- `compose.yaml` is shown with the production overlay values applied
  (loopback publish, log caps, `no-new-privileges`) rather than listing the
  base and override separately in every field.
- Local `compose.mail.yaml` (optional Mailpit) and the optional OAuth provider
  are noted only as optional; they are not part of the default runtime.
- The `appnet` bridge is drawn as one bar attached to both containers; Docker
  actually creates a Linux bridge device and veth pairs on the host.

---

## 5. Regenerating the PNG

The SVG is the source of truth. If you edit it, re-export the PNG from a
browser, Inkscape, or headless Edge/Chrome:

```powershell
msedge --headless=new --disable-gpu --hide-scrollbars `
  --force-device-scale-factor=1.5 --window-size=1800,1585 `
  --screenshot="$PWD\docker-architecture.png" "file:///$((Resolve-Path docker-architecture.svg).Path -replace '\\','/')"
```

Keep the `1800 × 1585` viewBox so labels and flows stay aligned. Related
documents: [`ARCHITECTURE.md`](ARCHITECTURE.md) (AWS topology),
[`README.md`](README.md) (deployment and runbook),
[`PROJECT_DOCUMENTATION.md`](PROJECT_DOCUMENTATION.md) (full technical
explanation), [`INSTANCE_TESTING.md`](INSTANCE_TESTING.md) (instance checks).
