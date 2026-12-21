# StudyHub — Instance Testing README

Copy-paste verification commands for the **live AWS EC2 instance**. Run every
step as `ec2-user` inside the same SSH session from `/opt/studyhub`.

- **Reference deployment:** `https://studyhubs.duckdns.org`
- **Instance Elastic IP:** `44.196.208.78` (change it if your deployment uses a different address)
- **Project directory on EC2:** `/opt/studyhub`
- **Replacement placeholders:** `<path-to-key>` (local SSH key path) and `<your-address>` (a mailbox you can check)

Most commands are read-only checks. Three steps have side effects and are
marked **optional or warning**:

- `send-test-email` sends a real email.
- `notify-due-tasks` without `--dry-run` sends real digest emails.
- The restore drill creates and drops a temporary database named `studyhub_restore_test`.

Never run `cat .env` on the server. It contains the Gmail App Password and
OAuth secrets. The configuration step below prints only non-secret flags.

---

## 0. Connect from your workstation

Run on your local machine (PowerShell or terminal), not on EC2:

```powershell
ssh -i "<path-to-key>\StudyHub-Key.pem" ec2-user@44.196.208.78
```

| Command / part | What it does |
| --- | --- |
| `ssh` | Opens an encrypted remote shell to the EC2 instance as `ec2-user`. |
| `-i "<path-to-key>\StudyHub-Key.pem"` | Uses the `StudyHub-Key` private key for authentication; no password is needed. |
| `ec2-user@44.196.208.78` | Target account and the instance's Elastic IP. |

Expected: the shell prompt changes to `[ec2-user@ip-... ~]$`.

### One-command alternative (recommended for evidence capture)

`scripts/ec2-verify.ps1` runs steps 1–11 below in a single SSH session and saves the transcript:

```powershell
cd "C:\Users\noha2\OneDrive\Desktop\Cloud\Cloud_Project"
.\scripts\ec2-verify.ps1                                              # read-only checks
.\scripts\ec2-verify.ps1 -SendTestEmailTo you@example.com             # + one real email
.\scripts\ec2-verify.ps1 -WithRestore                                 # + backup/restore drill
```

| Part | What it does |
| --- | --- |
| `ec2-verify.ps1` | Checks TCP 22, makes a private copy of the `.pem` with an ACL OpenSSH accepts, uploads `scripts/ec2-verify.sh` over one SSH session, runs it, and stores the transcript in `evidence\ec2-verify-<UTC>.log`. |
| `-SendTestEmailTo` | Also sends one real test email (step 10). |
| `-WithRestore` | Also runs the backup and scratch-database restore drill (step 12). |
| `-KeyPath`, `-InstanceHost`, `-SshUser` | Override the defaults (`..\StudyHub-Key.pem`, `44.196.208.78`, `ec2-user`). |

The transcript ends with a count of non-zero exits; a failing `grep` with no
match is a normal non-zero and not a failed check.

If step 0 times out instead of prompting, the network or the instance is the
problem, not the key: confirm the instance is `running`, the Elastic IP is still
associated, the security group allows inbound `22` from your current public IP,
and that your network (campus/corporate/VPN) allows **outbound** port 22.

---

## 1. Enter the project and prepare scripts

Run on EC2:

```bash
cd /opt/studyhub
pwd
ls -la
chmod +x scripts/*.sh
```

| Command | What it does | Expected |
| --- | --- | --- |
| `cd /opt/studyhub` | Changes to the application root containing `compose.yaml`, `.env`, `app/`, `deploy/` and `scripts/`. | No output |
| `pwd` | Prints the current directory to confirm the path. | `/opt/studyhub` |
| `ls -la` | Lists files including hidden ones such as `.env`. | Files present; `.env` visible but not shown |
| `chmod +x scripts/*.sh` | Marks all shell scripts executable. Useful after extracting a Windows-built archive. | No output |

---

## 2. Check the host, disk and EBS data volume

