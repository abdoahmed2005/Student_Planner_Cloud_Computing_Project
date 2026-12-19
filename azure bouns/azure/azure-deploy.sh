#!/usr/bin/env bash
#
# Provision the StudyHub two-tier Azure deployment from a workstation with
# Azure CLI. Written against the subscription actually discovered in
# docs/AZURE_SUBSCRIPTION_ASSESSMENT.md (policy sys.regionrestriction).
#
# SAFETY: dry-run by default. It only prints the plan and exits unless you pass
# --execute. It never deletes anything and never touches the pre-existing
# rg-studyhub-azure resource group in francecentral (that region is NOT in the
# subscription's allowed-locations list, so resources there would be denied).
#
#   bash deploy/azure/azure-deploy.sh            # plan only
#   bash deploy/azure/azure-deploy.sh --execute  # create resources
#
# What it creates (all in one new resource group, one allowed region):
#   - VNet 10.20.0.0/16
#       - public  subnet 10.20.1.0/24 (app VM, public IP)
#       - private subnet 10.20.2.0/24 (DB  VM, no public IP in steady state)
#   - NSGs attached to the subnets:
#       - public : SSH 22 from ADMIN_IP/32 only, HTTP 80 from Internet
#       - private: 5432 and 22 from 10.20.1.0/24 only
#   - app VM (Ubuntu 24.04, system-assigned managed identity)
#   - db  VM (Ubuntu 24.04, PostgreSQL data on a 32 GiB StandardSSD managed disk,
#             LUN 0) with a TEMPORARY setup public IP so it can install Docker;
#             remove it after setup with deploy/azure/azure-lockdown-db.sh
#   - Private StorageV2 account (Standard_LRS, shared key disabled) with a
#     private 'materials' container and no anonymous access
#   - RBAC: app VM identity + signed-in operator get Storage Blob Data
#     Contributor on the storage account only (least privilege for the data
#     plane; no Owner/Contributor is granted to any workload identity)
#
# Overrides (environment): LOCATION RESOURCE_GROUP APP_VM_NAME DB_VM_NAME
#   APP_VM_SIZE DB_VM_SIZE STORAGE_ACCOUNT CONTAINER_NAME SSH_PUBLIC_KEY_FILE
#   ADMIN_IP APP_PIP_NAME DB_SETUP_PIP_NAME VNET_NAME ...
set -euo pipefail
# Git Bash on Windows would otherwise rewrite /subscriptions/... arguments into
# Windows filesystem paths before they reach the az CLI. Harmless on Linux.
export MSYS_NO_PATHCONV=1

