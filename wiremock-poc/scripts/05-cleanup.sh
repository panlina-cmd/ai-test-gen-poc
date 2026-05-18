#!/bin/bash
set -e

echo "🧹 Cleaning up..."
cd "$(dirname "$0")/.."

docker compose down -v

echo "✅ WireMock stopped and removed."
echo ""
echo "Note: mappings/ and recordings/ are preserved."
echo "To fully reset: rm -rf mappings/* recordings/*"