```bash
cat /etc/os-release | head -3
lsblk -f
findmnt /mnt/studyhub-data
grep -i studyhub /etc/fstab
ls -ld /mnt/studyhub-data/postgres
stat -c '%a %U:%G %n' .env /mnt/studyhub-data/postgres
df -h / /mnt/studyhub-data
```

| Command | What it does | Expected |
| --- | --- | --- |
| `cat /etc/os-release \| head -3` | Shows the distribution name and version. | Amazon Linux 2023 |
| `lsblk -f` | Lists block devices with filesystem type, label and mount point. | Root disk plus a 30 GB ext4 volume mounted at `/mnt/studyhub-data` |
| `findmnt /mnt/studyhub-data` | Shows the mounted source device, filesystem and options for the EBS data volume. | `ext4` mounted from the EBS device |
| `grep -i studyhub /etc/fstab` | Checks the boot-time mount entry. | Line with the volume UUID, `/mnt/studyhub-data`, `ext4` and `nofail` |
| `ls -ld /mnt/studyhub-data/postgres` | Shows owner and permissions of the PostgreSQL data directory. | Owned by `70:70` (the UID/GID inside `postgres:16-alpine`) |
| `stat -c '%a %U:%G %n' .env /mnt/studyhub-data/postgres` | Prints octal permissions, owner:group and path. | `.env` has mode `600`; data directory owned `70:70` |
| `df -h / /mnt/studyhub-data` | Shows used and free space on the root disk and the EBS volume. | Both mounted; data volume has free space |

---

## 3. Check containers and listening ports

```bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml ps
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml logs --tail=50 app
sudo ss -ltnp | grep -E ':(80|443|8000|5432)\b' || true
curl -fsS http://127.0.0.1:8000/healthz; echo
```

| Command | What it does | Expected |
| --- | --- | --- |
| `sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml ps` | Lists the Compose containers using the base file plus the production overlay. `sudo` is needed for Docker in the default setup. | `studyhub-app-1` and `studyhub-db-1` running/healthy |
| `... logs --tail=50 app` | Shows the last 50 lines of application/Gunicorn logs. | No traceback or crash loop |
| `sudo ss -ltnp \| grep -E ':(80\|443\|8000\|5432)\b' \|\| true` | Lists listening TCP sockets with process names, filtered to relevant ports. The `\|\| true` stops a no-match error when nothing matches. | Nginx on `80`/`443`; Docker publishing `127.0.0.1:8000`; **no** `5432` |
| `curl -fsS http://127.0.0.1:8000/healthz; echo` | Calls the local loopback health endpoint directly. `-f` fails on HTTP errors, `-sS` hides progress but prints errors. `echo` adds a newline. | JSON response containing `"ok"` |

---

## 4. Check the public HTTPS endpoint and security headers

```bash
curl -sS -o /dev/null -w 'http  -> %{http_code}\n' http://studyhubs.duckdns.org
curl -sS -o /dev/null -w 'https -> %{http_code}\n' https://studyhubs.duckdns.org/healthz
curl -sSI https://studyhubs.duckdns.org/healthz | grep -iE 'HTTP/|strict-transport|x-content-type|x-frame|referrer-policy'
```

| Command | What it does | Expected |
| --- | --- | --- |
| First `curl` | Sends an HTTP request without following redirects, discards the body and prints only the status code. | `http  -> 301` |
| Second `curl` | Requests the public HTTPS health endpoint over TLS and prints the status code. | `https -> 200` |
| Third `curl` | Uses a `HEAD` request (`-I`) and filters response headers. | `HTTP/2 200`, `Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` |

Full smoke test:

```bash
sudo env BASE_URL=https://studyhubs.duckdns.org \
  EXPECT_HSTS=1 EXPECT_HTTPS_REDIRECT=1 \
  ./scripts/post-deploy-check.sh
```

