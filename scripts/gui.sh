#!/usr/bin/env bash
# Start Sentinel Desk (the local GUI server). On the Mac it opens the
# browser; on the phone it prints the URL. Extra arguments go to `serve`.
set -uo pipefail
cd "$(dirname "$0")/.."
[ -f .venv/bin/activate ] && source .venv/bin/activate
if command -v open >/dev/null 2>&1 && [ "$(uname)" = "Darwin" ]; then
  exec python3 scripts/gui_server.py serve --open "$@"
fi
exec python3 scripts/gui_server.py serve "$@"