LOCATION="${LOCATION:-austriaeast}"
RESOURCE_GROUP="${RESOURCE_GROUP:-rg-studyhub-students}"
APP_VM_NAME="${APP_VM_NAME:-studyhub-app-vm}"
DB_VM_NAME="${DB_VM_NAME:-studyhub-db-vm}"
APP_VM_SIZE="${APP_VM_SIZE:-Standard_B2als_v2}"
DB_VM_SIZE="${DB_VM_SIZE:-Standard_B2ats_v2}"
IMAGE="${IMAGE:-Canonical:ubuntu-24_04-lts:server-gen1:latest}"
ADMIN_USERNAME="${ADMIN_USERNAME:-studyhubadmin}"
OS_DISK_GB="${OS_DISK_GB:-30}"
DATA_DISK_GB="${DATA_DISK_GB:-32}"
VNET_NAME="${VNET_NAME:-studyhub-vnet}"
VNET_PREFIX="${VNET_PREFIX:-10.20.0.0/16}"
PUBLIC_SUBNET="${PUBLIC_SUBNET:-studyhub-public-subnet}"
PUBLIC_SUBNET_PREFIX="${PUBLIC_SUBNET_PREFIX:-10.20.1.0/24}"
PRIVATE_SUBNET="${PRIVATE_SUBNET:-studyhub-private-subnet}"
PRIVATE_SUBNET_PREFIX="${PRIVATE_SUBNET_PREFIX:-10.20.2.0/24}"
PUBLIC_NSG="${PUBLIC_NSG:-studyhub-public-nsg}"
PRIVATE_NSG="${PRIVATE_NSG:-studyhub-private-nsg}"
APP_NIC="${APP_NIC:-studyhub-app-nic}"
DB_NIC="${DB_NIC:-studyhub-db-nic}"
APP_PIP_NAME="${APP_PIP_NAME:-studyhub-app-pip}"
DB_SETUP_PIP_NAME="${DB_SETUP_PIP_NAME:-studyhub-db-pip-setup}"
APP_OS_DISK="${APP_OS_DISK:-studyhub-app-osdisk}"
DB_OS_DISK="${DB_OS_DISK:-studyhub-db-osdisk}"
DATA_DISK="${DATA_DISK:-studyhub-db-data}"
STORAGE_ACCOUNT="${STORAGE_ACCOUNT:-ststudyhub$(date +%s | tail -c 6)}"
CONTAINER_NAME="${CONTAINER_NAME:-materials}"
SSH_KEY="${SSH_PUBLIC_KEY_FILE:-$HOME/.ssh/studyhub_azure_ed25519.pub}"
ADMIN_IP="${ADMIN_IP:-$(curl -fsS https://api.ipify.org 2>/dev/null || echo '')}"
TAGS="project=studyhub owner=student environment=azure-students"
RG="$RESOURCE_GROUP"

echo "StudyHub on Azure - plan"
echo "  Region (policy-allowed): $LOCATION"
echo "  Resource group (new):    $RG"
echo "  VNet:                    $VNET_NAME $VNET_PREFIX"
echo "    public subnet:         $PUBLIC_SUBNET $PUBLIC_SUBNET_PREFIX  (app VM + public IP)"
echo "    private subnet:        $PRIVATE_SUBNET $PRIVATE_SUBNET_PREFIX (DB VM, private only)"
echo "  App VM:                  $APP_VM_NAME ($APP_VM_SIZE, $IMAGE) + system-assigned identity"
echo "  DB VM:                   $DB_VM_NAME ($DB_VM_SIZE, $IMAGE)"
echo "  OS disks:                ${OS_DISK_GB}GB Standard SSD (managed) x2"
echo "  Data disk (PostgreSQL):  $DATA_DISK ${DATA_DISK_GB}GB Standard SSD LUN 0"
echo "  Storage account:         $STORAGE_ACCOUNT (Standard_LRS StorageV2, private '$CONTAINER_NAME' container)"
echo "  SSH source:              ${ADMIN_IP:-<set ADMIN_IP=your.ip.address>}/32"
echo "  App port:                80 open to Internet; SSH 22 open only to ADMIN_IP/32"
echo "  DB ports:                5432 and 22 reachable only from $PUBLIC_SUBNET_PREFIX"
echo "  DB setup public IP:      $DB_SETUP_PIP_NAME (temporary, remove after setup)"
echo

if [ "${1:-}" != "--execute" ]; then
  echo "Dry run only. Re-run with --execute after checking the plan above."
  exit 0
fi

: "${ADMIN_IP:?Set ADMIN_IP to your public IP, e.g. ADMIN_IP=203.0.113.10}"
if [ ! -f "$SSH_KEY" ]; then
  echo "SSH public key not found: $SSH_KEY"
  echo "Generate one: ssh-keygen -t ed25519 -f ~/.ssh/studyhub_azure_ed25519"
  exit 1
fi
# Pass the public key value itself: Azure CLI on Windows cannot read MSYS
# "/c/Users/..." paths and rejects an unreadable @file argument.
SSH_KEY_VALUE=$(cat "$SSH_KEY")

# 0. Pre-flight: prove the region is allowed by the subscription policy.
SUB_ID=$(az account show --query id -o tsv)
ALLOWED=$(az policy assignment show -n sys.regionrestriction \
  --scope "/subscriptions/$SUB_ID" \
  --query "parameters.listOfAllowedLocations.value[]" -o tsv)
