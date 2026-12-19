#!/usr/bin/env bash
set -euo pipefail
: "${TOKEN:?Set local authorized bearer token}"
BASE="${BASE:-http://127.0.0.1:8000}"
api(){ curl --fail-with-body -sS -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" "$@"; }
api "$BASE/api/me";echo
api -X POST "$BASE/api/snapshots" --data-binary @examples/enterprise_snapshot.json;echo
api -X POST "$BASE/api/runs" -H "Idempotency-Key: impact-0001" -d '{"kind":"impact","target":"enterprise:crm","deadline_seconds":3600}';echo
api "$BASE/api/dashboard";echo
