# BIND scripts

## `build-frontend.sh`

Builds the web UI (the TypeScript/Vite project in `frontend/`) into `src/static/dist`. Run it from the repository root when working from a checkout:

```bash
bash scripts/build-frontend.sh
```

It needs Node.js 22.12+ (22.x), 24.x or 26.x and npm. The Docker builds run the same build in their own stage, so you don't need this script to build or run the image.

## Where did the installers go?

The Proxmox LXC installer, the shell installers, the update script and the host cleanup script were removed in December 2026, when BIND became a Docker-first project (decision D-006). v2.2.0 is the last release that carries them. Install with Docker: see the main [README](../README.md). To move an old installation's data into a container, see [docs/MIGRATION.md](../docs/MIGRATION.md).
