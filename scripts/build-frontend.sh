#!/bin/bash
# Run from the BIND checkout to build the web UI into src/static/dist.
# The Docker builds do this themselves; this script is for local development.
set -e
if ! command -v npm >/dev/null || ! node -e '
    const [major, minor] = process.versions.node.split(".").map(Number);
    process.exit(((major === 22 && minor >= 12) || major === 24 || major === 26) ? 0 : 1);
' 2>/dev/null; then
    echo "Install Node.js 22.12+ (22.x), 24.x or 26.x and npm to build the BIND web UI." >&2
    exit 1
fi
cd frontend
npm ci
npm run build
