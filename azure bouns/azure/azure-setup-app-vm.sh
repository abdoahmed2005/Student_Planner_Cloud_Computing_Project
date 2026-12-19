#!/usr/bin/env bash
#
# Run ON the PUBLIC app VM (Ubuntu 24.04) as root, after azure-deploy.sh and
# after the private DB VM is running. Builds and starts ONLY the StudyHub web
# container; PostgreSQL lives on the private DB VM.
#
# Expects:
#   - project files in /opt/studyhub (extracted from the clean git archive)
#   - /opt/studyhub/.env (from deploy/azure/.env.azure.example, with the real
#     DB private IP, SECRET_KEY, POSTGRES_PASSWORD and storage account name)
#
#   sudo bash /opt/studyhub/deploy/azure/azure-setup-app-vm.sh
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/studyhub}"
PORT="${APP_PORT:-80}"

echo "[1/5] Installing Docker Engine + Compose plugin..."
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
  systemctl enable --now docker
fi
docker --version
docker compose version
if id studyhubadmin >/dev/null 2>&1; then
  usermod -aG docker studyhubadmin || true
fi

echo "[2/5] Adding a small swap file for build headroom..."
if ! swapon --show | grep -q '/swapfile'; then
  if [ ! -f /swapfile ]; then
    fallocate -l 2G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=2048
    chmod 600 /swapfile
    mkswap /swapfile >/dev/null
  fi
  swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "[3/5] Checking $APP_DIR/.env ..."
if [ ! -f "$APP_DIR/.env" ]; then
  echo "ERROR: $APP_DIR/.env is missing. Copy deploy/azure/.env.azure.example to"
  echo "$APP_DIR/.env, fill in the placeholders, chmod 600, then re-run."
  exit 1
fi
chmod 600 "$APP_DIR/.env"
for key in SECRET_KEY POSTGRES_PASSWORD DATABASE_URL AZURE_STORAGE_ACCOUNT_NAME; do
  grep -q "^${key}=.\+" "$APP_DIR/.env" || {
    echo "ERROR: $key is empty in $APP_DIR/.env"; exit 1; }
done

echo "[4/5] Building and starting StudyHub app container..."
cd "$APP_DIR"
export STUDYHUB_APP_DIR="$APP_DIR"
export STUDYHUB_ENV_FILE="$APP_DIR/.env"
docker compose --project-directory "$APP_DIR" \
  -f deploy/azure/compose.azure.yaml --env-file "$APP_DIR/.env" \
  up -d --build
docker compose --project-directory "$APP_DIR" \
  -f deploy/azure/compose.azure.yaml --env-file "$APP_DIR/.env" ps

echo "[5/5] Health check on http://127.0.0.1:${PORT}/healthz ..."
for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${PORT}/healthz" >/dev/null 2>&1; then
    echo "  OK: http://127.0.0.1:${PORT}/healthz"
    curl -sS "http://127.0.0.1:${PORT}/healthz"; echo
    docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
    exit 0
  fi
  sleep 4
done
echo "ERROR: app did not become healthy. Logs:"
docker compose --project-directory "$APP_DIR" \
  -f deploy/azure/compose.azure.yaml --env-file "$APP_DIR/.env" logs --tail=120
exit 1
