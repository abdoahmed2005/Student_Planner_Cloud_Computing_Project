#!/usr/bin/env bash
#
# List (default) or delete (with --execute) ONLY the resources this project
# creates in rg-studyhub-students. It never touches rg-studyhub-azure
# (francecentral, pre-existing) or any other resource group.
#
#   bash deploy/azure/azure-cleanup.sh            # list only, deletes nothing
#   bash deploy/azure/azure-cleanup.sh --execute  # delete the whole RG
#
# Warning: --execute deletes the VM, disks (including PostgreSQL data) and
# storage. There is no undo. Stop the VM instead if you only want to save cost.
set -euo pipefail

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-studyhub-students}"

echo "Resources in $RESOURCE_GROUP:"
az resource list -g "$RESOURCE_GROUP" -o table || true

if [ "${1:-}" != "--execute" ]; then
  echo
  echo "List only. To delete everything in $RESOURCE_GROUP, re-run with --execute."
  exit 0
fi

read -r -p "Type the resource group name to confirm deletion: " CONFIRM
[ "$CONFIRM" = "$RESOURCE_GROUP" ] || { echo "Aborted."; exit 1; }
az group delete --name "$RESOURCE_GROUP" --yes --no-wait
echo "Deletion started (async). Pre-existing rg-studyhub-azure was not touched."