if ! printf '%s\n' "$ALLOWED" | grep -qx "$LOCATION"; then
  echo "ERROR: $LOCATION is not in policy-allowed locations: $ALLOWED"
  exit 1
fi

# Resource providers must be registered before Compute/Storage resources work.
for ns in Microsoft.Compute Microsoft.Storage Microsoft.Network; do
  state=$(az provider show -n "$ns" --query registrationState -o tsv)
  if [ "$state" != "Registered" ]; then
    echo "Registering resource provider $ns..."
    az provider register --namespace "$ns" --wait -o none
  fi
done

# 1. Resource group in an allowed region (existing francecentral RG untouched).
az group create --name "$RG" --location "$LOCATION" --tags $TAGS -o none

# 2. Network security groups.
az network nsg create -g "$RG" -n "$PUBLIC_NSG" --location "$LOCATION" --tags $TAGS -o none
az network nsg rule create -g "$RG" --nsg-name "$PUBLIC_NSG" \
  -n AllowSSHFromAdmin --priority 100 --direction Inbound --access Allow \
  --protocol Tcp --source-address-prefixes "${ADMIN_IP}/32" \
  --destination-address-prefixes '*' --destination-port-ranges 22 -o none
az network nsg rule create -g "$RG" --nsg-name "$PUBLIC_NSG" \
  -n AllowHTTPFromInternet --priority 110 --direction Inbound --access Allow \
  --protocol Tcp --source-address-prefixes Internet \
  --destination-address-prefixes '*' --destination-port-ranges 80 -o none
az network nsg rule create -g "$RG" --nsg-name "$PUBLIC_NSG" \
  -n AllowAppToDb5432 --priority 120 --direction Outbound --access Allow \
  --protocol Tcp --source-address-prefixes "$PUBLIC_SUBNET_PREFIX" \
  --destination-address-prefixes "$PRIVATE_SUBNET_PREFIX" \
  --destination-port-ranges 5432 -o none
az network nsg rule create -g "$RG" --nsg-name "$PUBLIC_NSG" \
  -n AllowAdminSSHToDb22 --priority 125 --direction Outbound --access Allow \
  --protocol Tcp --source-address-prefixes "$PUBLIC_SUBNET_PREFIX" \
  --destination-address-prefixes "$PRIVATE_SUBNET_PREFIX" \
  --destination-port-ranges 22 -o none

az network nsg create -g "$RG" -n "$PRIVATE_NSG" --location "$LOCATION" --tags $TAGS -o none
az network nsg rule create -g "$RG" --nsg-name "$PRIVATE_NSG" \
  -n AllowPostgresFromAppSubnet --priority 100 --direction Inbound --access Allow \
  --protocol Tcp --source-address-prefixes "$PUBLIC_SUBNET_PREFIX" \
  --destination-address-prefixes '*' --destination-port-ranges 5432 -o none
az network nsg rule create -g "$RG" --nsg-name "$PRIVATE_NSG" \
  -n AllowSSHFromAppSubnet --priority 110 --direction Inbound --access Allow \
  --protocol Tcp --source-address-prefixes "$PUBLIC_SUBNET_PREFIX" \
  --destination-address-prefixes '*' --destination-port-ranges 22 -o none

# 3. VNet with public + private subnets, each associated with its NSG.
az network vnet create -g "$RG" -n "$VNET_NAME" --location "$LOCATION" \
  --address-prefixes "$VNET_PREFIX" --subnet-name "$PUBLIC_SUBNET" \
  --subnet-prefixes "$PUBLIC_SUBNET_PREFIX" --tags $TAGS -o none
az network vnet subnet create -g "$RG" --vnet-name "$VNET_NAME" -n "$PRIVATE_SUBNET" \
  --address-prefixes "$PRIVATE_SUBNET_PREFIX" -o none
az network vnet subnet update -g "$RG" --vnet-name "$VNET_NAME" -n "$PUBLIC_SUBNET" \
  --network-security-group "$PUBLIC_NSG" -o none
