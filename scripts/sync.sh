#!/usr/bin/env bash
# ============================================================
# Market Sentinel — sync state to a PRIVATE GitHub repo.
#
#   bash scripts/sync.sh push     dump + commit + push   (writer only)
#   bash scripts/sync.sh pull     fetch + restore        (any device)
#
# Called automatically at the end of a successful daily/weekly run.
# Only a device marked "writer" may push — this prevents the laptop from
# silently overwriting the phone's history (split-brain).
#
# Set the role once per device:
#   echo writer > data/device_role     # the phone (production)
#   echo reader > data/device_role     # your Mac (debugging)
# ============================================================
set -uo pipefail
cd "$(dirname "$0")/.."
[ -f .venv/bin/activate ] && source .venv/bin/activate

MODE="${1:-push}"
ROLE="$(cat data/device_role 2>/dev/null || echo reader)"

if [ ! -d .git ]; then
  echo "[sync] not a git repo — see README 'State sync' to set it up."
  exit 0
fi

# ---------------------------------------------------------------- pull
if [ "$MODE" = "pull" ]; then
  git fetch origin || { echo "[sync] fetch failed (offline?)"; exit 0; }
  BRANCH="$(git rev-parse --abbrev-ref HEAD)"
  if ! git merge --ff-only "origin/$BRANCH" 2>/dev/null; then
    echo "[sync] ⚠️  local and remote have diverged."
    echo "       This device is '$ROLE'. If it is the reader, discard local:"
    echo "       git reset --hard origin/$BRANCH   (loses local state edits)"
    exit 1
  fi
  python3 scripts/state.py restore
  exit 0
fi

# ---------------------------------------------------------------- push
if [ "$ROLE" != "writer" ]; then
  echo "[sync] device role is '$ROLE' — dumping locally but NOT pushing."
  python3 scripts/state.py dump
  exit 0
fi

python3 scripts/state.py dump || { echo "[sync] dump failed"; exit 1; }

git add -A state/ 2>/dev/null
if git diff --cached --quiet; then
  echo "[sync] no state changes to commit"
else
  git commit -q -m "state: $(date +%F) from $(uname -n)" || true
  echo "[sync] committed state for $(date +%F)"
fi

# rebase on remote so a manual commit elsewhere is not lost
git fetch origin -q 2>/dev/null || { echo "[sync] offline — will push next run"; exit 0; }
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
# self_update.py rolled this device back from origin/$BRANCH because that
# code failed its self-tests. Rebasing onto it here would put the broken code
# straight back under the next run. The state commit stays local and is
# pushed once a fixed push arrives.
if [ -f data/.bad_commit ] && \
   [ "$(head -n1 data/.bad_commit)" = "$(git rev-parse "origin/$BRANCH" 2>/dev/null)" ]; then
  echo "[sync] origin/$BRANCH failed its self-tests on this device — state"
  echo "       committed locally, NOT pushed; it goes up after the fix."
  exit 0
fi
if ! git rebase "origin/$BRANCH" -q 2>/dev/null; then
  git rebase --abort 2>/dev/null
  echo "[sync] ⚠️  rebase conflict — resolve manually, state NOT pushed."
  exit 1
fi
if git push -q origin "$BRANCH" 2>/dev/null; then
  echo "[sync] ✅ pushed state to GitHub"
else
  echo "[sync] ⚠️  push failed (offline or auth) — data is safe locally, "
  echo "       will retry after the next successful run."
fi
