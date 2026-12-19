#!/usr/bin/env bash
#
# Snapshot and restore-test helpers for the PostgreSQL Managed Disk.
# Run from the workstation with Azure CLI (dry-run messages show the exact
# commands; use --execute to run).
#
#   bash deploy/azure/azure-snapshot.sh create
#   bash deploy/azure/azure-snapshot.sh restore-disk
#   bash deploy/azure/azure-snapshot.sh cleanup-restore
#
# Snapshot is crash-consistent; stop the PostgreSQL container first for a
# quiesced copy (the runbook does this).
set -euo pipefail

ACTION="${1:-}"
EXECUTE="${2:-}"
RESOURCE_GROUP="${RESOURCE_GROUP:-rg-studyhub-students}"
LOCATION="${LOCATION:-austriaeast}"
DATA_DISK="${DATA_DISK:-studyhub-db-data}"
SNAPSHOT_NAME="${SNAPSHOT_NAME:-studyhub-db-data-snapshot}"
RESTORE_DISK="${RESTORE_DISK:-studyhub-db-data-restore-disk}"
DB_VM_NAME="${DB_VM_NAME:-studyhub-db-vm}"
RESTORE_LUN="${RESTORE_LUN:-1}"

run() {
  echo "+ $*"
  if [ "$EXECUTE" = "--execute" ]; then "$@"; fi
}

case "$ACTION" in
  create)
    run az snapshot create -g "$RESOURCE_GROUP" -n "$SNAPSHOT_NAME" \
      --location "$LOCATION" --source "$DATA_DISK" --sku Standard_LRS
    run az snapshot show -g "$RESOURCE_GROUP" -n "$SNAPSHOT_NAME" \
      --query "{name:name,timeCreated:timeCreated,diskSizeGB:diskSizeGB,sku:sku.name,state:provisioningState}" -o json
    ;;
  restore-disk)
    SNAP_ID=$(az snapshot show -g "$RESOURCE_GROUP" -n "$SNAPSHOT_NAME" --query id -o tsv)
    run az disk create -g "$RESOURCE_GROUP" -n "$RESTORE_DISK" \
      --location "$LOCATION" --source "$SNAP_ID" --sku StandardSSD_LRS
    run az vm disk attach -g "$RESOURCE_GROUP" --vm-name "$DB_VM_NAME" \
      --name "$RESTORE_DISK" --lun "$RESTORE_LUN" --caching ReadOnly
    ;;
  cleanup-restore)
    run az vm disk detach -g "$RESOURCE_GROUP" --vm-name "$DB_VM_NAME" \
      --name "$RESTORE_DISK" || true
    run az disk delete -g "$RESOURCE_GROUP" -n "$RESTORE_DISK" --yes
    ;;
  *)
    echo "Usage: $0 {create|restore-disk|cleanup-restore} [--execute]"
    exit 1
    ;;
esac
