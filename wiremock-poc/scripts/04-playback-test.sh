#!/bin/bash
set -e

echo "▶️  Testing playback mode..."
echo ""

# List all registered stubs
STUB_COUNT=$(curl -s http://localhost:8080/__admin/mappings | python3 -c "
import json, sys
data = json.load(sys.stdin)
mappings = data.get('mappings', [])
print(len(mappings))
for m in mappings[:20]:
    req = m.get('request', {})
    method = req.get('method', '?')
    url = req.get('url', req.get('urlPattern', req.get('urlPathPattern', '?')))
    print(f'  [{method}] {url}')
")

echo "📋 Registered stubs: $STUB_COUNT"
echo ""

# Try hitting the first available stub
FIRST_URL=$(curl -s http://localhost:8080/__admin/mappings | python3 -c "
import json, sys
data = json.load(sys.stdin)
mappings = data.get('mappings', [])
if mappings:
    req = mappings[0].get('request', {})
    print(req.get('url', req.get('urlPattern', '')))
" 2>/dev/null)

if [ -n "$FIRST_URL" ] && [ "$FIRST_URL" != "" ]; then
    echo "🔄 Sending test request to: $FIRST_URL"
    RESPONSE=$(curl -s -w "\n---HTTP_CODE:%{http_code}" "http://localhost:8080${FIRST_URL}")
    HTTP_CODE=$(echo "$RESPONSE" | grep "HTTP_CODE:" | cut -d: -f2)
    BODY=$(echo "$RESPONSE" | sed '/---HTTP_CODE:/d')
    echo "   Status: $HTTP_CODE"
    echo "   Response (first 200 chars): ${BODY:0:200}"
else
    echo "⚠️  No stubs found. Run recording first (./02-record.sh)"
fi
