# BIND Roadmap

> **Status, December 2026: BIND is pivoting to a Docker-first project.** This page is the plan. Phases 1 and 2 and the first platform packages are on `main` and in the `latest` image; the 3.0.0 release candidates are available separately through `3.0.0-rc.3`. The first stable Docker-first release is still pending. Decision record: D-006 in `.raiden/state/DECISIONS.md`.

## Direction

BIND is developed and released as a Docker image. The pitch is short: pull the image, attach storage with whatever tooling your platform has, and it runs.

- **One foundational image** is the product. It is built once, for the common processor types, and published under one name.
- **Platform packages** sit on top of it for the NAS operating systems people actually run. A package is the small set of files a platform needs to offer BIND as an app (a template, an app definition or a Compose file) plus an install guide with that platform's defaults.
- **The native install tree is retired.** The Proxmox LXC installer, the generic Linux installers, the update script and the systemd units were removed in December 2026 (phase 1). v2.2.0 is the last release that carries them.

### Why one image and not one image per platform

What differs between NAS platforms is mostly how an app is described to the platform and which defaults it starts with (storage paths, user and group IDs), not what is inside the image. Keeping the differences in packaging means one codebase, one build and one thing to test. If a platform ever needs different image contents, it gets a tagged variant built from the same Dockerfile with a build argument. No such case is known yet.

## Support policy

| Tier | What it covers | What it means |
| --- | --- | --- |
| Supported | NAS operating systems with a platform package below | Install guide, platform defaults, issues accepted |
| Works, unsupported | Anything else that runs Docker, including hypervisors such as Proxmox, desktops and plain Linux servers | The generic image and Compose file should work; no platform-specific help |
| Retired | Native installs (LXC installer, shell installers, systemd units, manual Python setup) | No fixes; removed in phase 1 |

## Phases

Each phase is one or more loops in `.raiden/state/OPEN_LOOPS.md` (IDs in brackets).

### Phase 0: plan and records [P0] (done, December 2026)

- Record the decision (D-006), this roadmap and the loops.
- README: pivot banner, Docker-only install instructions, native instructions removed.

### Phase 1: retire the native install tree [P1] (done, December 2026)

- Remove `scripts/install-proxmox-lxc.sh`, `scripts/install.sh`, `scripts/install-interactive.sh`, `scripts/update.sh`, `scripts/cleanup-proxmox-host.sh` and `deployment/*.service`.
- Remove the `/opt/bind` special cases in `src/config_manager.py` and `src/security.py`, the systemd restart path in the settings code, and their tests. This also resolves audit finding F-M2 (the `/opt/bind/config.env` trap) by deleting the code it lives in.
- Rewrite the docs that assume a native install: `docs/TROUBLESHOOTING.md`, `docs/CLEANUP_GUIDE.md`, `docs/FAQ.md`, `docs/ARCHITECTURE.md`, `docs/CONFIGURATION.md`, `docs/USAGE.md`.
- Write a short migration note: how to carry an existing `data/` folder (database, credentials, settings) into the container's data volume.

### Phase 2: the foundational image [P2]

Where it started (the image built from `main` on 2026-12-14, measured): one processor type (amd64), 698 MB, a fixed user 1001, two writable folders (`/app/data`, `/app/logs`), health check wired, both processes supervised under `tini`.

Status (December 2026): the user-ID, storage, size, metadata and `TZ` items below are done, and `docker/smoke-test.sh` checks them against a built image. Phase 3 added arm64 publishing and CI smoke tests. Real ARM hardware testing is still open. The two Dockerfiles were folded into one on 2026-12-15 (D-007), and the Settings page now shows container-set settings as locked.

Target:

- **Processor types:** amd64 and arm64 under one image name, so ARM-based NAS models work. 32-bit ARM is out of scope unless every dependency ships wheels for it.
- **User and group IDs:** honour `PUID` and `PGID` (start as root, fix ownership of the data folder, drop privileges), and also run correctly when the platform sets the user itself (`--user`, Compose `user:`). This removes the "make the folder writable by user 1001" step.
- **Storage:** one data mount is all a user must provide. File logs live under `/app/data/logs`. The daemon also writes to standard output.
- **Size and contents:** build compiled dependencies in a build stage and leave compilers out of the final image.
- **One Dockerfile (done, D-007):** the two Dockerfiles are folded into one, so the image people pull is the image the Compose file runs.
- **A ready-to-use `compose.yaml`** that pulls the published image, next to the existing build-from-source one.
- **Metadata:** standard OCI labels (source, version, licence), a documented port and volume list, and `TZ` support.
- **Tests:** a container smoke test in CI (start, wait for healthy, check `/health`, check that data survives a restart, check both user-ID modes).

