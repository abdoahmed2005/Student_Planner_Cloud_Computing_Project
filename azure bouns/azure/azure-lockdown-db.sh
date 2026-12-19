#!/usr/bin/env bash
#
# Remove the TEMPORARY setup public IP from the private DB VM and prove the
# DB VM has no public IP afterwards. Run from the workstation after
# azure-setup-db-vm.sh finishes.
#
#   bash deploy/azure/azure-lockdown-db.sh            # show plan only
#   bash deploy/azure/azure-lockdown-db.sh --execute  # detach + delete PIP
set -euo pipefail

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-studyhub-students}"
DB_VM_NAME="${DB_VM_NAME:-studyhub-db-vm}"
DB_NIC="${DB_NIC:-studyhub-db-nic}"
DB_SETUP_PIP_NAME="${DB_SETUP_PIP_NAME:-studyhub-db-pip-setup}"

echo "Will detach and delete temporary public IP '$DB_SETUP_PIP_NAME' from NIC '$DB_NIC'"
echo "(resource group '$RESOURCE_GROUP'). The app public IP is NOT touched."
if [ "${1:-}" != "--execute" ]; then
  echo "Dry run only. Re-run with --execute to apply."
  exit 0
fi

# Detach the public IP from the NIC's primary ipconfig (setting it to null).
az network nic ip-config update -g "$RESOURCE_GROUP" --nic-name "$DB_NIC" \
  -n ipconfig1 --public-ip-address "" -o none 2>/dev/null || \
az network nic update -g "$RESOURCE_GROUP" -n "$DB_NIC" \
  --remove "ipConfigurations[0].publicIPAddress" -o none

az network public-ip delete -g "$RESOURCE_GROUP" -n "$DB_SETUP_PIP_NAME" -o none || true

echo "Public IPs still attached to $DB_NIC:"
az network nic show -g "$RESOURCE_GROUP" -n "$DB_NIC" \
  --query "ipConfigurations[].publicIPAddress.id" -o tsv
echo "VM publicIps field for $DB_VM_NAME:"
az vm show -d -g "$RESOURCE_GROUP" -n "$DB_VM_NAME" --query publicIps -o tsv