az network vnet subnet update -g "$RG" --vnet-name "$VNET_NAME" -n "$PRIVATE_SUBNET" \
  --network-security-group "$PRIVATE_NSG" -o none

# 4. Public IPs and NICs. The DB public IP is TEMPORARY (outbound only for
#    package/image downloads during setup); the private NSG never allows
#    Internet sources on 5432 or 22. Remove it with azure-lockdown-db.sh.
az network public-ip create -g "$RG" -n "$APP_PIP_NAME" --location "$LOCATION" \
  --sku Standard --allocation-method Static --tags $TAGS -o none
az network public-ip create -g "$RG" -n "$DB_SETUP_PIP_NAME" --location "$LOCATION" \
  --sku Standard --allocation-method Static --tags $TAGS -o none
az network nic create -g "$RG" -n "$APP_NIC" --location "$LOCATION" \
  --vnet-name "$VNET_NAME" --subnet "$PUBLIC_SUBNET" \
  --public-ip-address "$APP_PIP_NAME" -o none
az network nic create -g "$RG" -n "$DB_NIC" --location "$LOCATION" \
  --vnet-name "$VNET_NAME" --subnet "$PRIVATE_SUBNET" \
  --public-ip-address "$DB_SETUP_PIP_NAME" -o none

# 5. VMs (regional, no availability zone: SKU zone restrictions apply only to
#    specific zones in austriaeast; regional deployment is allowed).
az vm create -g "$RG" -n "$APP_VM_NAME" --location "$LOCATION" \
  --nics "$APP_NIC" --size "$APP_VM_SIZE" --image "$IMAGE" \
  --os-disk-name "$APP_OS_DISK" --os-disk-size-gb "$OS_DISK_GB" \
  --storage-sku StandardSSD_LRS --admin-username "$ADMIN_USERNAME" \
  --authentication-type ssh --ssh-key-values "$SSH_KEY_VALUE" \
  --assign-identity "[system]" --tags $TAGS -o none

az vm create -g "$RG" -n "$DB_VM_NAME" --location "$LOCATION" \
  --nics "$DB_NIC" --size "$DB_VM_SIZE" --image "$IMAGE" \
  --os-disk-name "$DB_OS_DISK" --os-disk-size-gb "$OS_DISK_GB" \
  --storage-sku StandardSSD_LRS --admin-username "$ADMIN_USERNAME" \
  --authentication-type ssh --ssh-key-values "$SSH_KEY_VALUE" \
  --tags $TAGS -o none

# 6. Managed data disk for PostgreSQL, attached at LUN 0
#    (/dev/disk/azure/scsi1/lun0 inside Linux).
az disk create -g "$RG" -n "$DATA_DISK" --location "$LOCATION" \
  --size-gb "$DATA_DISK_GB" --sku StandardSSD_LRS --tags $TAGS -o none
az vm disk attach -g "$RG" --vm-name "$DB_VM_NAME" \
  --name "$DATA_DISK" --lun 0 --caching ReadWrite -o none

# 7. Storage account + private container. Shared key access is disabled after
#    container creation so all data-plane access uses Microsoft Entra ID (RBAC
#    or user-delegation SAS), never a storage account key.
az storage account create -g "$RG" -n "$STORAGE_ACCOUNT" --location "$LOCATION" \
  --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 \
  --allow-blob-public-access false --access-tier Hot --tags $TAGS -o none
az storage container create --account-name "$STORAGE_ACCOUNT" \
  --name "$CONTAINER_NAME" --public-access off --auth-mode key -o none
az storage account update -g "$RG" -n "$STORAGE_ACCOUNT" \
  --allow-shared-key-access false -o none

# 8. RBAC: least-privilege data-plane role scoped to the storage account only.
#    The account scope is required for user-delegation SAS generation.
APP_PRINCIPAL_ID=$(az vm show -g "$RG" -n "$APP_VM_NAME" \
  --query identity.principalId -o tsv)
