# Sourced by the run scripts (not run directly), right after the venv is
# activated and BEFORE the self-test and the calendar gate.
#
#   self_update_first "$@"
#
# 1. Pulls verified code through scripts/self_update.sh (output kept in
#    out/self_update.log; the run script copies it into its own log).
# 2. Exit 10 means the code changed: the run script is started again with
#    exec, so this run uses the NEW run script as well as the new Python
#    (bash reads a script as it goes). exec keeps the PID, so the run lock
#    (data/.run.lock) taken for this PID stays ours.
# 3. MS_SELF_UPDATED stops a restart loop and makes a nested run (the weekly
#    catch-up inside run_daily.sh) skip the update its parent already did.
# 4. The lock is released when the run exits, however it exits.
self_update_first() {
  if [ -z "${MS_SELF_UPDATED:-}" ]; then
    export MS_SELF_UPDATED=1
    mkdir -p out data
    bash scripts/self_update.sh --run-pid "$$" >out/self_update.log 2>&1
    if [ $? -eq 10 ]; then
      exec bash "$(pwd)/scripts/$(basename "$0")" "$@"
    fi
  fi
  trap '[ "$(head -n1 data/.run.lock 2>/dev/null)" = "$$" ] && rm -f data/.run.lock' EXIT
}
