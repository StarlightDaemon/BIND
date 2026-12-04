#!/bin/bash
# Run from the BIND checkout. Used by the native installers and updater.
set -e
if ! command -v npm >/dev/null || ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 24 ? 0 : 1)' 2>/dev/null; then
    echo "Install Node.js 24 LTS and npm to build the BIND web UI." >&2
    exit 1
fi
cd frontend
npm ci
npm run build
