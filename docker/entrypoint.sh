#!/bin/bash
# Single-container supervisor: run the daemon and gunicorn together. If either
# exits, stop the other and exit non-zero so Docker's restart policy recycles
# the pair (DEP-6). The scrape interval comes from SCRAPE_INTERVAL (env/config),
# not a hardcoded flag (ARCH-6). tini is PID 1 and forwards signals to this
# script; the trap re-forwards them to both children for a graceful drain.

stopping=false
trap 'stopping=true' TERM INT

python -m src.bind daemon &
daemon_pid=$!

gunicorn --workers 2 --bind 0.0.0.0:5050 --timeout 30 src.rss_server:app &
gunicorn_pid=$!

# A shutdown signal must also wake wait. Install forwarding once both PIDs
# exist and handle signals received during startup.
trap 'stopping=true; kill -TERM "$daemon_pid" "$gunicorn_pid" 2>/dev/null || true' TERM INT
status=0
if [[ $stopping == false ]]; then
    wait -n "$daemon_pid" "$gunicorn_pid"
    status=$?
fi

kill -TERM "$daemon_pid" "$gunicorn_pid" 2>/dev/null || true
wait 2>/dev/null || true
if [[ $stopping == true ]]; then exit 0; fi
# Both processes are long-lived. Even a clean, unrequested exit is a failure.
if [[ $status == 0 ]]; then exit 1; fi
exit "$status"
