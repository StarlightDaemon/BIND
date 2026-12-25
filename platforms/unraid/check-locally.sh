#!/bin/bash
# Local check of platforms/unraid/bind.xml without an Unraid server.
#
#   platforms/unraid/check-locally.sh IMAGE WORKDIR HOSTPORT
#
# Reads the template and builds the `docker run` command the way Unraid's
# Docker manager does (bridge network, TZ, HOST_* variables, every Variable
# Config as -e NAME='value' even when blank, ports as -p, paths as
# -v host:container:mode). Test-only changes: the given local image, the port
# bound to 127.0.0.1, the data path replaced by a folder under WORKDIR made to
# look like a fresh Unraid appdata folder (owner 99:100), and
# SCRAPING_ENABLED=false so the app contacts nothing outside.
# Needs a running Docker daemon and python3. Everything it creates is named
# with the prefix in $PREFIX (default bind-unraid-check) and removed on exit.
# With a rootless daemon the host folder cannot be chowned from the host, so a
# helper container made from IMAGE does it.
set -euo pipefail
image=${1:?usage: check-locally.sh IMAGE WORKDIR HOSTPORT}
work=${2:?}; hostport=${3:?}
prefix=${PREFIX:-bind-unraid-check}
here=$(cd "$(dirname "$0")" && pwd)
xml=$here/bind.xml
mkdir -p -- "$work"
# Never clear the caller's appdata or reuse an existing container by name.
work=$(cd -- "$work" && pwd -P)
scratch=$(mktemp -d "$work/bind-check.XXXXXXXX")
name=$prefix-${scratch##*.}-bind
data=$scratch/appdata
container=''
step() { printf '\n== %s\n' "$*"; }
ok() { printf '   ok: %s\n' "$*"; }
bad() { printf '   FAILED: %s\n' "$*"; failures=$((failures + 1)); }
failures=0

helper() { docker run --pull=never --network none --rm --user 0:0 -v "$data:/d" --entrypoint sh "$image" -c "$1"; }
remove_container() {
    if [[ -n $container ]]; then
        docker rm -f "$container" >/dev/null || return 1
        container=''
    fi
}

cleanup() {
    remove_container || return 1
    if [[ -d $data && ! -L $data ]] && ! rmdir "$data" 2>/dev/null; then
        helper 'find /d -mindepth 1 -delete' || return 1
        rmdir "$data"
    fi
    rm -f "$scratch/args"
    rmdir "$scratch"
}
trap cleanup EXIT

# Emits the docker run arguments, one per line, from the template.
build_args() { # $1 = overrides as NAME=value lines (for variables)
    python3 -I - "$xml" "$hostport" "$data" "$name" "$1" <<'PY'
import shlex, sys, xml.etree.ElementTree as ET
xml, hostport, data, name, over = sys.argv[1:6]
o = dict(l.split("=", 1) for l in over.splitlines() if "=" in l)
r = ET.parse(xml).getroot()
out = ["--name=" + name, "--net=" + (r.findtext("Network") or "bridge")]
if (r.findtext("Privileged") or "false") == "true": out.append("--privileged=true")
out += ["-e", "TZ=Etc/UTC", "-e", "HOST_OS=Unraid", "-e", "HOST_HOSTNAME=check", "-e", "HOST_CONTAINERNAME=" + name]
ports, paths = [], []
for c in r.findall("Config"):
    t, tgt, val = c.get("Type"), c.get("Target"), (c.text or "")
    if t == "Variable":
        out += ["-e", f"{tgt}={o.get(tgt, val)}"]
    elif t == "Port":
        ports += ["-p", f"127.0.0.1:{hostport}:{tgt}/{c.get('Mode') or 'tcp'}"]
    elif t == "Path":
        paths += ["-v", f"{data}:{tgt}:{c.get('Mode') or 'rw'}"]
out += ["-e", "SCRAPING_ENABLED=false"] + ports + paths
# Extra Parameters go on the command line as written, before the image name.
out += shlex.split(r.findtext("ExtraParams") or "")
print("\n".join(out))
PY
}

run_it() {
    # Capture the ID before starting so a port conflict can also be cleaned up.
    build_args "${1:-}" > "$scratch/args" || return 1
    mapfile -t args < "$scratch/args"
    container=$(docker create --pull=never "${args[@]}" "$image") || return 1
    docker start "$container" >/dev/null || return 1
    for _ in $(seq 1 90); do
        s=$(docker inspect --format '{{.State.Status}}/{{.State.Health.Status}}' "$name")
        [[ $s == running/healthy ]] && return 0
        [[ $s == exited/* ]] && { docker logs "$name" 2>&1 | tail -5; return 1; }
        sleep 1
    done
    return 1
}

fresh() { # fresh Unraid-style appdata folder: empty, 99:100, mode 0777
    mkdir "$data"; chmod 777 "$data"
    helper 'chown 99:100 /d'
}

step "command built from the template"
build_args "" > "$scratch/args"
mapfile -t args < "$scratch/args"
printf '   docker run -d'; printf ' %q' "${args[@]}"; printf ' %q\n' "$image"

step "fresh folder owned by 99:100"
fresh
run_it
ok "healthy"
curl -fsS "http://127.0.0.1:$hostport/health" >/dev/null && ok "/health answers on the published port" || bad "/health"
stop_timeout=$(docker inspect --format '{{.Config.StopTimeout}}' "$name")
[[ $stop_timeout == 120 ]] && ok "stop time from Extra Parameters is 120 seconds" || bad "stop time: $stop_timeout"
restart=$(docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$name")
[[ $restart == unless-stopped ]] && ok "Docker restarts the container after a failure" || bad "restart policy: $restart"
# tini (process 1) stays root by design; the check's own sh and cat are skipped.
users=$(docker exec "$name" sh -c 'for p in /proc/[0-9]*; do awk "/^Name:/{n=\$2} /^Uid:/{print n, \$2}" $p/status; done' \
    | awk '$1!="tini" && $1!="sh" && $1!="cat" {print $2}' | sort -u | tr '\n' ' ')
[[ $users == "99 " ]] && ok "app processes (python, gunicorn, entrypoint) run as 99 (tini, process 1, stays root)" || bad "process users: $users"
bad_files=$(helper 'find /d ! -user 99 -o ! -group 100' | head -3)
[[ -z $bad_files && -n $(ls -A "$data") ]] && ok "files in the data folder are 99:100" || bad "ownership: $bad_files"
docker logs "$name" 2>&1 | tail -15 | sed 's/^/   log: /'
# Blank variables must not lock anything: the app lists which settings the
# container pins (besides the image's own BIND_DB_PATH, only the test-only SCRAPING_ENABLED), and the daemon
# starts with its default interval.
pinned=$(docker exec "$name" python -c 'from src.config_manager import LiveConfig; print(" ".join(LiveConfig().pinned_keys()))')
[[ $pinned == "BIND_DB_PATH SCRAPING_ENABLED" ]] && ok "only the image's own BIND_DB_PATH and the test-only SCRAPING_ENABLED are pinned" || bad "pinned settings: $pinned"
admin=$(docker exec "$name" python -c 'from src.config_manager import LiveConfig; c=LiveConfig(); print(repr(c.get_admin("BIND_ALLOWED_IPS")), repr(c.get_admin("BIND_TRUSTED_PROXIES")))')
[[ $admin == "'' ''" ]] && ok "blank allowed IPs / trusted proxies read as unset (built-in defaults apply)" || bad "admin values: $admin"
code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$hostport/")
[[ $code == 200 || $code == 302 ]] && ok "web page reachable from the host's private address (HTTP $code)" || bad "web page answered HTTP $code"
# Read the full stream so an early grep exit cannot trip pipefail in docker logs.
docker logs "$name" 2>&1 | grep -F 'Interval: 60m' >/dev/null && ok "log shows the default scrape interval (60m)" || bad "default interval not in log"
key_before=$(helper 'find /d -name "*secret*" -exec md5sum {} +' 2>/dev/null || true)
[[ -n $key_before ]] && ok "secret key file generated" || bad "no secret key file found"

step "remove and add again keeps data and key"
remove_container
run_it
ok "healthy again"
key_after=$(helper 'find /d -name "*secret*" -exec md5sum {} +' 2>/dev/null || true)
[[ $key_before == "$key_after" ]] && ok "secret key file unchanged" || bad "secret key changed"

step "PUID/PGID changed to 1234:5678"
remove_container
run_it $'PUID=1234\nPGID=5678'
ok "healthy"
[[ $(helper 'stat -c %u:%g /d') == 1234:5678 && -z $(helper 'find /d ! -user 1234 -o ! -group 5678') ]] \
    && ok "folder re-owned" || bad "folder not re-owned"

step "data folder owned by root"
remove_container
helper 'chown -R 0:0 /d; chmod 755 /d'
run_it
ok "healthy"
[[ $(helper 'stat -c %u:%g /d') == 99:100 ]] && ok "folder given back to 99:100" || bad "owner not fixed"

step "result"
((failures == 0)) && echo "   all checks passed" || { echo "   $failures check(s) failed"; exit 1; }
