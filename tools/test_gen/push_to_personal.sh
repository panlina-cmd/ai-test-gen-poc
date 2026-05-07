#!/usr/bin/env bash
# Initialize the POC as a git repo and push to the user's personal GitHub.
#
# Run from a regular terminal (NOT the Cursor sandbox).
#
# Usage:
#   ./tools/test_gen/push_to_personal.sh                    # creates panlina-cmd/ai-test-gen-poc
#   GH_USER=other-user GH_REPO=other-name ./push_to_personal.sh
#
# Steps:
#   1. git init in ~/IdeaProjects/ai-test-gen-poc
#   2. Initial commit with all files
#   3. gh repo create (private by default)
#   4. git push -u origin main
#   5. Print the new repo URL

set -euo pipefail

POC=~/IdeaProjects/ai-test-gen-poc
GH_USER="${GH_USER:-panlina-cmd}"
GH_REPO="${GH_REPO:-ai-test-gen-poc}"
VISIBILITY="${VISIBILITY:-private}"   # private | public | internal

cd "$POC"

echo "========== Step 1: git init =========="
if [[ ! -d .git ]]; then
  git init -b main
else
  echo ".git already exists; skipping init"
fi

echo
echo "========== Step 2: stage + initial commit =========="
git add .
git status -s | head -20
echo
read -r -p "Create initial commit with the above files? [y/N] " ans
if [[ "$ans" != "y" && "$ans" != "Y" ]]; then
  echo "Aborted."
  exit 1
fi

git commit -m "Initial commit — AI Test Gen POC (Stage 1A, Lark Task path)

Validates Stage 1A of the AI Testing Technical Design:
turn an unstructured Lark Task description into a reviewable Draft PR
with Karate test scaffolding in the target service-test repo.

First live run on 2026-05-07 against Lark task t291051
'[Campaign Support] Search Form Condition Type or Route N sign'.
Generated tests landed at:
  traveloka/fpr-fprtckt branch ai-tests/req-t291051
  service-test/src/test/java/fprtckt/campaignRulesService/ai-generated/req-t291051/

Includes:
- domain-context.yaml             team-owned LLM context
- copilot-instructions.md         agent rules
- tools/test_gen/poc.py            poller + LLM gateway client
- tools/test_gen/prompts/          prompt templates
- service-test/.../ai-generated/   reference output from this run
- docs/POC-RUN-LOG.md              full trace
- docs/PR-BODY-DRAFT.md            PR body template"

echo
echo "========== Step 3: create personal repo =========="
echo "Will create: ${GH_USER}/${GH_REPO} (${VISIBILITY})"
read -r -p "Proceed? [y/N] " ans
if [[ "$ans" != "y" && "$ans" != "Y" ]]; then
  echo "Aborted before remote create."
  echo "If you still want to push, set the remote manually:"
  echo "  git remote add origin git@github.com:${GH_USER}/${GH_REPO}.git"
  echo "  git push -u origin main"
  exit 1
fi

# Create the repo (gh accepts visibility flag)
gh repo create "${GH_USER}/${GH_REPO}" \
  --"${VISIBILITY}" \
  --description "AI Test Gen POC — Stage 1A: Lark Task → Karate tests → PR" \
  --source=. \
  --remote=origin \
  --push

echo
echo "========== Done =========="
echo "Repo:  https://github.com/${GH_USER}/${GH_REPO}"
echo "Pushed branch: main"
