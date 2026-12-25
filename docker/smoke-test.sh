#!/bin/bash
# Smoke test for the published image (docker/Dockerfile.single).
#
#   docker build -f docker/Dockerfile.single -t bind:local-test .
#   docker/smoke-test.sh bind:local-test
#
# Starts throwaway containers with scraping switched off, so nothing outside
# this machine is contacted, and publishes no ports. Everything it creates is
# named bind-smoke-<pid>-* and removed on exit.
set -euo pipefail

image=${1:?usage: docker/smoke-test.sh IMAGE}
prefix="bind-smoke-$$"
containers=()
volumes=()

cleanup() {
    set +e
    ((${#containers[@]})) && docker rm -f "${containers[@]}" >/dev/null 2>&1
    ((${#volumes[@]})) && docker volume rm -f "${volumes[@]}" >/dev/null 2>&1
    return 0
}
trap cleanup EXIT

step() { printf '\n== %s\n' "$*"; }
ok() { printf '   ok: %s\n' "$*"; }
die() {
    printf '   FAILED: %s\n' "$*" >&2
    exit 1
}

# new_volume NAME [OWNER]: creates a volume and leaves its name in $vol. With
# OWNER, the volume is handed to that user. The marker file matters: Docker
# resets an empty volume to the image folder's owner each time it is mounted.
new_volume() {
    vol="$prefix-$1"
    docker volume create "$vol" >/dev/null
    volumes+=("$vol")
    if [[ -n ${2:-} ]]; then
        docker run --rm --user 0:0 -v "$vol:/app/data" --entrypoint sh "$image" \
            -c "touch /app/data/.smoke && chown -R $2 /app/data"
    fi
}

# start NAME VOLUME [docker run options...]
start() {
    local name="$prefix-$1" volume=$2
    shift 2
    docker run -d --name "$name" -e SCRAPING_ENABLED=false -v "$volume:/app/data" "$@" "$image" >/dev/null
    containers+=("$name")
}

wait_healthy() {
    local name="$prefix-$1" state
    for _ in $(seq 1 90); do
        state=$(docker inspect --format '{{.State.Status}}/{{.State.Health.Status}}' "$name")
        case $state in
            running/healthy) return 0 ;;
            exited/* | dead/*)
                docker logs "$name" 2>&1 | tail -20 >&2
                die "$name exited before becoming healthy"
                ;;
        esac
        sleep 1
    done
    docker logs "$name" 2>&1 | tail -20 >&2
    die "$name did not become healthy in 90 s (last state: $state)"
}

in_container() {
    local name="$prefix-$1"
    shift
    docker exec "$name" "$@"
}

health() {
    in_container "$1" python -c \
        "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:5050/health', timeout=5).read().decode())"
}

# User IDs of the daemon and the web server processes, for example "1001".
process_uids() {
    in_container "$1" python -c "
import glob, os
uids = set()
for p in glob.glob('/proc/[0-9]*'):
    if p == '/proc/%d' % os.getpid():
        continue  # this checker's own command line contains the names below
    try:
        cmd = open(p + '/cmdline', 'rb').read()
        if b'src.bind' in cmd or b'gunicorn' in cmd:
            uids.add(open(p + '/status').read().split('Uid:')[1].split()[0])
    except OSError:
        pass
print(' '.join(sorted(uids)))"
}

expect() { # expect DESCRIPTION ACTUAL EXPECTED
    [[ $2 == "$3" ]] || die "$1: expected '$3', got '$2'"
    ok "$1: $2"
}

step "1. default start: fresh volume, no settings"
new_volume a
vol_a=$vol
start default "$vol_a"
wait_healthy default
[[ $(health default) == *'"status":"ok"'* ]] || die "/health did not report ok: $(health default)"
ok "/health reports ok"
# Drain the log stream even after a match. With pipefail, grep -q can
# close the pipe early and make a successful match look like a Docker error.
log_contains() {
    docker logs "$1" 2>&1 | grep -F -- "$2" >/dev/null
}

log_contains "$prefix-default" "no administrator account yet" \
    || die "no first-run notice in the log"
ok "the log says that no administrator account exists yet"
# The newest setup code in a container's log, or nothing.
setup_code() {
    docker logs "$prefix-$1" 2>&1 | sed -n 's/^BIND: *Setup code: //p' | tail -1
}
code_before=$(setup_code default)
[[ $code_before =~ ^[0-9A-Z]{4}-[0-9A-Z]{4}-[0-9A-Z]{4}$ ]] || die "no setup code in the log"
ok "the log shows a setup code"
in_container default grep -rqF "$code_before" /app/data && die "the setup code was written to the data folder"
ok "the setup code is not in the data folder"
expect "processes run as" "$(process_uids default)" "1001"
expect "database owner" "$(in_container default stat -c '%u:%g' /app/data/bind.db)" "1001:1001"
in_container default test -f /app/data/logs/bind.log || die "no log file in /app/data/logs"
ok "logs are written inside the data folder"

step "2. data survives a restart; a stop is clean"
key_before=$(in_container default sha256sum /app/data/.secret_key)
docker restart -t 20 "$prefix-default" >/dev/null
wait_healthy default
expect "session key unchanged" "$(in_container default sha256sum /app/data/.secret_key)" "$key_before"
code_after=$(setup_code default)
[[ -n $code_after && $code_after != "$code_before" ]] || die "the restart did not print a new setup code"
ok "the restart printed a new setup code"
docker stop -t 20 "$prefix-default" >/dev/null
expect "exit code after stop" "$(docker inspect --format '{{.State.ExitCode}}' "$prefix-default")" "0"

step "3. PUID/PGID on the same volume (owner changes from 1001 to 99:100), with TZ"
start puid "$vol_a" -e PUID=99 -e PGID=100 -e UMASK=022 -e TZ=America/Chicago
wait_healthy puid
expect "processes run as" "$(process_uids puid)" "99"
expect "database owner" "$(in_container puid stat -c '%u:%g' /app/data/bind.db)" "99:100"
expect "session key unchanged" "$(in_container puid sha256sum /app/data/.secret_key)" "$key_before"
tz=$(in_container puid date +%Z)
[[ $tz == CST || $tz == CDT ]] || die "TZ not applied (date says $tz)"
ok "TZ applied: $tz"
docker rm -f "$prefix-puid" >/dev/null

step "4. platform-chosen user (--user) and blank variables"
new_volume b 12345:12345
vol_b=$vol
start user "$vol_b" --user 12345:12345 \
    -e PUID= -e PGID= -e SCRAPE_INTERVAL= -e FLASK_SECRET_KEY= -e BIND_PROXY_COOLDOWN= -e BASE_URL=
wait_healthy user
expect "processes run as" "$(process_uids user)" "12345"
expect "database owner" "$(in_container user stat -c '%u:%g' /app/data/bind.db)" "12345:12345"
docker rm -f "$prefix-user" >/dev/null

step "5. --user without write access fails with a clear message"
new_volume c 1001:1001
vol_c=$vol
start denied "$vol_c" --user 12345:12345
for _ in $(seq 1 20); do
    [[ $(docker inspect --format '{{.State.Status}}' "$prefix-denied") == exited ]] && break
    sleep 1
done
expect "container state" "$(docker inspect --format '{{.State.Status}}' "$prefix-denied")" "exited"
[[ $(docker inspect --format '{{.State.ExitCode}}' "$prefix-denied") != 0 ]] || die "exit code was 0"
log_contains "$prefix-denied" "not writable by user 12345:12345" \
    || die "no 'not writable' message in the log"
ok "refused to start and said why"

step "6. locked down as app catalogs do it: --user, no capabilities, no new privileges"
new_volume d 568:568
vol_d=$vol
start locked "$vol_d" --user 568:568 --cap-drop ALL --security-opt no-new-privileges
wait_healthy locked
expect "processes run as" "$(process_uids locked)" "568"
[[ $(health locked) == *'"status":"ok"'* ]] || die "/health did not report ok: $(health locked)"
ok "/health reports ok"
docker rm -f "$prefix-locked" >/dev/null

step "7. user IDs with leading zeros are read as decimal numbers"
start zeros "$vol_a" -e PUID=0099 -e PGID=0100
wait_healthy zeros
expect "processes run as" "$(process_uids zeros)" "99"
docker rm -f "$prefix-zeros" >/dev/null
out=$(docker run --rm -e PUID=00 -e PGID=00 "$image" id -u 2>/dev/null)
expect "PUID=00 is root, as PUID=0 is, and does not loop" "$out" "0"

step "8. a root-owned entry inside a correctly owned folder is repaired"
new_volume e 1001:1001
vol_e=$vol
docker run --rm --user 0:0 -v "$vol_e:/app/data" --entrypoint sh "$image" \
    -c "mkdir -p /app/data/logs && chown 0:0 /app/data/logs && chmod 755 /app/data/logs"
start inner "$vol_e"
wait_healthy inner
expect "logs folder owner" "$(docker exec "$prefix-inner" stat -c '%u:%g' /app/data/logs)" "1001:1001"
docker rm -f "$prefix-inner" >/dev/null

step "9. a command replaces the normal start"
out=$(docker run --rm -v "$vol_a:/app/data" "$image" id -u)
expect "one-off command runs as" "$out" "1001"

step "10. a volume mounted at the old path /opt/bind/data is reported, not ignored"
new_volume f
vol_f=$vol
start oldpath "$vol_f" -v "$vol_a:/opt/bind/data:ro"
wait_healthy oldpath
log_contains "$prefix-oldpath" "data seems to be mounted at /opt/bind/data" \
    || die "no old-path warning in the log"
ok "the log warns about /opt/bind/data"
expect "warnings in one start" "$(docker logs "$prefix-oldpath" 2>&1 | grep -c 'seems to be mounted at')" "1"
if log_contains "$prefix-default" "seems to be mounted at"; then
    die "the old-path warning appeared in a normal start"
fi
ok "a normal start prints no such warning"
docker rm -f "$prefix-oldpath" >/dev/null

step "11. the admin command, run as docker exec runs it (root)"
new_volume g
start admin "$vol"
wait_healthy admin
if out=$(in_container admin python -m src.admin unlock 2>&1); then
    die "unlock without an account succeeded: $out"
fi
[[ $out == *"No administrator account exists yet"* ]] || die "unexpected message: $out"
ok "without an account it refuses and says why"
# Create the account through the web API, from inside the container.
api() { # api PASSWORD SETUP_OR_LOGIN [SETUP_CODE]: prints the HTTP status
    docker exec -i "$prefix-admin" python - "$1" "$2" "${3:-}" <<'PY'
import http.cookiejar, json, sys, urllib.error, urllib.request
password, action, code = sys.argv[1:]
opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
)
base = "http://127.0.0.1:5050"
token = json.load(opener.open(base + "/api/csrf-token", timeout=5))["csrf_token"]
body = {"username": "smokeadmin", "password": password}
if action == "setup":
    body["confirm_password"] = password
    body["setup_code"] = code
request = urllib.request.Request(
    base + "/api/" + action,
    data=json.dumps(body).encode(),
    headers={"Content-Type": "application/json", "X-CSRF-Token": token},
)
try:
    print(opener.open(request, timeout=10).status)
except urllib.error.HTTPError as exc:
    print(exc.code)
PY
}
expect "setup without the code" "$(api smoke-test-passphrase-41 setup)" "403"
expect "setup with a wrong code" "$(api smoke-test-passphrase-41 setup 0000-0000-0000)" "403"
first_code=$(setup_code admin)
docker restart -t 20 "$prefix-admin" >/dev/null
wait_healthy admin
expect "setup with the code from before the restart" "$(api smoke-test-passphrase-41 setup "$first_code")" "403"
last_code=$(setup_code admin)
expect "account created with the code from the log" "$(api smoke-test-passphrase-41 setup "$last_code")" "200"
docker restart -t 20 "$prefix-admin" >/dev/null
wait_healthy admin
expect "newest setup code after a start with an account" "$(setup_code admin)" "$last_code"
# The command, not the app, must create these files now.
in_container admin rm -f /app/data/logs/security.log /app/data/credentials.json.lock
out=$(in_container admin python -m src.admin unlock) || die "unlock failed: $out"
[[ $out == *"lockouts were cleared"* ]] || die "unexpected message: $out"
ok "unlock with an account succeeds"
for file in credentials.json credentials.json.lock logs/security.log; do
    expect "owner of $file after the command" \
        "$(in_container admin stat -c '%u:%g' "/app/data/$file")" "1001:1001"
done
expect "mode of credentials.json" "$(in_container admin stat -c '%a' /app/data/credentials.json)" "600"
in_container admin grep -q " ADMIN_UNLOCK smokeadmin local" /app/data/logs/security.log \
    || die "no ADMIN_UNLOCK line in the security log"
ok "the security log has the ADMIN_UNLOCK line"
out=$(in_container admin python -m src.admin reset-password --generate) || die "reset-password failed"
new_password=$(sed -n 's/^New password for smokeadmin: //p' <<<"$out")
[[ ${#new_password} == 20 ]] || die "no generated password in the output"
expect "sign-in with the generated password" "$(api "$new_password" login)" "200"
expect "sign-in with the old password" "$(api smoke-test-passphrase-41 login)" "401"
in_container admin grep -q "$new_password" /app/data/logs/security.log \
    && die "the generated password is in the security log"
ok "the generated password is not in the security log"
docker rm -f "$prefix-admin" >/dev/null

step "12. an unusable log file in a correctly owned logs folder stops the start with a clear message"
# Each case builds its own scratch volume: the folders belong to 1001, one entry
# under logs does not work. Nothing on the host is touched.
for spec in bind:file security:file bind:dir security:dir bind:link; do
    log=${spec%:*}.log
    kind=${spec#*:}
    label="badlog-${spec%:*}-$kind"
    new_volume "$label" 1001:1001
    vol_bad=$vol
    docker run --rm --user 0:0 -v "$vol_bad:/app/data" --entrypoint sh "$image" -ec '
        mkdir -p /app/data/logs
        chown 1001:1001 /app/data/logs
        if [ "$2" = link ]; then
            ln -s /dev/null "/app/data/logs/$1"
            exit 0
        fi
        if [ "$2" = dir ]; then mkdir "/app/data/logs/$1"; else : >"/app/data/logs/$1"; fi
        chown 0:0 "/app/data/logs/$1"
        chmod 600 "/app/data/logs/$1"' sh "$log" "$kind"
    start "$label" "$vol_bad"
    for _ in $(seq 1 20); do
        [[ $(docker inspect --format '{{.State.Status}}' "$prefix-$label") == exited ]] && break
        sleep 1
    done
    expect "$label: container state" "$(docker inspect --format '{{.State.Status}}' "$prefix-$label")" "exited"
    [[ $(docker inspect --format '{{.State.ExitCode}}' "$prefix-$label") != 0 ]] || die "$label: exit code was 0"
    docker logs "$prefix-$label" 2>&1 | grep -E "^BIND: .*/app/data/logs/${log//./\\.}" >/dev/null \
        || die "$label: no BIND message naming logs/$log"
    if log_contains "$prefix-$label" "Traceback"; then
        die "$label: the app was started and crashed instead of being refused"
    fi
    expected="0:0 600"
    if [[ $kind == link ]]; then expected="0:0 777"; fi
    expect "$label: entry left as it was" \
        "$(docker run --rm --user 0:0 -v "$vol_bad:/app/data" --entrypoint stat "$image" -c '%u:%g %a' "/app/data/logs/$log")" \
        "$expected"
    docker rm -f "$prefix-$label" >/dev/null
done

# A directory may be writable without allowing access to any of its files.
new_volume nosearch 1001:1001
logdir="/app/data/custom logs"
docker run --rm --user 1001:1001 -v "$vol:/app/data" --entrypoint sh "$image" -ec '
    mkdir "$1" && touch "$1/security.log" && chmod 600 "$1"' sh "$logdir"
rc=0
out=$(docker run --rm --user 1001:1001 -v "$vol:/app/data" -e BIND_LOG_DIR="$logdir" \
    -e SCRAPING_ENABLED=false "$image" true 2>&1) || rc=$?
expect "inaccessible custom log folder refused" "$rc" "1"
[[ $out == *"$logdir"* ]] || die "the message did not name the custom log folder"

step "13. the container stays healthy when only one other address may use BIND"
new_volume allowlist
start allowlist "$vol" -e BIND_ALLOWED_IPS=192.0.2.10/32
wait_healthy allowlist
ok "healthy"
status=$(in_container allowlist python -c "
import urllib.error, urllib.request
try:
    print(urllib.request.urlopen('http://127.0.0.1:5050/feed.xml', timeout=5).status)
except urllib.error.HTTPError as exc:
    print(exc.code)")
expect "the feed is still refused to unlisted addresses" "$status" "403"

printf '\nAll smoke tests passed for %s\n' "$image"
