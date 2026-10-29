#!/usr/bin/env bash
# Installs a git pre-commit hook: docs_check.py + the critical self-tests.
# Not run automatically. To remove: rm .git/hooks/pre-commit
set -euo pipefail
cd "$(dirname "$0")/.."
HOOK="$(git rev-parse --git-path hooks)/pre-commit"
cat >"$HOOK" <<'HOOK_EOF'
#!/usr/bin/env bash
cd "$(git rev-parse --show-toplevel)" || exit 1
python3 scripts/docs_check.py || { echo "pre-commit: fix the docs drift above."; exit 1; }
python3 tests/run_tests.py --critical-only || { echo "pre-commit: a critical test failed."; exit 1; }
HOOK_EOF
chmod +x "$HOOK"
echo "installed: $HOOK"
