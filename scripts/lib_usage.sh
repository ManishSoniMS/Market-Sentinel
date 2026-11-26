# Sourced by the run scripts (not run directly). Records what each stage and
# each Claude call costs into out/usage.jsonl via scripts/usage.py.
# Every helper is best-effort: a logging problem must never fail a run.
#
#   usage_begin india          start a run record
#   stage NAME cmd args...     run cmd, record wall time / exit code / network
#                              bytes, and return cmd's own exit code
#   usage_claude MODEL FILE N  record one `claude -p --output-format json` call
#   usage_end india ok|fail    append the finished run to out/usage.jsonl

usage_begin() { python3 scripts/usage.py begin "$1" >/dev/null 2>&1 || true; }

usage_end()   { python3 scripts/usage.py end "$1" "${2:-ok}" >>"${LOG:-/dev/null}" 2>&1 || true; }

usage_claude() { python3 scripts/usage.py claude "$1" "$2" "${3:-0}" >>"${LOG:-/dev/null}" 2>&1 || true; }

# bytes sent+received on non-loopback interfaces since boot (Linux/Android).
# Empty elsewhere: the log then says "unknown" instead of guessing.
_net_bytes() {
  [ -r /proc/net/dev ] || return 0
  awk -F'[: ]+' 'NR>2 && $2!="lo" {s+=$3+$11} END{print s+0}' /proc/net/dev 2>/dev/null
}

stage() {
  local name="$1"; shift
  local t0 n0 n1 rc nb=""
  t0=$(date +%s); n0=$(_net_bytes)
  MS_STAGE="$name" "$@"
  rc=$?
  n1=$(_net_bytes)
  if [ -n "$n0" ] && [ -n "$n1" ]; then nb=$(( n1 - n0 )); fi
  python3 scripts/usage.py stage "$name" "$rc" "$(( $(date +%s) - t0 ))" $nb >/dev/null 2>&1 || true
  return $rc
}

# --max-turns for one run kind: config ceiling, tightened to the measured
# 90th percentile + 25% once enough good runs are logged (never raised).
usage_turns() { python3 scripts/usage.py turns "$1" 2>/dev/null || echo "${2:-40}"; }
