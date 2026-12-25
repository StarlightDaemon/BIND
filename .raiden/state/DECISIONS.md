# Decisions

## D-001

- Date: 2026-05-12
- Status: Active
- Decision: architecture audit recommendations R1–R10 are implemented; R11 (storage layer abstraction) is deferred pending operator review of the database question.
- Rationale: the flat-file model is correct for the rolling-window use case but becomes O(N) at scale if the retention cap is removed. R11 requires a decision on persistence backend before removal of the cap is safe.

## D-002

- Date: 2026-05-12 (resolved in v1.7.0)
- Status: Active
- Decision: SQLite (WAL + FTS5 trigram) replaces flat-file storage as the sole persistence backend; the 90-day retention cap and `MAX_ITEMS=100` limit are removed.
- Rationale: SQLite resolves the scalability constraint blocking removal of the retention cap (OL-2 unblocks OL-1). FTS5 trigram search replaces the O(N) `search_magnets()` scan. WAL mode handles concurrent reads (RSS server) and single writer (daemon) without locking.
- Implementation: `src/core/storage.py` (MagnetStore), `src/core/migrate.py` (one-shot migration); `cleanup_old_files()` and `MAX_ITEMS` removed from `bind.py` and `rss_server.py`.

## D-003

- Date: 2026-05-12 (shipped in v1.7.1)
- Status: Active
- Decision: settings are configurable via a browser UI at `/settings`; no file editing required for common operational parameters.
- Rationale: reduces operator friction for production deployments; centralizes configuration away from env-var-only or file-edit patterns.

## D-004

- Date: 2026-06-22
- Status: Superseded by D-007 (2026-12-15)
- Decision: defer consolidation of the two Dockerfiles into a single canonical file.
- Context: BIND maintains two Dockerfiles for two distinct deployment topologies. The root Dockerfile supports the dual-container docker-compose model, where bind-daemon and bind-rss run as separate services with CMD overridden per service. The docker/Dockerfile.single supports the single-container production model, where tini acts as PID 1 and docker/entrypoint.sh supervises both processes under a single container with HEALTHCHECK wired. The production image published to Docker Hub is always built from docker/Dockerfile.single via .github/workflows/docker-publish.yml. The root Dockerfile is used for local compose development only.
- Rationale: consolidation would require docker/entrypoint.sh to become mode-aware, conditionally launching one or both processes based on an environment variable, and docker-compose.yml to be refactored accordingly. The production artifact is already hardened via docker/Dockerfile.single and the operational risk of consolidation does not justify the work at this time. Deferred pending an operator decision on whether parity between the local compose image and the published production image is a priority.

## D-005

- Date: 2026-11-24
- Status: Active
- Decision: the two governance validator copies are reconciled to one resolved dependency tree, not retired. `.governance/validator` stays the working copy and the reference-kit copy under `docs/reference/kits/` keeps its place; both now carry the identical `package-lock.json`, produced by `npm audit fix` (no breaking changes, `package.json` untouched).
- Context: finding F-J2. Both copies are gitignored and untracked, share one manifest and identical source, and differed only in their lockfiles (68,970 vs 62,953 bytes). Re-audited 2026-11-24, both carried advisories (the working copy 1 critical, 7 high, 1 moderate; the kit copy 4 high, 3 moderate), because new advisories had been published since 2026-07.
- Result: `npm audit` on the reconciled lockfile reports 0 critical and 1 high (zod, tracked as F-J3). `npm ci` and `npm run validate` pass on the working copy (all three token files). The previous lockfiles are backed up outside the repo; the kit copy's `node_modules` was not reinstalled.
- Rationale: reconciling needs no deletion and removes the divergence, which was the actual risk. Retiring one copy would have removed a reference kit nobody asked to remove.

## D-006

- Date: 2026-12-14
- Status: Active
- Decision: BIND is a Docker-first project. The product is one foundational Docker image, released continuously, with platform packages (template, app definition or Compose file, plus a guide) for NAS operating systems: Unraid, TrueNAS Community Edition, OpenMediaVault, Synology DSM and MOS first, two or three more later. The native install tree (Proxmox LXC installer, shell installers, update script, systemd units, manual Python setup) is retired and will be removed.
- Support policy: first-line support only for operating systems that are primarily NAS systems. The image may run anywhere Docker runs, including hypervisors such as Proxmox, but those are not supported platforms.
- Rationale: the owner's research concluded that a Docker image reaches the NAS systems people run, and a host-specific installer does not. One image with per-platform packaging keeps development deviation small: one codebase, one build, one thing to test. A platform gets its own image variant only if it needs different image contents.
- Testing: only Unraid can be tested on real hardware for now. Other platform packages are built from documentation and marked preliminary until confirmed.
- Consequences: D-004 (two Dockerfiles) is to be revisited in the foundational image work. Audit finding F-M2 is resolved by removing the native code. The first Docker-first release is proposed as 3.0.0. Plan and phases: `docs/ROADMAP.md`; loops P0 to P5 in `OPEN_LOOPS.md`.

## D-007

- Date: 2026-12-15
- Status: Active
- Decision: one Dockerfile. `docker/Dockerfile.single` is the only image recipe. The repository's `docker-compose.yml` builds it from the checkout and runs one container (`bind`) with one data volume. The root `Dockerfile` and the two-container Compose setup (`bind-daemon`, `bind-rss`) are removed. This supersedes D-004.
- Context: D-006 made the published image the product, and the roadmap's Phase 2 asked that the image people pull be the image the Compose file runs. The two-container variant had drifted: fixed user 1001, a second logs volume, no `PUID`/`PGID`, compilers in the image.
- Rationale: D-004 deferred the work because one entrypoint would have had to serve both layouts. Dropping the two-container layout removes that need: nothing in the product depends on running the daemon and the web server in separate containers, and one recipe means one thing to build, test and document.
- Consequences: people who run BIND from a checkout with Compose upgrade once with `docker compose up -d --build --remove-orphans`; the data volume is reused and the old logs volume is left unused (`docs/MIGRATION.md`). The file keeps its path, so the publish workflow needs no change. Checked locally on 2026-12-15: an old two-container project upgraded in place kept its database and session key.

## D-008

- Date: 2026-12-24
- Status: Active
- Decision: first-run setup needs a code that the container prints in its log at each start until an administrator account exists. With sign-in on, BIND does not contact the source before the account exists.
- Context: until 3.0.0-rc.3 the log only reminded the owner to open the page first. A NAS owner may do that days later, and collection started without anyone having chosen it.
- Choices: only a hash of the code reaches the web server, and nothing stores the code. A right code is always accepted; the limit applies to wrong codes only, because a limit that also refused the right code would let anyone on the network lock the owner out of setup (the code has 60 random bits, so guessing does not depend on that limit). With sign-in turned off no account is needed, so collection keeps following `SCRAPING_ENABLED`; this neither locks anyone out nor stops an archive, and the log says that everyone who can reach the page controls BIND.
- Consequences: an installation with an account is unchanged. One without an account keeps its archive and pauses until setup; the log and `docs/MIGRATION.md` say what to do.
