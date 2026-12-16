#!/usr/bin/env bash
# Quick check that an image starts and reports healthy on one processor type.
# Used for the emulated arm64 build, where the full smoke test would be slow.
#
#   docker/start-check.sh IMAGE [PLATFORM] [EXPECTED_MACHINE]
#   docker/start-check.sh bind:ci-arm64 linux/arm64 aarch64
#
# Publishes no ports, contacts no outside site, and removes what it creates.
set -euo pipefail

image=${1:?usage: start-check.sh IMAGE [PLATFORM] [EXPECTED_MACHINE]}
platform=${2:-}
machine=${3:-}
name="bind-start-check-$$"

cleanup() { docker rm -f -v "$name" >/dev/null 2>&1 || true; }
trap cleanup EXIT

args=(-d --name "$name" -e SCRAPING_ENABLED=false)
[[ -n $platform ]] && args+=(--platform "$platform")
docker run "${args[@]}" "$image" >/dev/null

state=starting
for _ in $(seq 1 72); do
    state=$(docker inspect --format '{{.State.Status}}/{{.State.Health.Status}}' "$name")
    case $state in
        running/healthy) break ;;
        running/*) sleep 5 ;;
        *) break ;;
    esac
done

if [[ $state != running/healthy ]]; then
    echo "start check FAILED: container state is $state" >&2
    docker logs "$name" 2>&1 | tail -40 >&2
    exit 1
fi
echo "ok: container is healthy"

if [[ -n $machine ]]; then
    got=$(docker exec "$name" uname -m)
    [[ $got == "$machine" ]] || { echo "start check FAILED: machine is $got, expected $machine" >&2; exit 1; }
    echo "ok: machine is $got"
fi

echo "Start check passed for $image"