| Part | What it does |
| --- | --- |
| `sudo env ... ./scripts/post-deploy-check.sh` | Runs the smoke script with root/Docker access while passing environment variables. |
| `BASE_URL=https://...` | Selects the public HTTPS origin to test. |
| `EXPECT_HSTS=1` | Requires the `Strict-Transport-Security` header check. |
| `EXPECT_HTTPS_REDIRECT=1` | Requires HTTP to return a 301/308 redirect to HTTPS. |
| Script checks | `/healthz` → 200 with `"ok"`; login and forgot-password pages render; invalid reset token → 400; security headers; Compose services running. |

Expected final line: `All post-deploy checks passed.`

---

## 5. Check TLS certificates and Nginx

```bash
echo | openssl s_client -servername studyhubs.duckdns.org \
  -connect studyhubs.duckdns.org:443 2>/dev/null \
  | openssl x509 -noout -subject -issuer -dates

sudo certbot renew --dry-run
sudo nginx -t
sudo systemctl is-active nginx
```

| Command | What it does | Expected |
| --- | --- | --- |
| `echo \| openssl s_client ... \| openssl x509 ...` | Opens a TLS connection with SNI `studyhubs.duckdns.org`; `echo` supplies input so the client exits; `x509` prints subject, issuer and validity dates. | Issuer includes Let's Encrypt; `notAfter` around **10 March 2027** |
| `sudo certbot renew --dry-run` | Simulates certificate renewal for all Certbot certificates without replacing them. | `Congratulations, all simulated renewals succeeded` (or equivalent success output) |
| `sudo nginx -t` | Validates the Nginx configuration syntax and file paths. | `syntax is ok` and `test is successful` |
| `sudo systemctl is-active nginx` | Asks systemd whether Nginx is running. | `active` |

---

## 6. Check PostgreSQL schema and real data

```bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T db \
  psql -U studyhub -d studyhub -c '\dt'

sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T db \
  psql -U studyhub -d studyhub -c 'select count(*) as users from users;'
```

| Command | What it does | Expected |
| --- | --- | --- |
| `exec -T db psql ... -c '\dt'` | Runs `psql` inside the running database container without a TTY (`-T`). `-c '\dt'` lists tables. | Tables include `users`, `courses`, `tasks`, `study_materials`, `task_reminders` |
| `exec -T db psql ... select count(*) ...` | Counts rows in the production `users` table. Only the count is shown; no personal data is returned. | A non-negative integer reflecting real registered users |

---

## 7. Check production configuration flags

```bash
sudo grep -E '^(APP_BASE_URL|APP_TIMEZONE|SESSION_COOKIE_SECURE|TRUST_PROXY_HEADERS|ENABLE_HSTS|POSTGRES_DATA_PATH|REMINDER_DAYS_AHEAD)=' .env
```

| Part | What it does |
| --- | --- |
| `sudo grep -E` | Reads `.env` as root and prints only the named non-secret keys. |
| Key filter | Shows the public URL, timezone, secure-cookie flag, proxy-header trust, HSTS flag, database data path and reminder lead time. |
| Why not `cat` | `.env` contains `MAIL_PASSWORD`, OAuth client secrets and database credentials; this filter deliberately excludes them. |

Expected values include:

```text
APP_BASE_URL=https://studyhubs.duckdns.org
APP_TIMEZONE=Africa/Cairo
SESSION_COOKIE_SECURE=1
TRUST_PROXY_HEADERS=1
ENABLE_HSTS=1
POSTGRES_DATA_PATH=/mnt/studyhub-data/postgres
```

---

## 8. Check the AWS identity and basic S3 access

```bash
aws --version
aws sts get-caller-identity
aws s3api head-bucket --bucket studyhub-materials-1
aws s3 ls s3://studyhub-materials-1 --recursive --summarize
```

