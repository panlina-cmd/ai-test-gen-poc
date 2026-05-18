#!/bin/bash
set -e

echo "🚀 Starting WireMock POC..."
cd "$(dirname "$0")/.."

docker compose up -d wiremock

echo "⏳ Waiting for WireMock to be healthy..."
until curl -sf http://localhost:8080/__admin/health > /dev/null 2>&1; do
  sleep 1
  printf "."
done

echo ""
echo "✅ WireMock is ready at http://localhost:8080"
echo ""
echo "Admin API:  http://localhost:8080/__admin"
echo "Mappings:   http://localhost:8080/__admin/mappings"
echo "Requests:   http://localhost:8080/__admin/requests"
