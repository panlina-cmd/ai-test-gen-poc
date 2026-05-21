#!/bin/bash
set -e

WIREMOCK_URL="${WIREMOCK_URL:-http://localhost:8080}"

echo "⏹️  Stopping recording..."

RESULT=$(curl -s -X POST "$WIREMOCK_URL/__admin/recordings/stop" 2>/dev/null || echo '{"mappings":[]}')

MAPPING_COUNT=$(echo "$RESULT" | python3 -c "
import json, sys
data = json.load(sys.stdin)
mappings = data.get('mappings', [])
print(len(mappings))
for m in mappings[:10]:
    req = m.get('request', {})
    print(f'  [{req.get(\"method\", \"?\")}] {req.get(\"url\", req.get(\"urlPattern\", \"?\"))}')
" 2>/dev/null || echo "0")

echo ""
echo "✅ Recording stopped! $MAPPING_COUNT mapping(s) captured."
echo ""
echo "📁 Mappings saved to: ./mappings/"
echo "📁 Response bodies saved to: ./recordings/"
echo ""
ls -la mappings/ 2>/dev/null | tail -5

# Disable proxy pass-through so WireMock doesn't intercept traffic
echo ""
echo "🔌 Disabling proxy pass-through..."
curl -s -X POST "$WIREMOCK_URL/__admin/settings" \
  -H "Content-Type: application/json" \
  -d '{"proxyPassThrough": false}' 2>/dev/null && echo "   ✓ Proxy disabled" || echo "   (WireMock not running)"

# Shutdown WireMock process
echo ""
echo "🛑 Shutting down WireMock..."
curl -s -X POST "$WIREMOCK_URL/__admin/shutdown" 2>/dev/null && echo "   ✓ WireMock stopped" || echo "   (already stopped)"
echo ""
echo "✅ All done. Port 8080 is free."