| Command | What it does | Expected |
| --- | --- | --- |
| `aws --version` | Prints the installed AWS CLI version. | AWS CLI 2.x |
| `aws sts get-caller-identity` | Asks STS who the instance's credentials belong to. Credentials come from IMDSv2 and the instance profile. | ARN containing `assumed-role/StudyHub-EC2-Role/...` |
| `aws s3api head-bucket --bucket studyhub-materials-1` | Checks that the bucket exists and is reachable (a `HeadBucket` API call). | No output; exit code 0 |
| `aws s3 ls s3://studyhub-materials-1 --recursive --summarize` | Lists objects recursively and prints totals. Uses `ListBucket` only; no object contents are downloaded. | Existing object keys plus `Total Objects` and `Total Size` |

Optional bucket-protection detail:

```bash
aws s3api get-public-access-block --bucket studyhub-materials-1
aws s3api get-bucket-encryption --bucket studyhub-materials-1
```

| Command | What it does | Expected |
| --- | --- | --- |
| `get-public-access-block` | Reads the four S3 Block Public Access flags. | All four flags `true` |
| `get-bucket-encryption` | Reads the bucket's default encryption rule. | Encryption algorithm `AES256` |

If these two return `AccessDenied`, the instance role is intentionally scoped
to object actions. Record that fact rather than widening the production role
just for a test; use an admin/read-only profile from a workstation if the
console-side settings are needed.

---

## 9. Run the scripted AWS checks and capture the evidence transcript

```bash
./scripts/aws-inventory.sh
./scripts/s3-roundtrip.sh
```

| Script | What it does | Expected |
| --- | --- | --- |
| `./scripts/aws-inventory.sh` | Read-only six-section inventory: STS caller identity; EC2 instance summary and security groups; attached EBS volumes; EBS snapshots; S3 protection settings; S3 object count/size. It finds the instance ID via IMDSv2 and reads region/bucket defaults from `.env` without sourcing it. | Section tables/labels; exit 0. Exit 1 means at least one check failed; exit 2 means usage/configuration error. |
| `./scripts/s3-roundtrip.sh` | Uploads one namespaced throwaway object with `AES256`, checks `head-object` metadata, downloads it, compares SHA-256, and deletes it in an `EXIT` trap even when a check fails. | Four `PASS` lines and `All S3 round-trip checks passed.` |

Capture everything into a timestamped evidence file:

```bash
mkdir -p ~/aws-cli-evidence

{
  echo "== date =="; date -u
  echo "== aws version =="; aws --version
  echo "== inventory =="; ./scripts/aws-inventory.sh
  echo "== s3 round trip =="; ./scripts/s3-roundtrip.sh
} 2>&1 | tee ~/aws-cli-evidence/aws-cli-$(date -u +%Y%m%dT%H%M%SZ).txt
```

| Part | What it does |
| --- | --- |
| `mkdir -p ~/aws-cli-evidence` | Creates the evidence directory under `ec2-user`'s home if missing. |
| `{ ... }` | Groups the four labelled commands in the current shell. |
| `date -u` | Records the UTC timestamp at the top. |
| `2>&1` | Redirects stderr into stdout so failures are captured too. |
| `tee ~/aws-cli-evidence/aws-cli-$(date -u +...).txt` | Displays output on screen **and** writes the same output to a UTC-timestamped file. |

### Copy evidence back to your workstation

Run on your local machine after step 9:

```powershell
scp -i "<path-to-key>\StudyHub-Key.pem" ec2-user@44.196.208.78:~/aws-cli-evidence/aws-cli-*.txt .
```

| Part | What it does |
| --- | --- |
| `scp` | Copies files over SSH using the same key. |
| `ec2-user@44.196.208.78:~/aws-cli-evidence/aws-cli-*.txt` | Selects all transcript files in the remote evidence folder. |
| Final `.` | Saves them in the current local directory. |

---

## 10. Check email and deadline reminders

### Safe checks (no mail sent)

```bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T app \
  flask --app app check-mail

sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T app \
  flask --app app notify-due-tasks --dry-run
```

