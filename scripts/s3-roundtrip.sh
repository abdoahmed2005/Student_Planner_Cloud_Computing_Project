#!/usr/bin/env bash
#
# Repeatable S3 read/write check for the StudyHub materials bucket.
#
#   ./scripts/s3-roundtrip.sh
#   ./scripts/s3-roundtrip.sh --bucket studyhub-materials-1 --region us-east-1
#   ./scripts/s3-roundtrip.sh --prefix ops-checks --keep   # leave the object for inspection
#   AWS_PROFILE=studyhub ./scripts/s3-roundtrip.sh --bucket my-test-bucket
#
# What it does (four S3 operations against one throwaway object):
#   1. put-object     upload a small generated file with AES256 server-side encryption
#   2. head-object    verify size, encryption, and custom metadata
#   3. get-object     download it again and compare SHA-256 checksums
#   4. delete-object  remove only the object this run created
#
# Inputs (flags override environment, environment overrides .env):
#   --bucket NAME     S3 bucket (default: S3_BUCKET_NAME from .env)
#   --region REGION   AWS region (default: AWS_REGION / CLI config)
#   --prefix PREFIX   key prefix for the temporary object (default: ops-checks)
#   --keep            do not delete the test object (inspect it in the console)
#   -h, --help        show this help
#
# Expected result: 4 PASS lines and exit 0. Exit 1 if any check fails, 2 on a
# usage or configuration error. The temporary local files are removed on exit.
#
# Safe error handling: `set -euo pipefail`, the temporary object key includes a
# UTC timestamp and the process id, a trap always deletes that exact key and the
# temp directory (even after a failure), and only this run's object is touched.
# No credentials are embedded: on EC2 the instance role is used automatically.
# The test object lives under <prefix>/ and the role needs PutObject,
# GetObject, DeleteObject, and ListBucket for the bucket/prefix used.

set -euo pipefail

BUCKET="${S3_BUCKET_NAME:-}"
REGION="${AWS_REGION:-}"
PREFIX="ops-checks"
KEEP=0
TMP_DIR=""
OBJECT_KEY=""

usage() {
    cat <<'EOF'
Repeatable S3 read/write check for the StudyHub materials bucket.

Usage:
  ./scripts/s3-roundtrip.sh [--bucket NAME] [--region REGION] [--prefix PREFIX] [--keep]

Options:
  --bucket NAME     S3 bucket (default: S3_BUCKET_NAME from .env)
  --region REGION   AWS region (default: AWS_REGION, then .env, then CLI config)
  --prefix PREFIX   key prefix for the temporary object (default: ops-checks)
  --keep            keep the uploaded test object instead of deleting it
  -h, --help        show this help

Performs put-object, head-object, get-object, and delete-object on a single
throwaway object, comparing SHA-256 checksums. No credentials are embedded.
Exit codes: 0 all checks passed, 1 a check failed, 2 usage/configuration error.
EOF
}

die() {
    printf 'ERROR: %s\n' "$1" >&2
    exit 2
}

note() {
    printf '  %s\n' "$1"
}

pass() {
    printf 'PASS  %s\n' "$1"
}

fail() {
    printf 'FAIL  %s\n' "$1" >&2
    exit 1
}

env_value() {
    # Read one key from .env without sourcing it (values may contain spaces).
    # The trailing `|| true` keeps `set -e` scripts alive when the key is absent.
    [ -f .env ] || return 0
    grep -E "^$1=" .env 2>/dev/null | tail -n 1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' || true
}

while [ $# -gt 0 ]; do
    case "$1" in
        --bucket)  [ $# -ge 2 ] || die "--bucket needs a value"; BUCKET="$2"; shift 2 ;;
        --region)  [ $# -ge 2 ] || die "--region needs a value"; REGION="$2"; shift 2 ;;
        --prefix)  [ $# -ge 2 ] || die "--prefix needs a value"; PREFIX="$2"; shift 2 ;;
        --keep)    KEEP=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *)         die "unknown argument: $1 (use --help)" ;;
    esac
done

command -v aws >/dev/null 2>&1 || die "AWS CLI not found. Install AWS CLI v2 first."
command -v sha256sum >/dev/null 2>&1 || command -v shasum >/dev/null 2>&1 \
    || die "Neither sha256sum nor shasum is available."

REGION="${REGION:-$(env_value AWS_REGION)}"
REGION="${REGION:-$(aws configure get region 2>/dev/null || true)}"
BUCKET="${BUCKET:-$(env_value S3_BUCKET_NAME)}"
[ -n "$REGION" ] || die "No region. Pass --region, set AWS_REGION, or run 'aws configure'."
[ -n "$BUCKET" ] || die "No bucket. Pass --bucket or set S3_BUCKET_NAME in .env."
# Normalize a trailing slash so keys always look like "<prefix>/<file>".
PREFIX="${PREFIX%/}"

export AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION"

aws_cli() {
    aws --no-cli-pager "$@"
}

checksum() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}'
    else
        shasum -a 256 "$1" | awk '{print $1}'
    fi
}

TMP_DIR="$(mktemp -d)"
OBJECT_KEY="$PREFIX/studyhub-roundtrip-$(date -u +%Y%m%dT%H%M%SZ)-$$.txt"

cleanup() {
    status=$?
    trap - EXIT
    if [ "$KEEP" -eq 0 ] && [ -n "$OBJECT_KEY" ]; then
        # Best effort: remove only the exact key this run created.
        if aws_cli s3api head-object --bucket "$BUCKET" --key "$OBJECT_KEY" >/dev/null 2>&1; then
            if aws_cli s3api delete-object --bucket "$BUCKET" --key "$OBJECT_KEY" >/dev/null 2>&1; then
                printf '   cleanup: deleted s3://%s/%s\n' "$BUCKET" "$OBJECT_KEY"
            else
                printf '   cleanup: could not delete s3://%s/%s\n' "$BUCKET" "$OBJECT_KEY" >&2
            fi
        fi
    elif [ "$KEEP" -eq 1 ]; then
        printf '   cleanup: kept s3://%s/%s (--keep)\n' "$BUCKET" "$OBJECT_KEY"
    fi
    [ -n "$TMP_DIR" ] && rm -rf "$TMP_DIR"
    exit "$status"
}
trap cleanup EXIT

printf 'StudyHub S3 round trip\n'
printf 'Bucket:  %s\n' "$BUCKET"
printf 'Region:  %s\n' "$REGION"
printf 'Key:     %s\n' "$OBJECT_KEY"
printf 'Time:    %s\n\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')"

SAMPLE="$TMP_DIR/sample.txt"
DOWNLOAD="$TMP_DIR/downloaded.txt"
printf 'StudyHub S3 round-trip check\nnonce: %s-%s\n' "$(date -u +%s)" "$$" > "$SAMPLE"
SIZE="$(wc -c < "$SAMPLE" | tr -d ' ')"
SOURCE_SHA="$(checksum "$SAMPLE")"

# 1. Upload ---------------------------------------------------------------
if aws_cli s3api put-object \
    --bucket "$BUCKET" \
    --key "$OBJECT_KEY" \
    --body "$SAMPLE" \
    --server-side-encryption AES256 \
    --metadata "studyhub-check=roundtrip" >/dev/null; then
    pass "put-object uploaded $SIZE bytes"
else
    fail "put-object s3://$BUCKET/$OBJECT_KEY"
fi

# 2. Inspect metadata -----------------------------------------------------
if ! HEAD="$(aws_cli s3api head-object \
    --bucket "$BUCKET" \
    --key "$OBJECT_KEY" \
    --query '[ContentLength, ServerSideEncryption, Metadata."studyhub-check"]' \
    --output text)"; then
    fail "head-object s3://$BUCKET/$OBJECT_KEY"
fi
IFS=$'\t' read -r REMOTE_SIZE REMOTE_ENC REMOTE_META <<< "$HEAD" || true
[ "$REMOTE_SIZE" = "$SIZE" ] || fail "head-object size mismatch (local $SIZE, remote $REMOTE_SIZE)"
[ "$REMOTE_ENC" = "AES256" ] || fail "expected AES256 encryption, got '${REMOTE_ENC:-<none>}'"
[ "$REMOTE_META" = "roundtrip" ] || fail "metadata mismatch (got '${REMOTE_META:-<none>}')"
pass "head-object size=$REMOTE_SIZE encryption=$REMOTE_ENC metadata=$REMOTE_META"

# 3. Download and verify --------------------------------------------------
if aws_cli s3api get-object \
    --bucket "$BUCKET" \
    --key "$OBJECT_KEY" \
    "$DOWNLOAD" >/dev/null; then
    DOWNLOAD_SHA="$(checksum "$DOWNLOAD")"
    if [ "$DOWNLOAD_SHA" = "$SOURCE_SHA" ]; then
        pass "get-object checksum matches ($DOWNLOAD_SHA)"
    else
        fail "get-object checksum differs (source $SOURCE_SHA, download $DOWNLOAD_SHA)"
    fi
else
    fail "get-object s3://$BUCKET/$OBJECT_KEY"
fi

# 4. Delete ---------------------------------------------------------------
if [ "$KEEP" -eq 1 ]; then
    note "Skipping delete because --keep was given."
else
    if aws_cli s3api delete-object --bucket "$BUCKET" --key "$OBJECT_KEY" >/dev/null; then
        pass "delete-object removed the test object"
    else
        fail "delete-object s3://$BUCKET/$OBJECT_KEY"
    fi
    # The EXIT trap re-checks for the key and stays silent if it is already gone.
fi

printf '\nAll S3 round-trip checks passed.\n'
