#!/bin/bash
# Compare test generation quality: Copilot CLI vs Gemini
# Usage: ./scripts/compare_engines.sh <pr_number>

set -euo pipefail

PR=${1:?"Usage: $0 <pr_number>"}
REPO=${2:-"traveloka/fpr-fprtckt"}
OUTPUT_DIR="generated-tests/pr-${PR}"

echo "🔬 Comparing test generation for PR #${PR}"
echo "============================================="

# --- Approach 1: Gemini ---
echo ""
echo "🤖 [1/2] Generating with Gemini (existing pipeline)..."
mkdir -p "${OUTPUT_DIR}/gemini"

python scripts/flow_a_cli.py generate --pr "${PR}" 2>&1 | tee "${OUTPUT_DIR}/gemini/log.txt"

# Move generated spec to gemini dir (if it was written to default location)
if [ -f "generated-tests/pr-${PR}/spec.yaml" ]; then
  mv "generated-tests/pr-${PR}/spec.yaml" "${OUTPUT_DIR}/gemini/" 2>/dev/null || true
fi

echo "✅ Gemini generation complete"

# --- Approach 2: Copilot CLI ---
echo ""
echo "🧑‍💻 [2/2] Generating with Copilot CLI + testgen-fprtckt skill..."
mkdir -p "${OUTPUT_DIR}/copilot"

PROMPT=$(sed "s/{{PR_NUMBER}}/${PR}/g; s|{{REPO}}|${REPO}|g" .github/prompts/testgen-prompt.md)

copilot -p "${PROMPT}" \
  --allow-all \
  --quiet \
  --share "${OUTPUT_DIR}/copilot/session.md" \
  --plugin-dir .github/skills/testgen-fprtckt \
  --add-dir ~/IdeaProjects/fpr-fprtckt

echo "✅ Copilot CLI generation complete"

# --- Compare ---
echo ""
echo "📊 Comparison Results"
echo "============================================="
echo ""

GEMINI_FEATURES=$(find "${OUTPUT_DIR}/gemini" -name '*.feature' 2>/dev/null | wc -l | tr -d ' ')
COPILOT_FEATURES=$(find "${OUTPUT_DIR}/copilot" -name '*.feature' 2>/dev/null | wc -l | tr -d ' ')
GEMINI_SCENARIOS=$(grep -r 'Scenario:' "${OUTPUT_DIR}/gemini/" 2>/dev/null | wc -l | tr -d ' ')
COPILOT_SCENARIOS=$(grep -r 'Scenario:' "${OUTPUT_DIR}/copilot/" 2>/dev/null | wc -l | tr -d ' ')
GEMINI_ASSERTS=$(grep -r 'match\|assert\|status' "${OUTPUT_DIR}/gemini/" 2>/dev/null | grep -v 'log\|#' | wc -l | tr -d ' ')
COPILOT_ASSERTS=$(grep -r 'match\|assert\|status' "${OUTPUT_DIR}/copilot/" 2>/dev/null | grep -v 'log\|#' | wc -l | tr -d ' ')

printf "%-20s %10s %10s\n" "Metric" "Gemini" "Copilot"
printf "%-20s %10s %10s\n" "---" "---" "---"
printf "%-20s %10s %10s\n" ".feature files" "${GEMINI_FEATURES}" "${COPILOT_FEATURES}"
printf "%-20s %10s %10s\n" "Scenarios" "${GEMINI_SCENARIOS}" "${COPILOT_SCENARIOS}"
printf "%-20s %10s %10s\n" "Assertions" "${GEMINI_ASSERTS}" "${COPILOT_ASSERTS}"

echo ""
echo "📁 Output location: ${OUTPUT_DIR}/"
echo "   ${OUTPUT_DIR}/gemini/   — Gemini output"
echo "   ${OUTPUT_DIR}/copilot/  — Copilot CLI output"
echo ""
echo "👀 Manual review: compare spec quality, assertion depth, domain accuracy"
