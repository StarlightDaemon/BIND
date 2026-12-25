#!/bin/bash
# Entrypoint of the published image. Two jobs:
#
# 1. User and storage. Started as root (the default), hand the data folder to
#    PUID:PGID and re-run this script as that user. Started as any other user
#    (--user, Compose `user:`, or a platform that picks the user itself), skip
#    that and only check that the data folder is writable.
# 2. Supervision. Run the daemon and gunicorn together. If either exits, stop
#    the other and exit non-zero so Docker's restart policy recycles the pair
#    (DEP-6). The scrape interval comes from SCRAPE_INTERVAL (env/config), not a
#    hardcoded flag (ARCH-6). tini is PID 1 and forwards signals to this
#    script; the trap re-forwards them to both children for a graceful drain.

DATA_DIR=/app/data

fail() {
    echo "BIND: $*" >&2
    exit 1
}

if [[ -n ${UMASK:-} ]]; then
    [[ $UMASK =~ ^[0-7]{3,4}$ ]] || fail "UMASK must be an octal number such as 022 (got '$UMASK')."
    umask "$UMASK"
fi

if [[ $(id -u) == 0 ]]; then
    # An empty value counts as not set: template systems pass blank fields as NAME=.
    puid=${PUID:-1001}
    pgid=${PGID:-1001}
    [[ $puid =~ ^[0-9]{1,10}$ && $pgid =~ ^[0-9]{1,10}$ ]] \
        || fail "PUID and PGID must be numbers (got PUID='$puid' PGID='$pgid')."
    # Read as decimal, so "00" is 0 and "0099" is 99. Without this, "00" passed
    # the root test below as a string and the script re-ran itself as root forever.
    puid=$((10#$puid))
    pgid=$((10#$pgid))
    if [[ $puid == 0 ]]; then
        echo "BIND: PUID=0 requested: running as root. This is not recommended." >&2
    else
        mkdir -p "$DATA_DIR" || fail "Cannot create $DATA_DIR."
        # Change ownership only when it is wrong, so a large folder is not
        # walked on every start. Some hosts refuse it (ACL-managed shares,
        # some network mounts): that is fine as long as the folder is writable,
        # which is checked after the switch of user below.
        # The test looks at the folder and the entries directly inside it (the
        # database, the settings file, the logs folder), not at the whole tree.
        if [[ -n $(find "$DATA_DIR" -maxdepth 1 \( ! -user "$puid" -o ! -group "$pgid" \) -print -quit) ]]; then
            echo "BIND: giving $DATA_DIR to $puid:$pgid" >&2
            chown -R -h "$puid:$pgid" "$DATA_DIR" 2>/dev/null \
                || echo "BIND: could not change the owner of $DATA_DIR; continuing." >&2
        fi
        export HOME=/tmp
        exec setpriv --reuid "$puid" --regid "$pgid" --clear-groups "$0" "$@"
    fi
fi

# From here on: the user BIND runs as.
if ! mkdir -p "$DATA_DIR" 2>/dev/null || ! [[ -w $DATA_DIR ]]; then
    fail "the data folder $DATA_DIR is not writable by user $(id -u):$(id -g).
      Verify the mounted data path and its permissions. Check PUID and PGID
      or the user selected by the container platform."
fi
# Without search permission, existing files can look absent to the checks below.
[[ -x $DATA_DIR ]] || fail "the data folder $DATA_DIR requires search permission for user $(id -u):$(id -g)."
export BIND_LOG_DIR=${BIND_LOG_DIR:-$DATA_DIR/logs}
if ! mkdir -p -- "$BIND_LOG_DIR" 2>/dev/null || ! [[ -w $BIND_LOG_DIR && -x $BIND_LOG_DIR ]]; then
    fail "the log folder $BIND_LOG_DIR requires write and search permission for user $(id -u):$(id -g).
      Check the mounted path and permissions of the restored log folder."
fi
# A writable logs folder can still hold a log this user cannot write, for
# example after a restore. The daemon would then crash at every start, and
# security events would be lost without a message. Only report it: the fix is
# one file, so nothing is changed here.
logs_ok=true
for name in bind.log security.log; do
    log=$BIND_LOG_DIR/$name
    if [[ -L $log || ( -e $log && ! -f $log ) ]]; then
        echo "BIND: $log must be a regular file, not a link or directory.
      Check the restored path and preserve the original before replacing it." >&2
        logs_ok=false
    elif [[ -e $log && ! -w $log ]]; then
        echo "BIND: the log file $log is not writable by user $(id -u):$(id -g).
      Check the mounted path and the owner and permissions of this file in the restored copy." >&2
        logs_ok=false
    fi
done
[[ $logs_ok == true ]] || fail "not started because of the log files named above."
[[ -w ${HOME:-/nonexistent} ]] || export HOME=/tmp

# A command given to the container replaces the normal start, for example
# `docker run --rm IMAGE python -m src.healthcheck`.
if [[ $# -gt 0 ]]; then
    exec "$@"
fi

# Older Docker setups mounted their volume at /opt/bind/data. That mount is
# ignored now and the app would start empty, so say so. Only warns: nothing is
# moved or copied, and the start goes on. Skipped when a command replaces the
# start (above), so it prints once per container start.
if [[ -f /opt/bind/data/bind.db && ! -f $DATA_DIR/bind.db ]]; then
    echo "BIND: WARNING: your data seems to be mounted at /opt/bind/data, but this version reads $DATA_DIR." >&2
    echo "BIND: BIND will start empty and show first-run setup. Change the mount target to $DATA_DIR and recreate the container." >&2
    echo "BIND: See docs/MIGRATION.md (If an older Docker container used /opt/bind/data)." >&2
fi

# Until an administrator account exists, setup asks for a code that only this
# log shows. The module prints the code to standard error and returns its hash,
# which only the web server gets. With an account it prints and returns nothing.
unset BIND_SETUP_CODE_HASH
setup_code_hash=$(python -m src.setup_code) || fail "not started because the setup code could not be created."

stopping=false
trap 'stopping=true' TERM INT

python -m src.bind daemon &
daemon_pid=$!

BIND_SETUP_CODE_HASH=$setup_code_hash gunicorn --workers 2 --bind 0.0.0.0:5050 --timeout 30 src.rss_server:app &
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
