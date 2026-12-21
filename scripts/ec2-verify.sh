#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# StudyHub - EC2 instance verification (runs ON the instance)
#
# INSTANCE_TESTING.md explains every command in prose; this script executes the
# same checks in order and prints one continuous transcript that can be pasted
# into the report appendix.
#
# Usage on the instance:
#   bash scripts/ec2-verify.sh                              # read-only checks
#   bash scripts/ec2-verify.sh --restore                    # + backup/restore drill
#   bash scripts/ec2-verify.sh --send-to you@example.com    # + one real test email
#
# You normally do not run this by hand: scripts/ec2-verify.ps1 uploads it over
# SSH from your workstation and saves the transcript locally.
#
# Read-only by default. The two flags above are the only side effects:
#   --send-to ADDRESS   sends one real email through the configured SMTP account
#   --restore           creates and drops the scratch database
#                       studyhub_restore_test (never touches production data)
#
# Never prints .env contents; only the whitelisted non-secret keys.
# ---------------------------------------------------------------------------
set -u

APP_DIR="${APP_DIR:-/opt/studyhub}"
RESTORE=0
SEND_TO=""

while [ $# -gt 0 ]; do
  case "$1" in
    --restore) RESTORE=1; shift ;;
    --send-to) SEND_TO="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

COMPOSE="sudo -n docker compose -f compose.yaml -f deploy/compose.prod.yaml"
FAILURES=0

section() { printf '\n\n########## %s ##########\n' "$1"; }

run() { # $1 = command string, printed before execution
  printf '\n$ %s\n' "$1"
  bash -c "$1" 2>&1
  local rc=$?
  printf '[exit %s]\n' "$rc"
  [ "$rc" -ne 0 ] && FAILURES=$((FAILURES + 1))
  return 0
}

env_value() { # $1 = key in .env, read without sourcing the file
  local v
  v=$(sudo -n grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2-)
  [ -n "$v" ] || v=$(grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2-)
  printf '%s' "$v"
}

section "0. Session"
run "hostname; whoami; date -u; uptime"
if ! cd "$APP_DIR" 2>/dev/null; then
  echo "Cannot enter $APP_DIR - set APP_DIR=/path/to/studyhub and retry." >&2
  exit 1
fi
run "pwd"

section "1. Project directory"
run "ls -la"
run "chmod +x scripts/*.sh"

section "2. Host, disk and EBS data volume"
run "cat /etc/os-release | head -3"
run "lsblk -f"
run "findmnt /mnt/studyhub-data"
run "grep -i studyhub /etc/fstab"
run "ls -ld /mnt/studyhub-data/postgres"
run "stat -c '%a %U:%G %n' .env /mnt/studyhub-data/postgres"
run "df -h / /mnt/studyhub-data"

section "3. Containers and listening ports"
run "$COMPOSE ps"
run "$COMPOSE logs --tail=30 app"
run "sudo -n ss -ltnp | grep -E ':(80|443|8000|5432)\\b' || true"
run "curl -fsS http://127.0.0.1:8000/healthz; echo"

