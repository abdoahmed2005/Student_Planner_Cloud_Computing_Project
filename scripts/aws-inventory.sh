#!/usr/bin/env bash
#
# Read-only inventory of the StudyHub AWS footprint.
#
#   ./scripts/aws-inventory.sh
#   ./scripts/aws-inventory.sh --region us-east-1 --bucket studyhub-materials-1
#   ./scripts/aws-inventory.sh --instance-id i-0123456789abcdef0
#   AWS_PROFILE=studyhub ./scripts/aws-inventory.sh
#
# Operations (all read-only; nothing is created, changed, or deleted):
#   1. STS identity ................................ IAM / STS
#   2. EC2 instance summary + security groups ...... EC2
#   3. EBS volumes attached to the instance ........ EBS (EC2 API)
#   4. EBS snapshots owned by this account ......... EBS (EC2 API)
#   5. S3 bucket protection settings ............... S3
#   6. S3 object count and total size .............. S3
#
# Credentials are never embedded. On EC2 the instance role is used
# automatically. On a workstation use a named profile or SSO session:
#   aws sso login --profile studyhub
#   AWS_PROFILE=studyhub ./scripts/aws-inventory.sh
#
# Inputs (flags override environment, environment overrides .env):
#   --region REGION        AWS region (default: AWS_REGION, then .env, then CLI config)
#   --bucket NAME          S3 bucket (default: S3_BUCKET_NAME from .env)
#   --instance-id ID       EC2 instance (default: this instance via IMDSv2)
#   -h, --help             Show this help
#
# Expected result: a readable report. Every section prints a table or a clear
# message. The script exits 0 when all checks ran, 1 when one or more failed,
# and 2 on a usage error.
#
# Safe error handling: `set -u` catches unset variables, each AWS call is
# wrapped so one failure does not stop the rest, IMDS calls time out after
# 2 seconds, and no destructive subcommand is ever invoked.

set -uo pipefail

REGION="${AWS_REGION:-}"
BUCKET="${S3_BUCKET_NAME:-}"
INSTANCE_ID=""
FAILURES=0
IMDS_TOKEN=""

usage() {
    cat <<'EOF'
Read-only inventory of the StudyHub AWS footprint.

Usage:
  ./scripts/aws-inventory.sh [--region REGION] [--bucket NAME] [--instance-id ID]

Options:
  --region REGION     AWS region (default: AWS_REGION, then .env, then CLI config)
  --bucket NAME       S3 bucket (default: S3_BUCKET_NAME from .env)
  --instance-id ID    EC2 instance (default: this instance via IMDSv2)
  -h, --help          Show this help

Credentials are never embedded. On EC2 the instance role is used; on a
workstation use AWS_PROFILE or `aws sso login`. All operations are read-only.
Exit codes: 0 success, 1 one or more checks failed, 2 usage error.
EOF
}

die() {
    printf 'ERROR: %s\n' "$1" >&2
    exit 2
}

note() {
    printf '  %s\n' "$1"
}

section() {
    printf '\n== %s ==\n' "$1"
}

fail() {
    printf '  FAILED: %s\n' "$1" >&2
    FAILURES=$((FAILURES + 1))
}

env_value() {
    # Read one key from .env without sourcing it (values may contain spaces).
    [ -f .env ] || return 0
    grep -E "^$1=" .env | tail -n 1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'
}

while [ $# -gt 0 ]; do
    case "$1" in
        --region)       [ $# -ge 2 ] || die "--region needs a value"; REGION="$2"; shift 2 ;;
        --bucket)       [ $# -ge 2 ] || die "--bucket needs a value"; BUCKET="$2"; shift 2 ;;
        --instance-id)  [ $# -ge 2 ] || die "--instance-id needs a value"; INSTANCE_ID="$2"; shift 2 ;;
        -h|--help)      usage; exit 0 ;;
        *)              die "unknown argument: $1 (use --help)" ;;
    esac
done

command -v aws >/dev/null 2>&1 || die "AWS CLI not found. Install AWS CLI v2 first."

REGION="${REGION:-$(env_value AWS_REGION)}"
REGION="${REGION:-$(aws configure get region 2>/dev/null || true)}"
[ -n "$REGION" ] || die "No region. Pass --region, set AWS_REGION, or run 'aws configure'."
BUCKET="${BUCKET:-$(env_value S3_BUCKET_NAME)}"
export AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION"

if [ -n "${AWS_ACCESS_KEY_ID:-}" ] || [ -n "${AWS_SECRET_ACCESS_KEY:-}" ]; then
    note "Warning: static AWS keys are present in the environment."
    note "Prefer an instance role or 'aws sso login' over long-lived keys."
fi

aws_cli() {
    aws --no-cli-pager "$@"
}

fetch_imds_token() {
    IMDS_TOKEN="$(curl -fsS --max-time 2 -X PUT \
        -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' \
        http://169.254.169.254/latest/api/token 2>/dev/null || true)"
}

metadata() {
    [ -n "$IMDS_TOKEN" ] || return 1
    curl -fsS --max-time 2 \
        -H "X-aws-ec2-metadata-token: $IMDS_TOKEN" \
        "http://169.254.169.254/latest/meta-data/$1" 2>/dev/null
}

printf 'StudyHub AWS inventory\n'
printf 'Region: %s\n' "$REGION"
printf 'Bucket: %s\n' "${BUCKET:-<not set>}"
printf 'Time:   %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')"

# ---------------------------------------------------------------------------
# 1. Identity (IAM / STS)
# ---------------------------------------------------------------------------
section "1. Caller identity (IAM / STS)"
if ! aws_cli sts get-caller-identity --output table; then
    fail "sts get-caller-identity (check credentials)"
fi

