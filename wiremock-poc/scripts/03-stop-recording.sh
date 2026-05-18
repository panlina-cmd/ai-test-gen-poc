#!/bin/bash
set -e

echo "⏹️  Stopping recording..."

RESULT=$(curl -s -X POST http://localhost:8080/__admin/recordings/stop)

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
