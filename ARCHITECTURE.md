# StudyHub — AWS Architecture Diagram

![StudyHub AWS production architecture](architecture.svg)

- Vector source: [`architecture.svg`](architecture.svg) (standalone, no external assets)
- Raster export: [`architecture.png`](architecture.png) (2700 × 2415)
- Live deployment: <https://studyhubs.duckdns.org>

The diagram shows the deployed topology: students and administrators on the
internet, the AWS Region with its VPC, Availability Zone, public subnet and
Security Group, the EC2 instance running Nginx and Docker Compose, the EBS data
volume, the IAM instance role, the private S3 bucket, and the numbered data
flows. Optional OAuth and external dependencies are shown dashed or as notes.

---

## 1. Components in the diagram

| Layer | Component | Deployment detail shown |
| --- | --- | --- |
| Users | Students (web browser), Admin workstation | HTTPS 443 via DuckDNS `studyhubs.duckdns.org` → Elastic IP `44.196.208.78`; admin SSH :22 only from the admin IP/CIDR (optional OAuth at the top right) |
| DNS | DuckDNS record | `studyhubs.duckdns.org` A record → `44.196.208.78` |
| Network | VPC (default) | Region `us-east-1`, Internet Gateway, route `0.0.0.0/0 → igw` |
| Network | Availability Zone `us-east-1a`, public subnet | Auto-assign public IPv4; the only network entry point is Nginx on 80/443 |
| Firewall | Security Group (`sg-StudyHub`, stateful) | Inbound: 22 from admin IP/CIDR, 80 and 443 from `0.0.0.0/0`; no 5432 or 8000 inbound; all outbound |
| Compute | EC2 instance (Amazon Linux 2023) | Elastic IP `44.196.208.78`; key pair `StudyHub-Key`; IAM instance profile attached |
| Reverse proxy | Nginx | TLS termination on 443 (Let's Encrypt, certbot auto-renew), HTTP 80 → 301 HTTPS, `proxy_pass` to `127.0.0.1:8000`, `X-Forwarded-*` headers |
| Runtime | Docker Compose project `studyhub` | `studyhub-app-1` (Gunicorn ×2, Flask 3) published only on `127.0.0.1:8000`; `studyhub-db-1` (PostgreSQL 16 Alpine) on an internal Docker network only |
| Scheduler | systemd | `studyhub.service` (compose up on boot) and `studyhub-reminders.timer` → `.service` (daily 08:00, runs `flask notify-due-tasks` in the app container) |
| Storage | Amazon EBS volume | 30 GB data volume (`/dev/nvme1n1`), ext4, mounted at `/mnt/studyhub-data`, PostgreSQL data in `/mnt/studyhub-data/postgres`, owned by `70:70`, `nofail`, `DeleteOnTermination = false` |
| Identity | IAM role `StudyHub-EC2-Role` | Instance profile attached to EC2; allows `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject`, `s3:ListBucket` on `studyhub-materials-1/*`; credentials from IMDSv2 only |
| Object storage | Amazon S3 bucket `studyhub-materials-1` | Private, Block Public Access on, default encryption AES256; keys `materials/user-<id>/course-<id>/<uuid>.<ext>`; access through the app or short-lived presigned GET URLs |
| Email | Gmail SMTP relay | `smtp.gmail.com:587`, STARTTLS, 16-character App Password; delivers password-reset links and daily deadline digests to the student inbox |
| Optional identity | Google / Microsoft OAuth (OIDC) | Authlib authorization-code flow; callback `/auth/oauth/<provider>/callback`; buttons hidden unless client ID and secret are set |

---

## 2. Data flows (numbers match the diagram)

| # | Flow | Path and protocol | Notes |
| --- | --- | --- | --- |
| 1 | Student HTTPS request | Browser → DuckDNS → Elastic IP → Nginx (`:443`, TLS) | HTTP `:80` returns 301 to HTTPS; Let's Encrypt certificate renewed by certbot |
| 2 | Reverse proxy | Nginx → Gunicorn in `studyhub-app-1` (`127.0.0.1:8000`) | `TRUST_PROXY_HEADERS=1` enables `ProxyFix` for `X-Forwarded-*` |
| 3 | Database access | Flask ↔ PostgreSQL 16 (`:5432`) | Internal Docker network only; port never published to the host or subnet; data files on EBS |
| 4 | S3 API | App → S3 over HTTPS 443 (SigV4) | `PutObject`, `GetObject`, `DeleteObject`, `ListBucket` with temporary role credentials; upload first, then commit metadata; on DB failure the uploaded object is deleted |
| 5 | Material download | App returns presigned GET URL (≤ 300 s) → browser downloads from S3 | App checks ownership first (foreign records return 404); bucket stays private |
| 6 | Outbound email | App → `smtp.gmail.com:587` STARTTLS | Password-reset links, test email, daily digests; one retry on transient failures, auth errors are final |
| 7 | Email delivery | Gmail → student inbox | One digest per student; completed tasks excluded; reminder rows dedupe per `(task_id, due_date)` |
| 8 | Role credentials | EC2 → IMDSv2 (`169.254.169.254`) → STS → IAM role | No long-lived access keys in code, `.env`, image, or repository |
| 9 | Daily reminder job | systemd timer (08:00 server time) → `studyhub-reminders.service` → `flask notify-due-tasks` in the app container | `APP_TIMEZONE` decides "tomorrow"; `task_reminders UNIQUE (task_id, due_date)` prevents duplicate emails |
| 10 | Block storage | EC2 ↔ EBS volume (`/dev/nvme1n1`) | EBS lives in the same AZ, outside the subnet; PostgreSQL data survives container restarts and redeploys |

---

## 3. Trust boundaries and security controls

- **Internet → VPC:** only TCP 80/443 (and SSH 22 from the admin IP/CIDR) reach
  the instance; PostgreSQL and Gunicorn are not reachable from outside.
- **Instance:** Nginx is the only public-facing process. Gunicorn is bound to
  loopback by the production Compose overlay.
- **Container network:** app and database talk over a private Docker bridge
  network; `5432` is not published.
- **AWS API:** the instance role uses short-lived STS credentials fetched via
  IMDSv2; the S3 bucket is private with Block Public Access on, and downloads
  use expiring presigned URLs.
- **Application:** session cookies (`HttpOnly`, `SameSite=Lax`, `Secure` in
  production), CSRF tokens, rate limits on login and forgot-password,
  ownership checks returning 404, and security headers (including HSTS).

---

## 4. Deliberate simplifications

- Single EC2 instance, single AZ, no load balancer or auto-scaling group — the
  instance is a single point of failure.
- Default VPC and its default public subnet are shown generically; specific
  subnet/CIDR IDs were not recorded in the repository.
- Outbound traffic (S3, Gmail, OAuth) exits through the Internet Gateway and
  Elastic IP; there is no NAT gateway or S3 VPC endpoint.
- Backups (`scripts/backup-db.sh`) and EBS snapshots are operational tasks, not
  runtime traffic; snapshots are not yet scheduled.
- Browser-loaded CDN assets (Bootstrap, Chart.js, FullCalendar, fonts) are
  omitted from the drawing and listed in the notes panel.
- OAuth is drawn dashed because it is optional and its Google redirect URI must
  still be completed in Google Cloud Console.

---

## 5. Regenerating the PNG

The SVG is the source of truth. If you edit it, re-export the PNG from a
browser, Inkscape, or headless Edge/Chrome:

```powershell
msedge --headless=new --disable-gpu --hide-scrollbars `
  --force-device-scale-factor=1.5 --window-size=1800,1610 `
  --screenshot="$PWD\architecture.png" "file:///$((Resolve-Path architecture.svg).Path -replace '\\','/')"
```

Keep the `1800 × 1610` viewBox so labels and flows stay aligned. Related
documents: [`DOCKER_ARCHITECTURE.md`](DOCKER_ARCHITECTURE.md) (container-level
Docker runtime diagram: services, `appnet`, volumes, local dev stack),
[`README.md`](README.md) (deployment and runbook),
[`PROJECT_DOCUMENTATION.md`](PROJECT_DOCUMENTATION.md) (full technical
explanation), [`AWS_CLI_OPERATIONS.md`](AWS_CLI_OPERATIONS.md) (repeatable CLI
checks and evidence capture).
