#!/usr/bin/env bash
#
# Back up the StudyHub PostgreSQL database to a compressed custom-format dump.
#
#   sudo ./scripts/backup-db.sh
#
# Optional environment overrides: BACKUP_DIR, RETENTION_DAYS, BACKUP_S3_URI.
# They are also read from .env without sourcing it (values may contain spaces
# or shell metacharacters).
#
# Schedule it daily from root's crontab:
#   15 2 * * * /opt/studyhub/scripts/backup-db.sh >> /var/log/studyhub-backup.log 2>&1
#
# Restore:
#   gunzip -c /var/backups/studyhub/studyhub-<timestamp>.dump.gz \
#     | docker compose exec -T db pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists

set -euo pipefail

cd "$(dirname "$0")/.."

env_value() {
    [ -f .env ] || return 0
    grep -E "^$1=" .env | tail -n 1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'
}

POSTGRES_USER="${POSTGRES_USER:-$(env_value POSTGRES_USER)}"
POSTGRES_USER="${POSTGRES_USER:-studyhub}"
POSTGRES_DB="${POSTGRES_DB:-$(env_value POSTGRES_DB)}"
POSTGRES_DB="${POSTGRES_DB:-studyhub}"
BACKUP_DIR="${BACKUP_DIR:-$(env_value BACKUP_DIR)}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/studyhub}"
RETENTION_DAYS="${RETENTION_DAYS:-$(env_value RETENTION_DAYS)}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
BACKUP_S3_URI="${BACKUP_S3_URI:-$(env_value BACKUP_S3_URI)}"

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUP_DIR"
file="$BACKUP_DIR/studyhub-$timestamp.dump"

echo "Dumping database '$POSTGRES_DB' as user '$POSTGRES_USER'..."
docker compose exec -T db \
    pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > "$file"

if [ ! -s "$file" ]; then
    echo "Backup failed: dump is empty." >&2
    rm -f "$file"
    exit 1
fi

gzip -f "$file"
file="$file.gz"
echo "Wrote $file ($(du -h "$file" | cut -f1))"

if [ -n "$BACKUP_S3_URI" ]; then
    if command -v aws >/dev/null 2>&1; then
        echo "Uploading to $BACKUP_S3_URI ..."
        aws s3 cp "$file" "$BACKUP_S3_URI/" >/dev/null
        echo "Upload complete."
    else
        echo "aws CLI not found; skipping off-instance upload." >&2
    fi
fi

echo "Pruning dumps older than $RETENTION_DAYS days in $BACKUP_DIR ..."
find "$BACKUP_DIR" -maxdepth 1 -name 'studyhub-*.dump.gz' \
    -mtime +"$RETENTION_DAYS" -print -delete

echo "Backup finished."