### Phase 3: release channels [P3] (workflow in place, stable release pending)

Until this phase, `latest` was rebuilt on every push to `main`, so a NAS that auto-updates would pull unreleased work. The publish workflow now follows the list below, and pushes nothing unless the tests pass, the amd64 image passes the smoke test and the arm64 image starts and reports healthy.

- `latest` and `X.Y.Z` / `X.Y`: tagged releases only.
- `edge`: the current `main`.
- Test tags (`test-<name>`): a manual run of the publish workflow from any branch, for trying a change on a real NAS before it merges.
- A mirror on GitHub Container Registry, so users aren't bound to Docker Hub pull limits: built in, switched off until the repository variable `PUBLISH_GHCR` is set to `true`.

### Phase 4: platform packages [P4]

One platform at a time, each in its own `platforms/<name>/` folder with its package files and guide.

| Platform | Package form | Status | Notes and research to do |
| --- | --- | --- | --- |
| Unraid | Community Applications XML template | Untested on this platform; the trial on real hardware is next | `platforms/unraid/` has the template (Unraid's usual IDs 99/100 through `PUID`/`PGID`, appdata path default) and a first-draft icon. |
| TrueNAS Community Edition | Custom app (Compose-style YAML) first, app catalog entry later | Untested on this platform | `platforms/truenas-ce/`. A catalog entry needs a fixed version tag first. |
| OpenMediaVault | Compose file for the Compose plugin | Untested on this platform | `platforms/openmediavault/`. |
| Synology DSM | Container Manager project (Compose) | Untested on this platform | `platforms/synology-dsm/`. ARM models need the arm64 image. |
| MOS | MOS Hub template | Untested on this platform | `platforms/mos/`. The template format is not confirmed on MOS, which is young and still changing. |
| CasaOS/ZimaOS, QNAP Container Station, UGREEN UGOS Pro | Compose file (with an `x-casaos` block for CasaOS/ZimaOS) | Untested on this platform | `platforms/casaos/`, `platforms/qnap/`, `platforms/ugreen/`. Other candidates (umbrelOS, TerraMaster, ASUSTOR) are in `platforms/NEXT.md`. |

A package here is separate from a listing in a platform's app store. What each store needs first (a fixed version tag, arm64, a repository of its own, a test on real hardware) is summarised in `platforms/NEXT.md`; every submission is the owner's step.

**Untested on this platform** means built from the platform's documentation and not yet run on that platform. Since 2026-12-15 every package has also been started locally under its platform's usual user IDs and folder ownership ("checked locally" in `platforms/README.md`), which is not the same thing. Such a package says so at the top of its guide and stays that way until someone confirms it on real hardware.

### Phase 5: hand-off to a download client [P5] (later, not designed)

Today BIND serves an RSS feed and the torrent client polls it. A later step is to hand releases to a client directly. Scope, clients and safety rules are undecided. Download management itself stays the client's job.

## Versioning

Removing the native install is a breaking change for anyone who used it, so the first Docker-first release is proposed as **3.0.0**. Phases 1 to 3 land before it; platform packages can follow in 3.x releases.

## Old releases

v1.0 through v2.2.0 are the native-install era. Whether to withdraw them from the GitHub Releases page and Docker Hub, or keep them marked as legacy, is an open decision for the owner. Git history keeps them either way.

## Open questions

1. Withdraw or keep the old releases (see above).
2. Which untested platform packages to validate after Unraid.
3. Whether to mirror the image to GitHub Container Registry.
4. Frontend tests (F6) are still deferred; a container smoke test does not replace them.

## Design principles

1. **No feature creep.** Reject features that add complexity.
2. **Delegate to the client.** Let torrent clients handle filtering and download management.
3. **One image.** Platform differences live in packaging, not in forks of the code.
4. **Stability over features.** Don't fix what isn't broken.

## Rejected ideas

- **Keyword filtering:** use the torrent client's RSS filters.
- **RSS pagination:** 100 items is sufficient.
- **Multi-source support:** BIND is focused on one source.
- **Download management:** the torrent client's job.

## History

- **v1.0 to v1.2:** Proxmox LXC installer, stability work, long-term-support cleanup.
- **v1.3 to v1.7:** authentication, SQLite storage with full-text search, settings page, Docker Hub publishing.
- **v2.0 to v2.2 (June 2026):** metrics dashboard, domain resilience probe, coverage reporting. v2.2.0 is the last native-install release.
- **December 2026:** repository-wide security review, maintenance audit, then the Docker-first decision (D-006).

Release notes: `docs/RELEASES.md` and `CHANGELOG.md`.