# ---------------------------------------------------------------------------
# 2. EC2 instance
# ---------------------------------------------------------------------------
if [ -z "$INSTANCE_ID" ]; then
    fetch_imds_token
    INSTANCE_ID="$(metadata instance-id || true)"
fi

if [ -z "$INSTANCE_ID" ]; then
    note "No instance id: not on EC2 and --instance-id was not given."
    note "Skipping EC2/EBS checks; S3 checks still run."
else
    section "2. EC2 instance $INSTANCE_ID"
    if ! aws_cli ec2 describe-instances \
        --instance-ids "$INSTANCE_ID" \
        --query 'Reservations[].Instances[].{State:State.Name,Type:InstanceType,AZ:Placement.AvailabilityZone,PublicIP:PublicIpAddress,PrivateIP:PrivateIpAddress,Image:ImageId,Key:KeyName,IAM:IamInstanceProfile.Arn}' \
        --output table; then
        fail "ec2 describe-instances"
    fi

    SG_IDS="$(aws_cli ec2 describe-instances \
        --instance-ids "$INSTANCE_ID" \
        --query 'Reservations[0].Instances[0].SecurityGroups[].GroupId' \
        --output text 2>/dev/null || true)"

    if [ -n "$SG_IDS" ]; then
        section "2b. Ingress rules"
        # shellcheck disable=SC2086
        if ! aws_cli ec2 describe-security-groups \
            --group-ids $SG_IDS \
            --query 'SecurityGroups[].IpPermissions[].{Protocol:IpProtocol,From:FromPort,To:ToPort,CIDR:IpRanges[0].CidrIp}' \
            --output table; then
            fail "ec2 describe-security-groups"
        fi
    fi

    # -----------------------------------------------------------------------
    # 3. EBS volumes
    # -----------------------------------------------------------------------
    section "3. EBS volumes attached to $INSTANCE_ID"
    VOLUME_IDS="$(aws_cli ec2 describe-volumes \
        --filters "Name=attachment.instance-id,Values=$INSTANCE_ID" \
        --query 'Volumes[].VolumeId' \
        --output text 2>/dev/null || true)"

    if [ -z "$VOLUME_IDS" ]; then
        fail "ec2 describe-volumes (no volumes found)"
    else
        if ! aws_cli ec2 describe-volumes \
            --filters "Name=attachment.instance-id,Values=$INSTANCE_ID" \
            --query 'Volumes[].{ID:VolumeId,Size:Size,Type:VolumeType,State:State,Device:Attachments[0].Device,Encrypted:Encrypted,DeleteOnTermination:Attachments[0].DeleteOnTermination}' \
            --output table; then
            fail "ec2 describe-volumes"
        fi

        # -------------------------------------------------------------------
        # 4. EBS snapshots for those volumes
        # -------------------------------------------------------------------
        section "4. Snapshots owned by this account"
        found_snapshot=0
        for volume in $VOLUME_IDS; do
            if ! out="$(aws_cli ec2 describe-snapshots \
                --owner-ids self \
                --filters "Name=volume-id,Values=$volume" \
                --query 'Snapshots[].{ID:SnapshotId,Volume:VolumeId,Started:StartTime,State:State,SizeGB:VolumeSize,Description:Description}' \
                --output table 2>&1)"; then
                fail "ec2 describe-snapshots for $volume"
                continue
            fi
            if printf '%s' "$out" | grep -q 'snap-'; then
                printf '%s\n' "$out"
                found_snapshot=1
            fi
        done
        if [ "$found_snapshot" -eq 0 ]; then
            note "No snapshots found for these volumes (snapshots are optional but recommended)."
        fi
    fi
fi

# ---------------------------------------------------------------------------
# 5. S3 bucket protection settings
# ---------------------------------------------------------------------------
section "5. S3 bucket protection"
if [ -z "$BUCKET" ]; then
    note "No bucket: pass --bucket or set S3_BUCKET_NAME in .env."
else
    if ! aws_cli s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
        fail "s3api head-bucket $BUCKET (missing or no access)"
    else
        note "Bucket exists and is reachable."

        if out="$(aws_cli s3api get-public-access-block --bucket "$BUCKET" \
            --query 'PublicAccessBlockConfiguration' --output table 2>&1)"; then
            printf '%s\n' "$out"
        else
            note "No public access block configured."
        fi

        if out="$(aws_cli s3api get-bucket-encryption --bucket "$BUCKET" \
            --query 'ServerSideEncryptionConfiguration.Rules[].ApplyServerSideEncryptionByDefault.SSEAlgorithm' \
            --output text 2>&1)"; then
            note "Default encryption: $out"
        else
            note "No default bucket encryption configured."
        fi

        if out="$(aws_cli s3api get-bucket-versioning --bucket "$BUCKET" \
            --query 'Status' --output text 2>&1)"; then
            note "Versioning: ${out:-not enabled}"
        else
            note "Versioning: not enabled"
        fi

        # -------------------------------------------------------------------
        # 6. S3 inventory
        # -------------------------------------------------------------------
        section "6. S3 objects"
        if summary="$(aws_cli s3 ls "s3://$BUCKET" --recursive --summarize 2>&1)"; then
            objects="$(printf '%s\n' "$summary" | awk -F: '/Total Objects/ {gsub(/ /,"",$2); print $2}')"
            size="$(printf '%s\n' "$summary" | awk -F: '/Total Size/ {sub(/^ /,"",$2); print $2}')"
            note "Objects: ${objects:-0}"
            note "Size:    ${size:-0 B}"
        else
            fail "s3 ls s3://$BUCKET"
        fi
    fi
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
printf '\n'
if [ "$FAILURES" -ne 0 ]; then
    printf '%d check(s) failed.\n' "$FAILURES" >&2
    exit 1
fi
printf 'Inventory complete; all checks ran successfully.\n'
