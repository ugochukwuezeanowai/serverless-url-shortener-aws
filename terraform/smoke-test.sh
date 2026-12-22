#!/usr/bin/env bash
# End-to-end check of the Terraform copy. Run from the terraform folder in CloudShell,
# after "terraform apply":   bash smoke-test.sh
# It creates (or reuses) a throwaway test user, then checks:
#   1. creating a link without signing in is refused (401)
#   2. a signed-in user can create a link (201)
#   3. the short link redirects to the right address (302)
#   4. the click is counted once by the counter (clicks = 1)
# The password is typed at a hidden prompt and is never written to a file.
set -uo pipefail

PREFIX="${PREFIX:-tf-}"
EMAIL="${TEST_EMAIL:-tf-test@example.com}"
TARGET="https://example.com/"
FAILS=0

POOL=$(terraform output -raw user_pool_id)
CLIENT=$(terraform output -raw app_client_id)
API=$(terraform output -raw api_url)

check() { # check "name" "expected" "actual"
  if [ "$2" = "$3" ]; then echo "PASS  $1"; else echo "FAIL  $1 (expected $2, got $3)"; FAILS=$((FAILS+1)); fi
}

read -r -s -p "Password for the test user (needs upper and lower case, a number and a symbol): " PW; echo

# Create the user; if it already exists, only the password is set again.
aws cognito-idp admin-create-user --user-pool-id "$POOL" --username "$EMAIL" \
  --user-attributes Name=email,Value="$EMAIL" Name=email_verified,Value=true \
  --message-action SUPPRESS > /dev/null 2>&1 || true
aws cognito-idp admin-set-user-password --user-pool-id "$POOL" --username "$EMAIL" \
  --password "$PW" --permanent || { echo "Could not set the password"; exit 1; }

TOKEN=$(aws cognito-idp initiate-auth --auth-flow USER_PASSWORD_AUTH --client-id "$CLIENT" \
  --auth-parameters USERNAME="$EMAIL",PASSWORD="$PW" \
  --query AuthenticationResult.IdToken --output text) || { echo "Sign-in failed"; exit 1; }

code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/links")
check "create link without a token is refused" 401 "$code"

resp=$(curl -s -w '\n%{http_code}' -X POST "$API/links" \
  -H "Authorization: $TOKEN" -H "Content-Type: application/json" \
  -d "{\"url\":\"$TARGET\"}")
status=$(echo "$resp" | tail -n1)
short=$(echo "$resp" | head -n1 | python3 -c 'import sys,json; print(json.load(sys.stdin).get("code",""))' 2>/dev/null)
check "signed-in user creates a link" 201 "$status"

out=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url} %{time_total}' "$API/$short")
check "short link redirects to the right address" "302 $TARGET" "$(echo "$out" | cut -d' ' -f1-2)"
echo "      redirect took $(echo "$out" | cut -d' ' -f3) s"

sleep 20
clicks=$(aws dynamodb get-item --table-name "${PREFIX}links" --key "{\"code\":{\"S\":\"$short\"}}" \
  --query 'Item.clicks.N' --output text)
check "click counted once by the counter" 1 "$clicks"

echo
if [ "$FAILS" -eq 0 ]; then echo "All checks passed."; else echo "$FAILS check(s) failed."; fi
exit "$FAILS"