| Command | What it does | Expected |
| --- | --- | --- |
| `exec -T app flask --app app check-mail` | Opens an SMTP connection using the configured Gmail settings, performs STARTTLS and authentication, and reports the result **without sending mail**. | Authentication/connection success |
| `... notify-due-tasks --dry-run` | Computes tasks due tomorrow in `APP_TIMEZONE`, applies dedupe rules and **prints what would be sent without sending email or writing reminder rows**. | A `DRY RUN for YYYY-MM-DD: would email ...` summary or a no-due-tasks message |

### Real email test — sends one message

```bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T app \
  flask --app app send-test-email <your-address>
```

| Part | What it does |
| --- | --- |
| `flask --app app send-test-email <your-address>` | Sends one real test message through the configured Gmail SMTP account to the given inbox. |
| Side effect | A real email is delivered; verify it in your mailbox. |

### Real reminder digest — sends to affected students

```bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T app \
  flask --app app notify-due-tasks
```

| Part | What it does |
| --- | --- |
| `notify-due-tasks` | Sends one digest per student with unfinished tasks due tomorrow, then records delivery in `task_reminders`. |
| Side effect | **Real emails are sent** to every affected student. Run `--dry-run` first and only use this when you intend to send. |
| Re-running | Deduplication prevents a second digest for the same task and due date; `--force` overrides that. |

---

## 11. Check systemd services and timers

```bash
systemctl list-unit-files 'studyhub*' --no-pager
sudo systemctl status studyhub --no-pager || true
sudo systemctl status studyhub-reminders.timer --no-pager || true
systemctl list-timers --all | grep -E 'studyhub|certbot' || true
sudo journalctl -u studyhub-reminders.service --since '2 days ago' --no-pager | tail -50
```

| Command | What it does | Expected |
| --- | --- | --- |
| `systemctl list-unit-files 'studyhub*'` | Lists installed StudyHub unit files and whether they are enabled. `--no-pager` prints directly to the terminal. | `studyhub.service`, `studyhub-reminders.service` and `studyhub-reminders.timer` present |
| `systemctl status studyhub` | Shows the boot/start unit state and last result. `\|\| true` prevents a non-zero status from looking like a script abort. | Active/succeeded or clearly reported inactive state |
| `systemctl status studyhub-reminders.timer` | Shows whether the daily reminder timer is active and when it next runs. | Active with next run around 08:00 |
| `systemctl list-timers --all \| grep -E 'studyhub\|certbot'` | Lists scheduled triggers for StudyHub and Certbot. | Reminder timer and certbot timer visible |
| `journalctl -u studyhub-reminders.service --since '2 days ago' ...` | Shows recent service logs for the reminder job. | No unexpected traceback; sent/skipped counts visible if it ran |

If a unit is inactive, that is a valid test result: record it as a pending
deployment item. Enable it only when you intend to activate the schedule.

---

## 12. Optional backup and restore drill

### Create a backup

```bash
sudo ./scripts/backup-db.sh
sudo ls -lh /var/backups/studyhub
```

| Command | What it does | Expected |
| --- | --- | --- |
| `sudo ./scripts/backup-db.sh` | Runs `pg_dump` in custom format inside the `db` container, compresses it to `studyhub-<UTC timestamp>.dump.gz` in `/var/backups/studyhub`, prunes dumps older than the retention window, and optionally uploads to `BACKUP_S3_URI`. | `Backup finished.` |
| `sudo ls -lh` | Lists backup files with sizes and timestamps. | A non-empty `.dump.gz` file |

### Restore into a scratch database

This drill touches **only** the temporary database `studyhub_restore_test`.
Production database `studyhub` is not restored over and is not modified.

```bash
LATEST=$(ls -t /var/backups/studyhub/studyhub-*.dump.gz | head -1)
echo "$LATEST"

sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T db \
  psql -U studyhub -d postgres -c "DROP DATABASE IF EXISTS studyhub_restore_test;"

sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T db \
  psql -U studyhub -d postgres -c "CREATE DATABASE studyhub_restore_test;"

gunzip -c "$LATEST" | sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml \
  exec -T db pg_restore -U studyhub -d studyhub_restore_test --no-owner

sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T db \
  psql -U studyhub -d studyhub_restore_test -c 'select count(*) from users;'

sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml exec -T db \
  psql -U studyhub -d postgres -c "DROP DATABASE studyhub_restore_test;"
```

