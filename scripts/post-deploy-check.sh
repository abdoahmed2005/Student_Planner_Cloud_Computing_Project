#!/usr/bin/env bash
#
# Post-deploy smoke checks for StudyHub.
#
#   BASE_URL=https://studyhub.example.com EXPECT_HSTS=1 ./scripts/post-deploy-check.sh
#
# Exits non-zero if any check fails. Safe to run after every deployment.

set -uo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
EXPECT_HSTS="${EXPECT_HSTS:-0}"
EXPECT_HTTPS_REDIRECT="${EXPECT_HTTPS_REDIRECT:-0}"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

failures=0
body="$TMP_DIR/body"
headers="$TMP_DIR/headers"

pass() { printf 'PASS  %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; failures=$((failures + 1)); }

request() {
    # request <path> -> writes body/headers, echoes status code
    curl -sS -L --max-time 20 -D "$headers" -o "$body" \
        -w '%{http_code}' "$BASE_URL$1" || echo "000"
}

check_status() {
    local path="$1" expected="$2" label="$3" status
    status="$(request "$path")"
    if [ "$status" = "$expected" ]; then
        pass "$label ($status)"
    else
        fail "$label (expected $expected, got $status)"
    fi
}

check_contains() {
    local path="$1" needle="$2" label="$3"
    request "$path" >/dev/null
    if grep -qi -- "$needle" "$body"; then
        pass "$label"
    else
        fail "$label (missing '$needle')"
    fi
}

check_header() {
    local path="$1" header="$2" label="$3"
    request "$path" >/dev/null
    if grep -qi "^$header:" "$headers"; then
        pass "$label"
    else
        fail "$label (missing $header)"
    fi
}

echo "Checking $BASE_URL"
check_status "/healthz" "200" "health endpoint"
check_contains "/healthz" "ok" "database health payload"
check_status "/auth/login" "200" "login page"
check_contains "/auth/login" "Log in" "login form renders"
check_status "/auth/forgot-password" "200" "forgot-password page"
check_contains "/auth/forgot-password" "email" "reset form renders"
check_status "/auth/reset-password/not-a-real-token" "400" "invalid reset token rejected"

check_header "/healthz" "X-Content-Type-Options" "nosniff header"
check_header "/healthz" "X-Frame-Options" "frame-options header"
check_header "/healthz" "Referrer-Policy" "referrer-policy header"

if [ "$EXPECT_HSTS" = "1" ]; then
    check_header "/healthz" "Strict-Transport-Security" "HSTS header"
fi

if [ "$EXPECT_HTTPS_REDIRECT" = "1" ]; then
    plain="${BASE_URL/https:\/\//http://}"
    status="$(curl -sS -o /dev/null --max-time 15 -w '%{http_code}' "$plain/healthz" || echo "000")"
    if [ "$status" = "301" ] || [ "$status" = "308" ]; then
        pass "HTTP redirects to HTTPS ($status)"
    else
        fail "HTTP redirects to HTTPS (got $status)"
    fi
fi

if command -v docker >/dev/null 2>&1 && docker compose ps >/dev/null 2>&1; then
    unhealthy="$(docker compose ps --status running --format '{{.Name}}' 2>/dev/null | wc -l)"
    if [ "$unhealthy" -ge 2 ]; then
        pass "compose services running ($unhealthy)"
    else
        fail "compose services running (found $unhealthy)"
    fi
fi

echo
if [ "$failures" -ne 0 ]; then
    echo "$failures check(s) failed."
    exit 1
fi
echo "All post-deploy checks passed."