STORAGE_ID=$(az storage account show -g "$RG" -n "$STORAGE_ACCOUNT" --query id -o tsv)
az role assignment create --assignee-object-id "$APP_PRINCIPAL_ID" \
  --assignee-principal-type ServicePrincipal \
  --role "Storage Blob Data Contributor" --scope "$STORAGE_ID" -o none
USER_OBJECT_ID="${SIGNED_IN_USER_OBJECT_ID:-$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)}"
if [ -n "${USER_OBJECT_ID:-}" ]; then
  az role assignment create --assignee-object-id "$USER_OBJECT_ID" \
    --assignee-principal-type User \
    --role "Storage Blob Data Contributor" --scope "$STORAGE_ID" -o none
else
  echo "WARN: could not resolve signed-in user object ID; CLI blob data ops may need it."
fi

APP_PUBLIC_IP=$(az network public-ip show -g "$RG" -n "$APP_PIP_NAME" --query ipAddress -o tsv)
APP_PRIVATE_IP=$(az vm list-ip-addresses -g "$RG" -n "$APP_VM_NAME" \
  --query "[0].virtualMachine.network.privateIpAddresses[0]" -o tsv)
DB_PRIVATE_IP=$(az vm list-ip-addresses -g "$RG" -n "$DB_VM_NAME" \
  --query "[0].virtualMachine.network.privateIpAddresses[0]" -o tsv)
DB_SETUP_PUBLIC_IP=$(az network public-ip show -g "$RG" -n "$DB_SETUP_PIP_NAME" --query ipAddress -o tsv)

# Save non-secret operational outputs outside the repository by default.
OUTPUTS_FILE="${AZURE_OUTPUTS_FILE:-$HOME/.studyhub-azure-outputs.env}"
umask 077
cat > "$OUTPUTS_FILE" <<EOF
LOCATION=$LOCATION
RESOURCE_GROUP=$RG
APP_VM_NAME=$APP_VM_NAME
DB_VM_NAME=$DB_VM_NAME
APP_VM_SIZE=$APP_VM_SIZE
DB_VM_SIZE=$DB_VM_SIZE
VNET_NAME=$VNET_NAME
PUBLIC_SUBNET=$PUBLIC_SUBNET
PRIVATE_SUBNET=$PRIVATE_SUBNET
PUBLIC_NSG=$PUBLIC_NSG
PRIVATE_NSG=$PRIVATE_NSG
APP_PIP_NAME=$APP_PIP_NAME
DB_SETUP_PIP_NAME=$DB_SETUP_PIP_NAME
DB_NIC=$DB_NIC
DATA_DISK=$DATA_DISK
STORAGE_ACCOUNT=$STORAGE_ACCOUNT
CONTAINER_NAME=$CONTAINER_NAME
ADMIN_USERNAME=$ADMIN_USERNAME
APP_PUBLIC_IP=$APP_PUBLIC_IP
APP_PRIVATE_IP=$APP_PRIVATE_IP
DB_PRIVATE_IP=$DB_PRIVATE_IP
DB_SETUP_PUBLIC_IP=$DB_SETUP_PUBLIC_IP
APP_PRINCIPAL_ID=$APP_PRINCIPAL_ID
STORAGE_ID=$STORAGE_ID
EOF

echo
echo "Done. Operational outputs written to $OUTPUTS_FILE (outside the repo)."
echo "  App public IP:       $APP_PUBLIC_IP"
echo "  App private IP:      $APP_PRIVATE_IP"
echo "  DB private IP:       $DB_PRIVATE_IP  (setup public IP: $DB_SETUP_PUBLIC_IP - remove after setup)"
echo "  Storage account:     $STORAGE_ACCOUNT"
echo "Next: copy and run deploy/azure/azure-setup-db-vm.sh, then lock down the"
echo "DB VM with deploy/azure/azure-lockdown-db.sh, then run"
echo "deploy/azure/azure-setup-app-vm.sh on the app VM (see docs/azure/)."