| Command | What it does | Expected |
| --- | --- | --- |
| `LATEST=$(ls -t ... \| head -1)` | Finds the newest backup by modification time and stores its path in `$LATEST`. | A `.dump.gz` path is printed by `echo "$LATEST"` |
| `DROP DATABASE IF EXISTS studyhub_restore_test` | Removes any leftover scratch database from an earlier run. **Never rename this to `studyhub`.** | `DROP DATABASE` or notice if it did not exist |
| `CREATE DATABASE studyhub_restore_test` | Creates a fresh scratch database to restore into. | `CREATE DATABASE` |
| `gunzip -c "$LATEST" \| ... pg_restore ... --no-owner` | Decompresses the backup to stdout and streams it into `pg_restore` inside the `db` container. `--no-owner` avoids role ownership errors. | No fatal errors |
| `psql ... -c 'select count(*) from users;'` | Verifies the restored schema and data by counting users in the scratch database. | Count matches the count from step 6 |
| `DROP DATABASE studyhub_restore_test` | Cleans up the scratch database after the drill. | `DROP DATABASE` |

---

## 13. What to record as evidence

| Step | Evidence to capture | Report mapping |
| --- | --- | --- |
| 1 | Project files present | Deployment description |
| 2 | `lsblk -f`, `findmnt`, `/etc/fstab` grep and directory ownership | EBS persistence verification |
| 3 | `docker compose ps` showing both containers healthy; `ss` output with no 5432/8000 public listener | Container and port exposure verification |
| 4 | HTTP 301, HTTPS 200, security headers, smoke-script output | Live HTTPS verification |
| 5 | Certificate dates and successful `certbot renew --dry-run` | TLS verification |
| 6 | `\dt` table list and user-count query | Database verification |
| 7 | Selected configuration flags | Production configuration verification |
| 8–9 | STS identity, S3 output, inventory and round-trip transcript file (`aws-cli-<timestamp>.txt`) | AWS CLI evidence (Appendix C) |
| 10 | Test-email delivery and reminder dry-run/real-delivery confirmation | Email and reminder verification |
| 11 | Timer list and service status | Scheduling verification |
| 12 | Backup file listing and scratch restore verification | Recovery drill |

---

## 14. Quick troubleshooting

| Symptom | Likely cause | What to check |
| --- | --- | --- |
| `permission denied` on Docker socket | Shell is not root and user is not yet in the `docker` group in this session | Use `sudo`; reconnect after group changes |
| `502 Bad Gateway` from Nginx | App container stopped or unhealthy | `compose ps`, `compose logs app`, `curl 127.0.0.1:8000/healthz` |
| `certbot renew --dry-run` fails | Port 80 blocked, DNS mismatch or Nginx issue | DuckDNS A record, security group 80/443, `sudo nginx -t` |
| `AccessDenied` on `get-public-access-block` / `get-bucket-encryption` / inventory sections | Instance role limited to the four S3 object actions | Record limitation; use an admin/read-only profile for extra read-only checks |
| `s3-roundtrip.sh` fails | Missing bucket/region or role lacks object actions | `.env` bucket/region, `aws sts get-caller-identity`, manual `aws s3 cp` sequence |
| Reminder dry-run prints no tasks | No unfinished tasks due tomorrow in `APP_TIMEZONE` | Create a test task due tomorrow and rerun the dry-run |
| Restore drill fails | Scratch database exists, dump corrupt or permissions | Re-run the `DROP DATABASE IF EXISTS` cleanup, verify `$LATEST`, retry |
| Timer inactive | Unit not enabled yet | `systemctl status studyhub-reminders.timer`; enable only when ready |
