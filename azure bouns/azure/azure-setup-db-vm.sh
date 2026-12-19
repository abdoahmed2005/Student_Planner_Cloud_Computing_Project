#!/usr/bin/env bash
#
# Run ON the PRIVATE DB VM (Ubuntu 24.04) as root, after azure-deploy.sh.
# Prepares the Azure Managed Disk, installs Docker, and starts PostgreSQL only.
# Idempotent: never reformats a disk that already has a filesystem and never
# overwrites an existing .env.
#
# Expects:
#   - /opt/studyhub-db/compose.db.yaml
#   - /opt/studyhub-db/.env  (from deploy/azure/.env.azure.db.example)
#
#   sudo bash /opt/studyhub-db/azure-setup-db-vm.sh
set -euo pipefail

DB_DIR="${DB_DIR:-/opt/studyhub-db}"
DATA_MOUNT="/mnt/studyhub-data"
LUN="${DATA_LUN:-0}"

echo "[1/5] Installing Docker Engine + Compose plugin..."
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
  systemctl enable --now docker
fi
docker --version
docker compose version

echo "[2/5] Mounting the attached Azure Managed Disk at $DATA_MOUNT..."
DISK=""
for cand in "/dev/disk/azure/scsi1/lun${LUN}" /dev/sdc; do
  if [ -b "$cand" ]; then DISK="$cand"; break; fi
done
[ -n "$DISK" ] || { echo "ERROR: data disk not found (expected /dev/disk/azure/scsi1/lun${LUN})."; lsblk; exit 1; }
echo "  Using block device: $DISK ($(readlink -f "$DISK"))"
mkdir -p "$DATA_MOUNT"
if ! blkid "$DISK" >/dev/null 2>&1; then
  echo "  No filesystem on $DISK - creating ext4 (first run only)."
  mkfs.ext4 -q -L studyhub-data "$DISK"
fi
UUID=$(blkid -s UUID -o value "$DISK")
[ -n "$UUID" ] || { echo "ERROR: could not read filesystem UUID from $DISK"; exit 1; }
grep -q "$UUID" /etc/fstab || \
  echo "UUID=$UUID $DATA_MOUNT ext4 defaults,nofail 0 2" >> /etc/fstab
mountpoint -q "$DATA_MOUNT" || mount "$DATA_MOUNT"
# postgres:16-alpine runs as uid/gid 70.
mkdir -p "$DATA_MOUNT/postgres"
chown 70:70 "$DATA_MOUNT/postgres"
chmod 700 "$DATA_MOUNT/postgres"
df -h "$DATA_MOUNT"

echo "[3/5] Checking $DB_DIR/.env and compose file..."
if [ ! -f "$DB_DIR/compose.db.yaml" ]; then
  echo "ERROR: $DB_DIR/compose.db.yaml not found. Copy deploy/azure/compose.db.yaml there."
  exit 1
fi
if [ ! -f "$DB_DIR/.env" ]; then
  cp "$DB_DIR/.env.azure.db.example" "$DB_DIR/.env" 2>/dev/null || true
  chmod 600 "$DB_DIR/.env" 2>/dev/null || true
  echo "ERROR: $DB_DIR/.env is missing. Copy .env.azure.db.example, fill in"
  echo "POSTGRES_PASSWORD (and keep it identical on the app VM), then re-run."
  exit 1
fi
chmod 600 "$DB_DIR/.env"
grep -q '^POSTGRES_PASSWORD=.\+' "$DB_DIR/.env" || {
  echo "ERROR: POSTGRES_PASSWORD is empty in $DB_DIR/.env"; exit 1; }

echo "[4/5] Starting PostgreSQL on the private DB VM..."
cd "$DB_DIR"
docker compose -f compose.db.yaml --env-file .env up -d
docker compose -f compose.db.yaml --env-file .env ps

echo "[5/5] Waiting for pg_isready..."
for _ in $(seq 1 20); do
  if docker compose -f compose.db.yaml --env-file .env exec -T db \
      sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null 2>&1; then
    echo "  OK: PostgreSQL is ready."
    ss -lntp | grep ':5432' || true
    docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
    exit 0
  fi
  sleep 3
done
echo "ERROR: PostgreSQL did not become ready. Logs:"
docker compose -f compose.db.yaml --env-file .env logs --tail=100
exit 1
