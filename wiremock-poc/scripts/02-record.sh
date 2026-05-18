#!/bin/bash
set -e

# Recording mode: proxy requests to real staging and capture responses
# Usage: ./02-record.sh [target_base_url]
# Default target: https://fprtckt.fpr.stg-tvlk.cloud

TARGET_URL="${1:-https://fprtckt.fpr.stg-tvlk.cloud}"

echo "🔴 Starting recording mode..."
echo "   Target: $TARGET_URL"
echo ""

curl -s -X POST http://localhost:8080/__admin/recordings/start \
  -H "Content-Type: application/json" \
  -d "{
    \"targetBaseUrl\": \"$TARGET_URL\",
    \"captureHeaders\": {
      \"Content-Type\": {},
      \"Accept\": {},
      \"X-Request-ID\": {}
    },
    \"requestBodyPattern\": {
      \"matcher\": \"equalToJson\",
      \"ignoreArrayOrder\": true,
      \"ignoreExtraElements\": true
    }
  }" | python3 -m json.tool

echo ""
echo "✅ Recording started!"
echo "   Send requests to http://localhost:8080 — they will be proxied to $TARGET_URL"
echo ""
echo "   When done, run: ./03-stop-recording.sh"