section "4. Public HTTPS endpoint and security headers"
BASE_URL=$(env_value APP_BASE_URL)
BASE_URL=${BASE_URL:-https://studyhubs.duckdns.org}
HTTP_URL=${BASE_URL/https:/http:}
run "curl -sS -o /dev/null -w 'http  -> %{http_code}\\n' $HTTP_URL"
run "curl -sS -o /dev/null -w 'https -> %{http_code}\\n' $BASE_URL/healthz"
run "curl -sSI $BASE_URL/healthz | grep -iE 'HTTP/|strict-transport|x-content-type|x-frame|referrer-policy'"
run "sudo -n env BASE_URL=$BASE_URL EXPECT_HSTS=1 EXPECT_HTTPS_REDIRECT=1 ./scripts/post-deploy-check.sh"

section "5. TLS certificates and Nginx"
run "echo | openssl s_client -servername ${BASE_URL#https://} -connect ${BASE_URL#https://}:443 2>/dev/null | openssl x509 -noout -subject -issuer -dates"
run "sudo -n certbot renew --dry-run"
run "sudo -n nginx -t"
run "sudo -n systemctl is-active nginx"

section "6. PostgreSQL schema and real data"
run "$COMPOSE exec -T db psql -U studyhub -d studyhub -c '\\dt'"
run "$COMPOSE exec -T db psql -U studyhub -d studyhub -c 'select count(*) as users from users;'"
run "$COMPOSE exec -T db psql -U studyhub -d studyhub -c 'select count(*) as tasks from tasks;'"

section "7. Production configuration flags (no secrets)"
run "sudo -n grep -E '^(APP_BASE_URL|APP_TIMEZONE|SESSION_COOKIE_SECURE|TRUST_PROXY_HEADERS|ENABLE_HSTS|POSTGRES_DATA_PATH|REMINDER_DAYS_AHEAD|S3_BUCKET_NAME|AWS_REGION)=' .env"

section "8. AWS identity and basic S3 access"
run "aws --version"
run "aws sts get-caller-identity"
run "aws s3api head-bucket --bucket studyhub-materials-1 && echo 'head-bucket: OK'"
run "aws s3 ls s3://studyhub-materials-1 --recursive --summarize"

section "9. Scripted AWS checks (evidence transcript)"
run "mkdir -p ~/aws-cli-evidence"
run "{ echo '== date =='; date -u; echo '== aws version =='; aws --version; echo '== inventory =='; ./scripts/aws-inventory.sh; echo '== s3 round trip =='; ./scripts/s3-roundtrip.sh; } 2>&1 | tee ~/aws-cli-evidence/aws-cli-\$(date -u +%Y%m%dT%H%M%SZ).txt"
run "ls -l ~/aws-cli-evidence"

section "10. Email and deadline reminders"
run "$COMPOSE exec -T app flask --app app check-mail"
run "$COMPOSE exec -T app flask --app app notify-due-tasks --dry-run"

if [ -n "$SEND_TO" ]; then
  section "10b. Real test email to $SEND_TO"
  run "$COMPOSE exec -T app flask --app app send-test-email $SEND_TO"
else
  printf '\n[skipped] real test email (pass --send-to ADDRESS to send one)\n'
fi

section "11. systemd services and timers"
run "systemctl list-unit-files 'studyhub*' --no-pager"
run "sudo -n systemctl status studyhub --no-pager || true"
run "sudo -n systemctl status studyhub-reminders.timer --no-pager || true"
run "systemctl list-timers --all | grep -E 'studyhub|certbot' || true"
run "sudo -n journalctl -u studyhub-reminders.service --since '2 days ago' --no-pager | tail -30"

if [ "$RESTORE" -eq 1 ]; then
  section "12. Backup and restore drill"
  run "sudo -n ./scripts/backup-db.sh"
  run "sudo -n ls -lh /var/backups/studyhub"
  run "LATEST=\$(ls -t /var/backups/studyhub/studyhub-*.dump.gz | head -1); echo \"\$LATEST\"; $COMPOSE exec -T db psql -U studyhub -d postgres -c 'DROP DATABASE IF EXISTS studyhub_restore_test;'; $COMPOSE exec -T db psql -U studyhub -d postgres -c 'CREATE DATABASE studyhub_restore_test;'; gunzip -c \"\$LATEST\" | $COMPOSE exec -T db pg_restore -U studyhub -d studyhub_restore_test --no-owner; $COMPOSE exec -T db psql -U studyhub -d studyhub_restore_test -c 'select count(*) from users;'; $COMPOSE exec -T db psql -U studyhub -d postgres -c 'DROP DATABASE studyhub_restore_test;'"
else
  printf '\n[skipped] backup/restore drill (pass --restore to run it)\n'
fi

section "Summary"
printf 'Non-zero exits: %s (some are expected, e.g. a grep with no match - review each in context)\n' "$FAILURES"
printf 'Instance: %s   UTC: %s\n' "$(hostname)" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
exit 0
